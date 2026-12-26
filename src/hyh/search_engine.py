"""Derived SQLite FTS5 full-text index and local vector/hybrid semantic search.

The FTS5 tables live in a disposable sidecar file (``<db_path>.fts5``) rather
than ``idm.sqlite3`` so the primary database preserves pure rowid tables across
historical schema compatibility checks and portable backups. Revision tracking
against ``items_revision`` guarantees destructive deletes/restores immediately
purge stale index entries — including O(1) surgical single-record eviction.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from .ingestion_parsers import EMBEDDING_DIM, EMBEDDING_MODEL, _embedding_input_text, _hashed_chargram_embedding
from .local_inference import active_embedding_spec, embed_texts
from .security import protect_private_files

try:
    import numpy as _np  # type: ignore
except ImportError:  # Minimal runtime lock omits numpy; pure-Python fallback used.
    _np = None

_ASCII_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_INDEX_LOCK = threading.RLock()
_SYNC_BATCH_SIZE = 10_000
_RRF_K = 60.0

_FTS_TIER_PRIORITY: Dict[str, int] = {"and": 3, "or": 2, "trigram": 1}
_FTS_MAX_LIMIT = 500
_IN_CHUNK_SIZE = 500

_SIDECAR_CONNS: Dict[str, sqlite3.Connection] = {}
logger = logging.getLogger(__name__)


def fts_sidecar_path(db_path: Path) -> Path:
    return Path(str(db_path) + ".fts5")


def _normalize_db_key(path: Path | str) -> str:
    candidate = Path(path)
    try:
        return str(candidate.resolve())
    except OSError:
        return str(candidate)


def _is_corrupt_sqlite_error(exc: sqlite3.Error) -> bool:
    msg = str(exc).lower()
    return (
        "database disk image is malformed" in msg
        or "file is not a database" in msg
        or "corrupt" in msg
    )


def _ensure_private_sqlite_file(path: Path) -> None:
    if os.name == "nt":
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
        return  # NTFS ACL is applied in one batched call right after WAL + empty schema init.
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
    except OSError as exc:
        logger.warning(
            "Failed to pre-create private SQLite sidecar (%s)",
            type(exc).__name__,
        )
    try:
        path.chmod(0o600)
    except OSError as exc:
        logger.warning(
            "Failed to chmod private SQLite sidecar (%s)",
            type(exc).__name__,
        )


def _harden_sqlite_sidecars(path: Path) -> None:
    candidates = [Path(f"{path}{suffix}") for suffix in ("", "-wal", "-shm", "-journal")]
    if os.name == "nt":
        protect_private_files(candidates)
    else:
        for candidate in candidates:
            try:
                if candidate.exists():
                    candidate.chmod(0o600)
            except OSError as exc:
                logger.warning(
                    "Failed to chmod SQLite sidecar file (%s)",
                    type(exc).__name__,
                )


def _reset_sidecar_files(db_path: Path) -> None:
    """Close and unlink only the disposable FTS5 sidecar files (keep vector cache intact)."""
    base = fts_sidecar_path(db_path)
    conn = _SIDECAR_CONNS.pop(_normalize_db_key(base), None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(f"{base}{suffix}")
        try:
            candidate.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "Failed to unlink FTS5 sidecar file (%s: %s)",
                suffix or "main",
                type(exc).__name__,
            )


def _close_all_sidecars() -> None:
    with _INDEX_LOCK:
        for conn in _SIDECAR_CONNS.values():
            try:
                conn.close()
            except Exception:
                pass
        _SIDECAR_CONNS.clear()


atexit.register(_close_all_sidecars)


def tokenize_lexical(text: Optional[str]) -> str:
    """Emit collision-free prefixed tokens for ASCII words, CJK bigrams & unique unigrams."""
    if not text:
        return ""
    lowered = text.lower()
    tokens: List[str] = [f"w_{m.group(0)}" for m in _ASCII_WORD_RE.finditer(lowered)]
    seen_unigrams: Set[str] = set()
    for match in _CJK_RUN_RE.finditer(lowered):
        run = match.group(0)
        for ch in run:
            if ch not in seen_unigrams:
                seen_unigrams.add(ch)
                tokens.append(f"u_{ch}")
        if len(run) >= 2:
            tokens.extend(f"b_{run[i : i + 2]}" for i in range(len(run) - 1))
    return " ".join(tokens)


def _extract_lexical_query_terms(query: str) -> List[str]:
    lowered = query.lower()
    terms: List[str] = [f'"w_{m.group(0)}"*' for m in _ASCII_WORD_RE.finditer(lowered)]
    for match in _CJK_RUN_RE.finditer(lowered):
        run = match.group(0)
        if len(run) == 1:
            terms.append(f'"u_{run}"')
        else:
            terms.extend(f'"b_{run[i : i + 2]}"' for i in range(len(run) - 1))
    return terms


def close_search_sidecar(db_path: Path) -> None:
    """Close any cached sidecar connection for ``db_path`` without deleting files."""
    with _INDEX_LOCK:
        conn = _SIDECAR_CONNS.pop(_normalize_db_key(fts_sidecar_path(db_path)), None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _open_sidecar_conn(sidecar: Path) -> sqlite3.Connection:
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    _ensure_private_sqlite_file(sidecar)
    conn = sqlite3.connect(sidecar, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute("PRAGMA cache_size = -32768")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS index_meta (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                database_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                max_id INTEGER NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_lexical USING fts5(
                title_tok,
                body_tok,
                url_tok,
                tokenize="unicode61 tokenchars '_'"
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_trigram USING fts5(
                combined_text,
                tokenize='trigram'
            );
            """
        )
        for vtable in ("fts_lexical", "fts_trigram"):
            try:
                conn.execute(f"INSERT INTO {vtable}({vtable}, rank) VALUES('secure-delete', 1)")
            except sqlite3.OperationalError:
                pass
        conn.commit()
        _harden_sqlite_sidecars(sidecar)
        return conn
    except BaseException:
        try:
            conn.close()
        except Exception:
            pass
        raise


def _get_sidecar_conn(db_path: Path) -> sqlite3.Connection:
    """Reuse an initialized sidecar SQLite handle under ``_INDEX_LOCK``."""
    sidecar = fts_sidecar_path(db_path)
    key = _normalize_db_key(sidecar)
    cached = _SIDECAR_CONNS.get(key)
    if cached is not None and sidecar.exists():
        try:
            cached.execute("SELECT 1")
            return cached
        except sqlite3.Error:
            pass
    if cached is not None:
        try:
            cached.close()
        except Exception:
            pass
        _SIDECAR_CONNS.pop(key, None)

    while len(_SIDECAR_CONNS) >= 2:
        oldest_key, oldest_conn = next(iter(_SIDECAR_CONNS.items()))
        _SIDECAR_CONNS.pop(oldest_key, None)
        try:
            oldest_conn.close()
        except Exception:
            pass

    for attempt in range(2):
        try:
            conn = _open_sidecar_conn(sidecar)
            _SIDECAR_CONNS[key] = conn
            return conn
        except sqlite3.Error as exc:
            if attempt == 0 and _is_corrupt_sqlite_error(exc):
                _reset_sidecar_files(db_path)
                continue
            raise
    raise RuntimeError("Failed to open FTS5 sidecar")


def _read_primary_state(primary_conn: Any) -> Tuple[str, int, int]:
    rev = primary_conn.execute(
        "SELECT database_id, revision FROM items_revision WHERE singleton = 1"
    ).fetchone()
    max_id = int(
        primary_conn.execute("SELECT COALESCE(MAX(id), 0) FROM items").fetchone()[0]
    )
    return str(rev["database_id"]), int(rev["revision"]), max_id


def sync_fts_index(primary_conn: Any, db_path: Path) -> sqlite3.Connection:
    """Ensure sidecar FTS5 index matches primary ``(database_id, revision, max_id)``."""
    with _INDEX_LOCK:
        db_id, revision, max_id = _read_primary_state(primary_conn)
        for attempt in range(2):
            sidecar = _get_sidecar_conn(db_path)
            need_rebuild = False
            try:
                meta = sidecar.execute(
                    "SELECT database_id, revision, max_id FROM index_meta WHERE singleton = 1"
                ).fetchone()
                need_rebuild = (
                    meta is None
                    or str(meta["database_id"]) != db_id
                    or int(meta["revision"]) != revision
                    or int(meta["max_id"]) > max_id
                )
                start_after_id = 0 if need_rebuild else int(meta["max_id"])
                if not need_rebuild and start_after_id == max_id:
                    return sidecar

                if need_rebuild:
                    # Disposable derived sidecar: relax fsync during bulk rebuild, then restore NORMAL.
                    sidecar.execute("PRAGMA synchronous = OFF")
                sidecar.execute("BEGIN IMMEDIATE")
                if need_rebuild:
                    sidecar.execute("DELETE FROM fts_lexical")
                    sidecar.execute("DELETE FROM fts_trigram")
                    sidecar.execute("INSERT INTO fts_lexical(fts_lexical, rank) VALUES('automerge', 8)")
                    sidecar.execute("INSERT INTO fts_trigram(fts_trigram, rank) VALUES('automerge', 8)")
                    start_after_id = 0

                cursor_id = start_after_id
                while cursor_id < max_id:
                    batch = primary_conn.execute(
                        """
                        SELECT id, url, title, COALESCE(text, '') AS body
                        FROM items
                        WHERE id > ? AND id <= ?
                        ORDER BY id ASC
                        LIMIT ?
                        """,
                        (cursor_id, max_id, _SYNC_BATCH_SIZE),
                    ).fetchall()
                    if not batch:
                        break
                    lex_rows = []
                    tri_rows = []
                    for row in batch:
                        item_id = int(row["id"])
                        title = str(row["title"] or "")
                        body = str(row["body"] or "")
                        url = str(row["url"] or "")
                        lex_rows.append((
                            item_id,
                            tokenize_lexical(title),
                            tokenize_lexical(body),
                            tokenize_lexical(url),
                        ))
                        tri_rows.append((item_id, f"{title}\n{url}\n{body}"))
                        cursor_id = item_id

                    sidecar.executemany(
                        "INSERT INTO fts_lexical(rowid, title_tok, body_tok, url_tok) VALUES (?, ?, ?, ?)",
                        lex_rows,
                    )
                    sidecar.executemany(
                        "INSERT INTO fts_trigram(rowid, combined_text) VALUES (?, ?)",
                        tri_rows,
                    )

                sidecar.execute(
                    """
                    INSERT INTO index_meta(singleton, database_id, revision, max_id)
                    VALUES (1, ?, ?, ?)
                    ON CONFLICT(singleton) DO UPDATE SET
                        database_id = excluded.database_id,
                        revision = excluded.revision,
                        max_id = excluded.max_id
                    """,
                    (db_id, revision, max_id),
                )
                sidecar.commit()
                return sidecar
            except sqlite3.Error as exc:
                try:
                    sidecar.rollback()
                except Exception:
                    pass
                if attempt == 0 and _is_corrupt_sqlite_error(exc):
                    _reset_sidecar_files(db_path)
                    continue
                raise
            except BaseException:
                try:
                    sidecar.rollback()
                except Exception:
                    pass
                raise
            finally:
                if need_rebuild:
                    try:
                        sidecar.execute("PRAGMA synchronous = NORMAL")
                    except Exception:
                        pass
        raise RuntimeError("Failed to synchronize FTS5 sidecar")


def fts_prefilter_ids(
    primary_conn: Any,
    db_path: Path,
    query: str,
    *,
    cap: int = 2001,
) -> Optional[Set[int]]:
    """Return a superset of matching item IDs using FTS5, or None if unindexable or broad."""
    cleaned = query.strip()
    if not cleaned:
        return None
    safe_cap = max(1, int(cap))
    with _INDEX_LOCK:
        for attempt in range(2):
            try:
                sidecar = sync_fts_index(primary_conn, db_path)
                if len(cleaned) >= 3:
                    escaped = cleaned.replace('"', '""')
                    rows = sidecar.execute(
                        "SELECT rowid FROM fts_trigram WHERE fts_trigram MATCH ? LIMIT ?",
                        (f'"{escaped}"', safe_cap),
                    ).fetchall()
                    if len(rows) >= safe_cap:
                        return None
                    return {int(r[0]) for r in rows}

                cjk_runs = _CJK_RUN_RE.findall(cleaned)
                if cjk_runs and len(cjk_runs[0]) == 2 and len(cleaned) == 2:
                    rows = sidecar.execute(
                        "SELECT rowid FROM fts_lexical WHERE fts_lexical MATCH ? LIMIT ?",
                        (f'"b_{cjk_runs[0]}"', safe_cap),
                    ).fetchall()
                    if len(rows) >= safe_cap:
                        return None
                    return {int(r[0]) for r in rows}
                if cjk_runs and len(cjk_runs[0]) == 1 and len(cleaned) == 1:
                    rows = sidecar.execute(
                        "SELECT rowid FROM fts_lexical WHERE fts_lexical MATCH ? LIMIT ?",
                        (f'"u_{cjk_runs[0]}"', safe_cap),
                    ).fetchall()
                    if len(rows) >= safe_cap:
                        return None
                    return {int(r[0]) for r in rows}
                return None
            except sqlite3.Error as exc:
                if attempt == 0 and _is_corrupt_sqlite_error(exc):
                    _reset_sidecar_files(db_path)
                    continue
                return None
        return None


def _safe_bm25_score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.01
    if not math.isfinite(score):
        return 0.01
    return max(0.01, score)


def _rank_lexical_with_tiers(
    primary_conn: Any,
    db_path: Path,
    query: str,
    *,
    limit: int,
) -> List[Tuple[int, float, str]]:
    safe_limit = max(1, int(limit))
    terms = _extract_lexical_query_terms(query)
    cleaned = query.strip()
    with _INDEX_LOCK:
        for attempt in range(2):
            try:
                sidecar = sync_fts_index(primary_conn, db_path)
                ranked: Dict[int, Tuple[float, str]] = {}
                if terms:
                    and_expr = " AND ".join(terms)
                    rows = sidecar.execute(
                        """
                        SELECT rowid, -bm25(fts_lexical, 5.0, 1.5, 2.0) AS score
                        FROM fts_lexical
                        WHERE fts_lexical MATCH ?
                        ORDER BY bm25(fts_lexical, 5.0, 1.5, 2.0) ASC
                        LIMIT ?
                        """,
                        (and_expr, safe_limit),
                    ).fetchall()
                    for r in rows:
                        ranked[int(r["rowid"])] = (_safe_bm25_score(r["score"]), "and")

                    if len(terms) > 1 and len(ranked) < safe_limit:
                        or_expr = " OR ".join(terms)
                        or_rows = sidecar.execute(
                            """
                            SELECT rowid, -bm25(fts_lexical, 5.0, 1.5, 2.0) AS score
                            FROM fts_lexical
                            WHERE fts_lexical MATCH ?
                            ORDER BY bm25(fts_lexical, 5.0, 1.5, 2.0) ASC
                            LIMIT ?
                            """,
                            (or_expr, safe_limit),
                        ).fetchall()
                        for r in or_rows:
                            rid = int(r["rowid"])
                            if rid not in ranked:
                                ranked[rid] = (_safe_bm25_score(r["score"]), "or")

                if len(cleaned) >= 3 and len(ranked) < safe_limit:
                    escaped = cleaned.replace('"', '""')
                    tri_rows = sidecar.execute(
                        """
                        SELECT rowid, -bm25(fts_trigram) AS score
                        FROM fts_trigram
                        WHERE fts_trigram MATCH ?
                        ORDER BY bm25(fts_trigram) ASC
                        LIMIT ?
                        """,
                        (f'"{escaped}"', safe_limit),
                    ).fetchall()
                    for r in tri_rows:
                        rid = int(r["rowid"])
                        if rid not in ranked:
                            ranked[rid] = (_safe_bm25_score(r["score"]), "trigram")

                ordered = sorted(
                    ranked.items(),
                    key=lambda kv: (-_FTS_TIER_PRIORITY[kv[1][1]], -kv[1][0], -kv[0]),
                )[:safe_limit]
                return [(rid, score, tier) for rid, (score, tier) in ordered]
            except sqlite3.Error as exc:
                if attempt == 0 and _is_corrupt_sqlite_error(exc):
                    _reset_sidecar_files(db_path)
                    continue
                raise
        return []


def _rank_lexical(
    primary_conn: Any,
    db_path: Path,
    query: str,
    *,
    limit: int,
) -> List[Tuple[int, float]]:
    return [
        (item_id, score)
        for item_id, score, _tier in _rank_lexical_with_tiers(
            primary_conn, db_path, query, limit=limit
        )
    ]


_EMB_CREATED_MOD = 1_000_003


class _VectorCacheEntry:
    def __init__(self, db_id: str, revision: int, model: str, dim: int):
        self.db_id = db_id
        self.revision = revision
        self.model = model
        self.dim = dim
        self.max_id = 0
        self.emb_state: Optional[Tuple[int, int, int, int, int, int, int]] = None
        self.item_ids: List[int] = []
        self.id_to_index: Dict[int, int] = {}
        self.np_matrix: Any = None
        self.py_vectors: List[Tuple[float, ...]] = []


_VECTOR_CACHE_MAX_ENTRIES = 4
_VECTOR_CACHE: "OrderedDict[str, _VectorCacheEntry]" = OrderedDict()


def invalidate_vector_cache(db_path: Path) -> None:
    """Drop in-memory vector cache when embeddings are re-indexed in place."""
    with _INDEX_LOCK:
        _VECTOR_CACHE.pop(_normalize_db_key(db_path), None)


def remove_search_index(db_path: Path) -> None:
    """Purge cached vectors, close sidecar handle, and unlink sidecar FTS5 files."""
    with _INDEX_LOCK:
        _VECTOR_CACHE.pop(_normalize_db_key(db_path), None)
        _reset_sidecar_files(db_path)


def evict_item_from_search_index(
    db_path: Path,
    *,
    item_id: int,
    database_id: str,
    old_revision: int,
    new_revision: int,
    new_max_id: int,
) -> None:
    """Surgically purge a single deleted item in <1ms without rebuilding 100k rows."""
    with _INDEX_LOCK:
        if new_max_id <= 0:
            remove_search_index(db_path)
            return

        # 1. O(1) surgical in-memory vector cache tombstone (force state re-check on next load)
        cache_key = _normalize_db_key(db_path)
        entry = _VECTOR_CACHE.get(cache_key)
        if entry is not None:
            if entry.db_id == database_id and entry.revision == old_revision:
                idx = entry.id_to_index.pop(item_id, None)
                if idx is not None:
                    entry.item_ids[idx] = -1
                    if _np is not None and entry.np_matrix is not None:
                        entry.np_matrix[idx, :] = 0.0
                    elif entry.py_vectors:
                        entry.py_vectors[idx] = (0.0,) * entry.dim
                entry.revision = new_revision
                entry.max_id = min(entry.max_id, new_max_id)
                entry.emb_state = None
            else:
                _VECTOR_CACHE.pop(cache_key, None)

        # 2. Surgical sidecar FTS5 eviction (secure_delete = ON zeroes freed disk pages)
        sidecar_file = fts_sidecar_path(db_path)
        if not sidecar_file.exists():
            return
        try:
            sidecar = _get_sidecar_conn(db_path)
            meta = sidecar.execute(
                "SELECT database_id, revision, max_id FROM index_meta WHERE singleton = 1"
            ).fetchone()
            if (
                meta is None
                or str(meta["database_id"]) != database_id
                or int(meta["revision"]) != old_revision
            ):
                remove_search_index(db_path)
                return

            sidecar.execute("BEGIN IMMEDIATE")
            sidecar.execute("DELETE FROM fts_lexical WHERE rowid = ?", (int(item_id),))
            sidecar.execute("DELETE FROM fts_trigram WHERE rowid = ?", (int(item_id),))
            sidecar.execute(
                """
                UPDATE index_meta
                SET revision = ?, max_id = MIN(max_id, ?)
                WHERE singleton = 1
                """,
                (int(new_revision), int(new_max_id)),
            )
            sidecar.commit()
            try:
                sidecar.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
        except Exception:
            remove_search_index(db_path)


def _select_corpus_model_and_query_vec(
    primary_conn: Any,
    db_path: Path,
    query_text: str,
) -> Tuple[str, int, List[float]]:
    """Use active embedder when matching vectors exist, or fall back to legacy stored vectors."""
    active_model, active_dim, _tier = active_embedding_spec(db_path)
    has_active = primary_conn.execute(
        "SELECT 1 FROM embeddings WHERE model = ? AND dim = ? AND vector IS NOT NULL LIMIT 1",
        (active_model, active_dim),
    ).fetchone()
    if has_active is not None:
        vecs, _, _ = embed_texts([query_text], db_path=db_path)
        return active_model, active_dim, vecs[0]

    # Legacy compatibility: before re-indexing, legacy DBs may hold hash-chargram-v1 (128-d).
    legacy = primary_conn.execute(
        """
        SELECT model, dim, COUNT(*) AS cnt
        FROM embeddings
        WHERE vector IS NOT NULL AND dim IS NOT NULL
        GROUP BY model, dim
        ORDER BY cnt DESC
        LIMIT 1
        """
    ).fetchone()
    if legacy is not None and str(legacy["model"]) == EMBEDDING_MODEL and int(legacy["dim"]) == EMBEDDING_DIM:
        return EMBEDDING_MODEL, EMBEDDING_DIM, _hashed_chargram_embedding(query_text, dim=EMBEDDING_DIM)

    vecs, _, _ = embed_texts([query_text], db_path=db_path)
    return active_model, active_dim, vecs[0]


def _read_embedding_state(
    primary_conn: Any,
    target_model: str,
    target_dim: int,
) -> Tuple[int, int, int, int, int, int, int]:
    row = primary_conn.execute(
        """
        SELECT
            COUNT(*) AS cnt,
            COALESCE(SUM(((id % ?) + ?) % ?), 0) AS row_id_sum,
            COALESCE(MAX(id), 0) AS max_row_id,
            COALESCE(SUM(((item_id % ?) + ?) % ?), 0) AS item_id_sum,
            COALESCE(MAX(item_id), 0) AS max_item_id,
            COALESCE(MAX(created_at), 0) AS max_created_at,
            COALESCE(SUM(((created_at % ?) + ?) % ?), 0) AS created_mod_sum
        FROM embeddings
        WHERE model = ? AND dim = ? AND vector IS NOT NULL
        """,
        (
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            _EMB_CREATED_MOD,
            target_model,
            target_dim,
        ),
    ).fetchone()
    return (
        int(row["cnt"] or 0),
        int(row["row_id_sum"] or 0),
        int(row["max_row_id"] or 0),
        int(row["item_id_sum"] or 0),
        int(row["max_item_id"] or 0),
        int(row["max_created_at"] or 0),
        int(row["created_mod_sum"] or 0),
    )


def _rows_embedding_delta(rows: List[Any]) -> Tuple[int, int, int, int, int, int, int]:
    cnt = len(rows)
    row_id_sum = 0
    max_row_id = 0
    item_id_sum = 0
    max_item_id = 0
    max_created_at = 0
    created_mod_sum = 0
    for row in rows:
        row_id = int(row["id"])
        item_id = int(row["item_id"])
        created_at = int(row["created_at"])
        row_id_sum += row_id % _EMB_CREATED_MOD
        if row_id > max_row_id:
            max_row_id = row_id
        item_id_sum += item_id % _EMB_CREATED_MOD
        if item_id > max_item_id:
            max_item_id = item_id
        if created_at > max_created_at:
            max_created_at = created_at
        created_mod_sum += created_at % _EMB_CREATED_MOD
    return (
        cnt,
        row_id_sum,
        max_row_id,
        item_id_sum,
        max_item_id,
        max_created_at,
        created_mod_sum,
    )


def _append_embedding_rows(entry: _VectorCacheEntry, rows: List[Any], target_dim: int) -> None:
    expected_bytes = target_dim * 4
    new_ids: List[int] = []
    raw_blobs: List[bytes] = []
    for row in rows:
        blob = row["vector"]
        if isinstance(blob, (bytes, memoryview)) and len(blob) == expected_bytes:
            new_ids.append(int(row["item_id"]))
            raw_blobs.append(bytes(blob))
    if not new_ids:
        return

    if _np is not None:
        chunk = _np.frombuffer(b"".join(raw_blobs), dtype="<f4").reshape(len(new_ids), target_dim).copy()
        finite_mask = _np.all(_np.isfinite(chunk), axis=1)
        if not bool(_np.all(finite_mask)):
            keep_indices = _np.flatnonzero(finite_mask)
            if keep_indices.size == 0:
                return
            new_ids = [new_ids[int(i)] for i in keep_indices]
            chunk = chunk[keep_indices]
        start_idx = len(entry.item_ids)
        for offset, item_id in enumerate(new_ids):
            entry.id_to_index[item_id] = start_idx + offset
        entry.item_ids.extend(new_ids)
        entry.np_matrix = chunk if entry.np_matrix is None else _np.vstack((entry.np_matrix, chunk))
    else:
        unpack_fmt = f"<{target_dim}f"
        clean_ids: List[int] = []
        clean_vecs: List[Tuple[float, ...]] = []
        for item_id, raw in zip(new_ids, raw_blobs):
            vec = struct.unpack(unpack_fmt, raw)
            if all(math.isfinite(x) for x in vec):
                clean_ids.append(item_id)
                clean_vecs.append(vec)
        if not clean_ids:
            return
        start_idx = len(entry.item_ids)
        for offset, item_id in enumerate(clean_ids):
            entry.id_to_index[item_id] = start_idx + offset
        entry.item_ids.extend(clean_ids)
        entry.py_vectors.extend(clean_vecs)


def _load_vector_cache(
    primary_conn: Any,
    db_path: Path,
    *,
    target_model: str,
    target_dim: int,
) -> _VectorCacheEntry:
    db_id, revision, max_id = _read_primary_state(primary_conn)
    emb_state = _read_embedding_state(primary_conn, target_model, target_dim)
    key = _normalize_db_key(db_path)
    entry = _VECTOR_CACHE.get(key)
    if (
        entry is not None
        and entry.db_id == db_id
        and entry.revision == revision
        and entry.model == target_model
        and entry.dim == target_dim
        and entry.max_id == max_id
        and entry.emb_state == emb_state
    ):
        _VECTOR_CACHE.move_to_end(key)
        return entry

    can_extend = (
        entry is not None
        and entry.db_id == db_id
        and entry.revision == revision
        and entry.model == target_model
        and entry.dim == target_dim
        and entry.emb_state is not None
        and entry.max_id < max_id
    )
    if can_extend and entry is not None:
        rows = primary_conn.execute(
            """
            SELECT id, item_id, vector, created_at
            FROM embeddings
            WHERE item_id > ? AND item_id <= ? AND model = ? AND dim = ? AND vector IS NOT NULL
            ORDER BY item_id ASC
            """,
            (entry.max_id, max_id, target_model, target_dim),
        ).fetchall()
        base = entry.emb_state
        delta = _rows_embedding_delta(rows)
        assert base is not None
        combined_state = (
            base[0] + delta[0],
            base[1] + delta[1],
            max(base[2], delta[2]),
            base[3] + delta[3],
            max(base[4], delta[4]),
            max(base[5], delta[5]),
            base[6] + delta[6],
        )
        if combined_state == emb_state:
            _append_embedding_rows(entry, rows, target_dim)
            entry.max_id = max_id
            entry.emb_state = emb_state
            _VECTOR_CACHE.move_to_end(key)
            return entry

    _VECTOR_CACHE.pop(key, None)
    while len(_VECTOR_CACHE) >= _VECTOR_CACHE_MAX_ENTRIES:
        _VECTOR_CACHE.popitem(last=False)
    entry = _VectorCacheEntry(db_id, revision, target_model, target_dim)
    _VECTOR_CACHE[key] = entry
    rows = primary_conn.execute(
        """
        SELECT id, item_id, vector, created_at
        FROM embeddings
        WHERE item_id > 0 AND item_id <= ? AND model = ? AND dim = ? AND vector IS NOT NULL
        ORDER BY item_id ASC
        """,
        (max_id, target_model, target_dim),
    ).fetchall()
    _append_embedding_rows(entry, rows, target_dim)
    entry.max_id = max_id
    entry.emb_state = emb_state
    return entry


def _score_vectors(
    entry: _VectorCacheEntry,
    query_vec: List[float],
    *,
    exclude_id: Optional[int] = None,
    min_score: float = 0.02,
    top_k: int = 100,
) -> List[Tuple[int, float]]:
    safe_top_k = max(1, int(top_k))
    n = len(entry.item_ids)
    if n == 0 or len(query_vec) != entry.dim:
        return []
    if _np is not None and entry.np_matrix is not None and entry.np_matrix.shape[0] > 0:
        q = _np.asarray(query_vec, dtype=_np.float32)
        if not bool(_np.all(_np.isfinite(q))) or float(_np.dot(q, q)) == 0.0:
            return []
        scores = entry.np_matrix @ q
        if exclude_id is not None and exclude_id in entry.id_to_index:
            scores = scores.copy()
            scores[entry.id_to_index[exclude_id]] = -1.0
        mask = _np.flatnonzero(_np.isfinite(scores) & (scores >= min_score))
        if mask.size == 0:
            return []
        if mask.size > safe_top_k:
            sub_scores = scores[mask]
            part = _np.argpartition(-sub_scores, safe_top_k - 1)[:safe_top_k]
            chosen = mask[part]
        else:
            chosen = mask
        pairs = [(entry.item_ids[int(idx)], float(scores[int(idx)])) for idx in chosen]
        pairs.sort(key=lambda kv: (-kv[1], -kv[0]))
        return pairs[:safe_top_k]

    if not all(math.isfinite(v) for v in query_vec):
        return []
    nonzero = [(i, v) for i, v in enumerate(query_vec) if v != 0.0]
    if not nonzero:
        return []
    scored: List[Tuple[int, float]] = []
    for idx, vec in enumerate(entry.py_vectors):
        item_id = entry.item_ids[idx]
        if item_id == exclude_id:
            continue
        dot = math.fsum(vec[d] * w for d, w in nonzero)
        if math.isfinite(dot) and dot >= min_score:
            scored.append((item_id, dot))
    scored.sort(key=lambda kv: (-kv[1], -kv[0]))
    return scored[:safe_top_k]


def _passes_metadata_filters(
    row: Dict[str, Any],
    *,
    source: Optional[str],
    channel: Optional[str],
    from_ts: Optional[int],
    to_ts: Optional[int],
) -> bool:
    if source is not None and row.get("source") != source:
        return False
    if channel is not None:
        ch = str(row.get("channel") or "").strip().lower()
        if ch != channel.strip().lower():
            return False
    if from_ts is not None or to_ts is not None:
        raw_ts = row.get("ts")
        if raw_ts is None:
            return False
        ts = int(raw_ts)
        if from_ts is not None and ts < from_ts:
            return False
        if to_ts is not None and ts > to_ts:
            return False
    return True


def search_items(
    primary_conn: Any,
    db_path: Path,
    *,
    query: str,
    mode: str = "hybrid",
    limit: int = 20,
    source: Optional[str] = None,
    channel: Optional[str] = None,
    from_ts: Optional[int] = None,
    to_ts: Optional[int] = None,
    decode_json_fn: Any,
) -> Dict[str, Any]:
    safe_limit = max(1, min(_FTS_MAX_LIMIT, int(limit)))
    candidate_cap = max(100, safe_limit * 8)
    fts_ranked_tiered: List[Tuple[int, float, str]] = []
    sem_ranked: List[Tuple[int, float]] = []
    used_embed_model: Optional[str] = None

    if mode in {"fts", "hybrid"}:
        fts_ranked_tiered = _rank_lexical_with_tiers(
            primary_conn, db_path, query, limit=candidate_cap
        )

    if mode in {"semantic", "hybrid"}:
        q_norm = _embedding_input_text(None, query)
        # Compute query vector outside _INDEX_LOCK so ONNX load/inference never blocks FTS/evictions.
        target_model, target_dim, q_vec = _select_corpus_model_and_query_vec(
            primary_conn, db_path, q_norm
        )
        used_embed_model = target_model
        with _INDEX_LOCK:
            entry = _load_vector_cache(
                primary_conn, db_path, target_model=target_model, target_dim=target_dim
            )
            sem_threshold = 0.08 if target_model == EMBEDDING_MODEL else 0.16
            sem_ranked = _score_vectors(entry, q_vec, min_score=sem_threshold, top_k=candidate_cap)

    fts_scores = {item_id: score for item_id, score, _tier in fts_ranked_tiered}
    sem_scores = dict(sem_ranked)

    combined: List[Tuple[int, float]] = []
    if mode == "fts":
        combined = [(item_id, score) for item_id, score, _tier in fts_ranked_tiered]
    elif mode == "semantic":
        combined = sem_ranked
    else:
        rrf: Dict[int, float] = {}
        for rank, (item_id, _f_score, tier) in enumerate(fts_ranked_tiered, start=1):
            fts_weight = 1.08 if tier == "and" else 0.65
            rrf[item_id] = rrf.get(item_id, 0.0) + fts_weight / (_RRF_K + rank)
        for rank, (item_id, s_score) in enumerate(sem_ranked, start=1):
            sem_weight = 1.05 if s_score >= 0.24 else 0.90
            rrf[item_id] = rrf.get(item_id, 0.0) + sem_weight / (_RRF_K + rank)
        combined = sorted(rrf.items(), key=lambda kv: (-kv[1], -kv[0]))

    if not combined:
        return {
            "query": query,
            "mode": mode,
            "embedding_model": used_embed_model,
            "total": 0,
            "items": [],
        }

    fetch_ids = sorted({item_id for item_id, _ in combined})
    by_id: Dict[int, Dict[str, Any]] = {}
    for start in range(0, len(fetch_ids), _IN_CHUNK_SIZE):
        chunk = fetch_ids[start : start + _IN_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        rows = primary_conn.execute(
            f"SELECT * FROM items WHERE id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        for r in rows:
            by_id[int(r["id"])] = dict(r)

    results: List[Dict[str, Any]] = []
    for item_id, rank_score in combined:
        row = by_id.get(item_id)
        if row is None:
            continue
        if not _passes_metadata_filters(
            row, source=source, channel=channel, from_ts=from_ts, to_ts=to_ts
        ):
            continue
        row["tags"] = decode_json_fn(row.get("tags"))
        row["meta"] = decode_json_fn(row.get("meta"))
        in_fts = item_id in fts_scores
        in_sem = item_id in sem_scores
        row["search_meta"] = {
            "score": round(float(rank_score), 6),
            "fts_score": round(float(fts_scores[item_id]), 4) if in_fts else None,
            "semantic_score": round(float(sem_scores[item_id]), 4) if in_sem else None,
            "match_type": "hybrid" if (in_fts and in_sem) else ("fts" if in_fts else "semantic"),
        }
        results.append(row)
        if len(results) >= safe_limit:
            break

    return {
        "query": query,
        "mode": mode,
        "embedding_model": used_embed_model,
        "total": len(results),
        "items": results,
    }


def find_related_items(
    primary_conn: Any,
    db_path: Path,
    *,
    item_id: int,
    limit: int = 5,
    decode_json_fn: Any,
) -> List[Dict[str, Any]]:
    safe_limit = max(1, min(_FTS_MAX_LIMIT, int(limit)))
    target = primary_conn.execute(
        "SELECT id, title, text FROM items WHERE id = ? LIMIT 1",
        (item_id,),
    ).fetchone()
    if target is None:
        return []

    q_norm = _embedding_input_text(target["title"], target["text"])
    # Compute query vector outside _INDEX_LOCK so ONNX load/inference never blocks FTS/evictions.
    target_model, target_dim, q_vec = _select_corpus_model_and_query_vec(
        primary_conn, db_path, q_norm
    )
    with _INDEX_LOCK:
        entry = _load_vector_cache(
            primary_conn, db_path, target_model=target_model, target_dim=target_dim
        )
        sim_threshold = 0.08 if target_model == EMBEDDING_MODEL else 0.16
        ranked = _score_vectors(entry, q_vec, exclude_id=item_id, min_score=sim_threshold, top_k=safe_limit)

    if not ranked:
        return []
    ids = sorted({rid for rid, _ in ranked})
    by_id: Dict[int, Dict[str, Any]] = {}
    for start in range(0, len(ids), _IN_CHUNK_SIZE):
        chunk = ids[start : start + _IN_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        rows = primary_conn.execute(
            f"SELECT * FROM items WHERE id IN ({placeholders})",
            tuple(chunk),
        ).fetchall()
        for r in rows:
            by_id[int(r["id"])] = dict(r)

    output: List[Dict[str, Any]] = []
    for rid, sim in ranked:
        row = by_id.get(rid)
        if row is None:
            continue
        row["tags"] = decode_json_fn(row.get("tags"))
        row["meta"] = decode_json_fn(row.get("meta"))
        row["similarity_score"] = round(float(sim), 4)
        output.append(row)
    return output
