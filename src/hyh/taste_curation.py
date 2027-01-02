"""Human Taste Curation & Dual-Ledger Portal Feed Snacking Sidecar.

Design Principles:
1. Lives in an isolated SQLite WAL sidecar (``<db_path>.curation.sqlite3``) hardened
   with private OS ACLs so starring, marking an article digested, or correcting its
   category/tags takes <1ms WITHOUT mutating ``items`` or invalidating active
   ``RecordsDrawer`` keyset pagination snapshots (``items_revision``).
2. Dual-Ledger Feed Snacking Telemetry (``feed_sessions``): records foreground time
   and scroll bursts on infinite-scroll portal feeds (e.g. ``weibo.com``, ``zhihu.com``,
   ``bilibili.com`` homepages) storing ONLY the sanitized public hostname — keeping
   the reading archive 100% free of feed noise while eliminating the "doom-scrolling
   blind spot" in Cognitive Metabolism rings and the 24h Circadian Spectrum.
3. Human-curated categories take Priority 0 in local classification, constellation
   clustering, and ``/export/lsj/training`` gold-label dataset exports.
"""
from __future__ import annotations

import atexit
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlsplit

from .security import (
    is_symlink_or_reparse_point,
    open_private_file_nofollow,
    protect_private_directory,
    protect_private_files,
)

VALID_CURATION_CATEGORIES = frozenset({
    "Learning",
    "Entertainment",
    "News",
    "Social",
    "Tools",
    "Shopping",
    "Other",
})

_CATEGORY_INPUT_MAP: Dict[str, str] = {
    "learning": "Learning",
    "edu": "Learning",
    "学习": "Learning",
    "entertainment": "Entertainment",
    "ent": "Entertainment",
    "娱乐": "Entertainment",
    "news": "News",
    "新闻": "News",
    "social": "Social",
    "soc": "Social",
    "社交": "Social",
    "tools": "Tools",
    "工具": "Tools",
    "shopping": "Shopping",
    "购物": "Shopping",
    "other": "Other",
    "其他": "Other",
}

VALID_DIGESTION_OVERRIDES = frozenset({"deep", "dismissed"})
VALID_FEED_CHANNELS = frozenset({"ent", "edu", "news", "soc", "shopping", "tools", "other"})
_BLOCKED_FEED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".corp")
_HOST_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.[a-z]{2,63}$"
)

_DB_LOCK = threading.RLock()
_CURATION_CONNS: Dict[str, sqlite3.Connection] = {}
logger = logging.getLogger(__name__)


class CurationValidationError(ValueError):
    """Raised when curation or feed telemetry inputs violate domain bounds."""


def curation_sidecar_path(db_path: Path | str) -> Path:
    return Path(f"{Path(db_path)}.curation.sqlite3")


def _sidecar_key(db_path: Path | str) -> str:
    sidecar = curation_sidecar_path(db_path)
    try:
        return str(sidecar.resolve())
    except OSError:
        return str(sidecar)


def _is_memory_db(db_path: Path | str) -> bool:
    raw = str(db_path or "")
    return not raw or raw == ":memory:" or raw.startswith("file::memory:")


def _reject_sidecar_symlinks(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(f"{path}{suffix}")
        if is_symlink_or_reparse_point(candidate):
            raise RuntimeError("Curation sidecar path must not be a symbolic link.")


def _ensure_private_file(path: Path) -> None:
    _reject_sidecar_symlinks(path)
    fd = open_private_file_nofollow(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def _harden_sidecar_files(base: Path) -> None:
    candidates = [Path(f"{base}{suffix}") for suffix in ("", "-wal", "-shm", "-journal")]
    protect_private_files(candidates)


def close_curation_sidecar(db_path: Path | str) -> None:
    if _is_memory_db(db_path):
        return
    key = _sidecar_key(db_path)
    with _DB_LOCK:
        conn = _CURATION_CONNS.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _close_all_curation_sidecars() -> None:
    with _DB_LOCK:
        for conn in _CURATION_CONNS.values():
            try:
                conn.close()
            except Exception:
                pass
        _CURATION_CONNS.clear()


atexit.register(_close_all_curation_sidecars)


def _read_db_id_from_conn(conn: sqlite3.Connection) -> Optional[str]:
    try:
        row = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()
    except sqlite3.Error:
        return None
    if row is None or not row[0]:
        return None
    return str(row[0])


def _read_current_database_id(db_path: Path | str) -> Optional[str]:
    if _is_memory_db(db_path):
        return None
    candidate = Path(db_path)
    if not candidate.is_file():
        return None
    conn: Optional[sqlite3.Connection] = None
    try:
        uri = f"{candidate.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        return _read_db_id_from_conn(conn)
    except (OSError, ValueError, sqlite3.Error):
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _sync_sidecar_database_id(
    conn: sqlite3.Connection,
    db_path: Path | str,
    *,
    database_id: Optional[str] = None,
) -> None:
    """Bind sidecar contents to primary items_revision.database_id (caller holds _DB_LOCK)."""
    current_db_id = database_id if database_id is not None else _read_current_database_id(db_path)
    if not current_db_id:
        return
    try:
        meta_row = conn.execute("SELECT value FROM sidecar_meta WHERE key = 'database_id'").fetchone()
    except sqlite3.OperationalError:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sidecar_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.commit()
        meta_row = conn.execute("SELECT value FROM sidecar_meta WHERE key = 'database_id'").fetchone()
    if meta_row is None:
        # Fresh sidecar or upgrade from older version lacking sidecar_meta: preserve existing rows and stamp id.
        conn.execute(
            "INSERT INTO sidecar_meta (key, value) VALUES ('database_id', ?) ON CONFLICT(key) DO NOTHING",
            (current_db_id,),
        )
        conn.commit()
        return
    if str(meta_row[0]) == current_db_id:
        return
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM item_curation")
        conn.execute("DELETE FROM feed_sessions")
        conn.execute(
            """
            INSERT INTO sidecar_meta (key, value)
            VALUES ('database_id', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (current_db_id,),
        )
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass
    logger.warning("Reset curation sidecar after main database_id mismatch")


def _get_curation_conn(
    db_path: Path | str,
    *,
    create_if_missing: bool,
    database_id: Optional[str] = None,
) -> Optional[sqlite3.Connection]:
    if _is_memory_db(db_path):
        return None
    sidecar = curation_sidecar_path(db_path)
    key = _sidecar_key(db_path)
    with _DB_LOCK:
        _reject_sidecar_symlinks(sidecar)
        cached = _CURATION_CONNS.get(key)
        if cached is not None and sidecar.exists():
            try:
                cached.execute("SELECT 1")
            except sqlite3.Error:
                pass
            else:
                _sync_sidecar_database_id(cached, db_path, database_id=database_id)
                return cached
        if cached is not None:
            try:
                cached.close()
            except Exception:
                pass
            _CURATION_CONNS.pop(key, None)

        if not create_if_missing and not sidecar.exists():
            return None

        while len(_CURATION_CONNS) >= 2:
            oldest_key, oldest_conn = next(iter(_CURATION_CONNS.items()))
            _CURATION_CONNS.pop(oldest_key, None)
            try:
                oldest_conn.close()
            except Exception:
                pass

        parent_created = not sidecar.parent.exists()
        sidecar.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent_created:
            protect_private_directory(sidecar.parent)
        _ensure_private_file(sidecar)
        conn = sqlite3.connect(sidecar, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA secure_delete = ON")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sidecar_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS item_curation (
                    item_id INTEGER PRIMARY KEY,
                    starred INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1)),
                    digestion_override TEXT CHECK (digestion_override IS NULL OR digestion_override IN ('deep', 'dismissed')),
                    custom_category TEXT CHECK (custom_category IS NULL OR custom_category IN (
                        'Learning', 'Entertainment', 'News', 'Social', 'Tools', 'Shopping', 'Other'
                    )),
                    custom_tags TEXT,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS feed_sessions (
                    host TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    started_at INTEGER NOT NULL,
                    active_dwell_ms INTEGER NOT NULL CHECK (active_dwell_ms >= 0 AND active_dwell_ms <= 86400000),
                    scroll_bursts INTEGER NOT NULL DEFAULT 0 CHECK (scroll_bursts >= 0 AND scroll_bursts <= 10000),
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (host, started_at)
                );

                CREATE INDEX IF NOT EXISTS idx_feed_sessions_started_at
                ON feed_sessions (started_at);
                """
            )
            _harden_sidecar_files(sidecar)
            _sync_sidecar_database_id(conn, db_path, database_id=database_id)
        except BaseException:
            try:
                conn.close()
            except Exception:
                pass
            raise
        _CURATION_CONNS[key] = conn
        return conn


def normalize_curation_category(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned:
        return None
    mapped = _CATEGORY_INPUT_MAP.get(cleaned.lower())
    if mapped in VALID_CURATION_CATEGORIES:
        return mapped
    if cleaned in VALID_CURATION_CATEGORIES:
        return cleaned
    raise CurationValidationError(f"Unsupported category: {raw!r}")


def _sanitize_custom_tags(raw_tags: Optional[Sequence[str]]) -> Optional[List[str]]:
    if raw_tags is None:
        return None
    out: List[str] = []
    seen = set()
    for entry in raw_tags:
        if not isinstance(entry, str):
            continue
        cleaned = re.sub(r"[\x7f-\x9f]", "", entry)
        cleaned = re.sub(r"\s+", " ", cleaned).strip().lstrip("#").strip("[]【】《》\"'")
        if not cleaned or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in cleaned):
            continue
        cleaned = cleaned[:24]
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
        if len(out) >= 8:
            break
    return out


def _row_to_curation_dict(row: sqlite3.Row) -> Dict[str, Any]:
    custom_tags: Optional[List[str]] = None
    if row["custom_tags"] is not None:
        try:
            parsed = json.loads(row["custom_tags"])
            if isinstance(parsed, list):
                custom_tags = [str(t) for t in parsed if isinstance(t, str)][:8]
        except Exception:
            custom_tags = None
    return {
        "item_id": int(row["item_id"]),
        "starred": bool(row["starred"]),
        "digestion_override": str(row["digestion_override"]) if row["digestion_override"] else None,
        "custom_category": str(row["custom_category"]) if row["custom_category"] else None,
        "custom_tags": custom_tags,
        "updated_at": int(row["updated_at"]),
    }


def upsert_item_curation(
    main_conn: sqlite3.Connection,
    db_path: Path | str,
    *,
    item_id: int,
    starred: Optional[bool] = None,
    digestion_override: Optional[str] = None,
    clear_digestion_override: bool = False,
    custom_category: Optional[str] = None,
    clear_custom_category: bool = False,
    custom_tags: Optional[Sequence[str]] = None,
    clear_custom_tags: bool = False,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    exists = main_conn.execute("SELECT 1 FROM items WHERE id = ? LIMIT 1", (int(item_id),)).fetchone()
    if exists is None:
        raise KeyError(f"Item {item_id} not found")

    next_digestion: Optional[str] = None
    if not clear_digestion_override and digestion_override is not None:
        clean_dig = str(digestion_override).strip().lower()
        if clean_dig not in VALID_DIGESTION_OVERRIDES:
            raise CurationValidationError("digestion_override must be 'deep' or 'dismissed'")
        next_digestion = clean_dig

    next_cat: Optional[str] = None
    if not clear_custom_category and custom_category is not None:
        next_cat = normalize_curation_category(custom_category)

    sanitized_tags: Optional[List[str]] = None
    if not clear_custom_tags and custom_tags is not None:
        sanitized_tags = _sanitize_custom_tags(custom_tags)

    ts_ms = int(now_ms if now_ms is not None else time.time() * 1000)

    current_db_id = _read_db_id_from_conn(main_conn)
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=True, database_id=current_db_id)
        if conn is None:
            raise CurationValidationError("Item curation requires a file-backed database")
        existing = conn.execute(
            "SELECT * FROM item_curation WHERE item_id = ? LIMIT 1",
            (int(item_id),),
        ).fetchone()

        cur_starred = int(existing["starred"]) if existing is not None else 0
        cur_digestion = existing["digestion_override"] if existing is not None else None
        cur_category = existing["custom_category"] if existing is not None else None
        cur_tags_json = existing["custom_tags"] if existing is not None else None

        final_starred = (1 if starred else 0) if starred is not None else cur_starred
        final_digestion = (
            None
            if clear_digestion_override
            else (next_digestion if digestion_override is not None else cur_digestion)
        )
        final_category = (
            None
            if clear_custom_category
            else (next_cat if custom_category is not None else cur_category)
        )
        final_tags_json = (
            None
            if clear_custom_tags
            else (
                (json.dumps(sanitized_tags, ensure_ascii=False) if sanitized_tags else None)
                if sanitized_tags is not None
                else cur_tags_json
            )
        )

        if (
            final_starred == 0
            and final_digestion is None
            and final_category is None
            and final_tags_json is None
        ):
            conn.execute("DELETE FROM item_curation WHERE item_id = ?", (int(item_id),))
            conn.commit()
            return {
                "item_id": int(item_id),
                "starred": False,
                "digestion_override": None,
                "custom_category": None,
                "custom_tags": None,
                "updated_at": ts_ms,
            }

        conn.execute(
            """
            INSERT INTO item_curation (
                item_id, starred, digestion_override, custom_category, custom_tags, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                starred = excluded.starred,
                digestion_override = excluded.digestion_override,
                custom_category = excluded.custom_category,
                custom_tags = excluded.custom_tags,
                updated_at = excluded.updated_at
            """,
            (int(item_id), final_starred, final_digestion, final_category, final_tags_json, ts_ms),
        )
        conn.commit()
        saved = conn.execute("SELECT * FROM item_curation WHERE item_id = ? LIMIT 1", (int(item_id),)).fetchone()
        if saved is None:
            raise RuntimeError("Failed to read back saved curation record")
        return _row_to_curation_dict(saved)


def enrich_items_with_curation(
    db_path: Path | str,
    item_ids: Iterable[int],
) -> Dict[int, Dict[str, Any]]:
    clean_ids = sorted({int(i) for i in item_ids if int(i) > 0})
    if not clean_ids:
        return {}
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return {}
        out: Dict[int, Dict[str, Any]] = {}
        for start in range(0, len(clean_ids), 500):
            chunk = clean_ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT * FROM item_curation WHERE item_id IN ({placeholders})",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                out[int(r["item_id"])] = _row_to_curation_dict(r)
        return out


def get_curated_category_map(
    db_path: Path | str,
    item_ids: Iterable[int],
) -> Dict[int, str]:
    clean_ids = sorted({int(i) for i in item_ids if int(i) > 0})
    if not clean_ids:
        return {}
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return {}
        out: Dict[int, str] = {}
        for start in range(0, len(clean_ids), 500):
            chunk = clean_ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT item_id, custom_category
                FROM item_curation
                WHERE item_id IN ({placeholders}) AND custom_category IS NOT NULL
                """,
                tuple(chunk),
            ).fetchall()
            for r in rows:
                out[int(r["item_id"])] = str(r["custom_category"])
        return out


def get_all_curated_categories(db_path: Path | str) -> Dict[int, str]:
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return {}
        rows = conn.execute(
            "SELECT item_id, custom_category FROM item_curation WHERE custom_category IS NOT NULL"
        ).fetchall()
        return {int(r["item_id"]): str(r["custom_category"]) for r in rows}


def get_starred_item_ids(db_path: Path | str, *, limit: int = 200) -> List[int]:
    """Return starred item IDs ordered by most recently curated first."""
    safe_limit = max(1, min(1000, int(limit)))
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return []
        rows = conn.execute(
            """
            SELECT item_id
            FROM item_curation
            WHERE starred = 1 AND (digestion_override IS NULL OR digestion_override != 'dismissed')
            ORDER BY updated_at DESC, item_id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
        return [int(r["item_id"]) for r in rows]


def curation_category_signature(db_path: Path | str) -> Optional[str]:
    """Deterministic SQLite content digest over (item_id, custom_category) rows."""
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return None
        rows = conn.execute(
            """
            SELECT item_id, custom_category
            FROM item_curation
            WHERE custom_category IS NOT NULL
            ORDER BY item_id ASC
            """
        ).fetchall()
        if not rows:
            return None
        digest = hashlib.sha256()
        for r in rows:
            digest.update(f"{int(r['item_id'])}:{str(r['custom_category'])}\n".encode("utf-8"))
        return f"{len(rows)}:{digest.hexdigest()[:16]}"


def sanitize_feed_host(url_or_host: str) -> str:
    raw = (url_or_host or "").strip()
    if not raw or len(raw) > 2048 or any(ord(c) <= 32 or ord(c) == 127 for c in raw):
        raise CurationValidationError("Invalid feed host")
    if "://" in raw:
        parsed = urlsplit(raw)
        if parsed.scheme not in ("http", "https"):
            raise CurationValidationError("Feed URL must use http or https")
        host = (parsed.hostname or "").strip().lower().rstrip(".")
    else:
        host = raw.lower().strip().rstrip(".")
    if host.startswith("www.") and host.count(".") >= 2:
        host = host[4:]
    if (
        not host
        or len(host) > 253
        or "%" in host
        or host == "localhost"
        or host.endswith(_BLOCKED_FEED_SUFFIXES)
    ):
        raise CurationValidationError("Private or invalid feed host")
    ip_obj = None
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if (
            getattr(ip_obj, "scope_id", None) is not None
            or not ip_obj.is_global
            or ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_unspecified
            or ip_obj.is_reserved
            or getattr(ip_obj, "is_site_local", False)
            or getattr(ip_obj, "ipv4_mapped", None) is not None
        ):
            raise CurationValidationError("Non-public IP feed host rejected")
        return host
    if not _HOST_RE.fullmatch(host):
        raise CurationValidationError("Invalid domain format for feed host")
    return host


def record_feed_session(
    db_path: Path | str,
    *,
    url_or_host: str,
    channel: Optional[str] = "soc",
    started_at: int,
    active_dwell_ms: int,
    scroll_bursts: int = 0,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    host = sanitize_feed_host(url_or_host)
    if channel is None or not str(channel).strip():
        clean_ch = "other"
    else:
        raw_ch = str(channel).strip().lower()
        clean_ch = raw_ch if raw_ch in VALID_FEED_CHANNELS else "other"
    dwell = max(0, min(86_400_000, int(active_dwell_ms)))
    bursts = max(0, min(10_000, int(scroll_bursts)))
    start_ts = int(started_at)
    if start_ts < 0 or start_ts > 253_402_300_799_999:
        raise CurationValidationError("started_at out of valid timestamp bounds")
    if dwell <= 0:
        return {"recorded": 0, "host": host}

    ts_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=True)
        if conn is None:
            return {"recorded": 0, "host": host}
        conn.execute(
            """
            INSERT INTO feed_sessions (
                host, channel, started_at, active_dwell_ms, scroll_bursts, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(host, started_at) DO UPDATE SET
                active_dwell_ms = MAX(feed_sessions.active_dwell_ms, excluded.active_dwell_ms),
                scroll_bursts = MAX(feed_sessions.scroll_bursts, excluded.scroll_bursts),
                updated_at = excluded.updated_at
            """,
            (host, clean_ch, start_ts, dwell, bursts, ts_ms),
        )
        conn.commit()
    return {"recorded": 1, "host": host}


def summarize_feed_snacking(
    db_path: Path | str,
    *,
    from_ts: int,
    to_ts: int,
    tz_offset_minutes: int = 0,
    top_limit: int = 5,
) -> Dict[str, Any]:
    empty = {
        "total_dwell_ms": 0,
        "session_count": 0,
        "scroll_bursts": 0,
        "hourly_dwell_ms": {},
        "top_hosts": [],
    }
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return empty
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS cnt,
                COALESCE(SUM(active_dwell_ms), 0) AS dwell_sum,
                COALESCE(SUM(scroll_bursts), 0) AS burst_sum
            FROM feed_sessions
            WHERE started_at >= ? AND started_at <= ?
            """,
            (int(from_ts), int(to_ts)),
        ).fetchone()
        session_count = int(agg["cnt"] or 0)
        if session_count == 0:
            return empty

        offset_ms = int(tz_offset_minutes) * 60_000
        hr_rows = conn.execute(
            """
            SELECT
                CAST(((((started_at + ?) % 86400000) + 86400000) % 86400000) / 3600000 AS INTEGER) AS hr,
                COALESCE(SUM(active_dwell_ms), 0) AS d_ms
            FROM feed_sessions
            WHERE started_at >= ? AND started_at <= ?
            GROUP BY hr
            """,
            (offset_ms, int(from_ts), int(to_ts)),
        ).fetchall()
        hourly = {int(r["hr"]): int(r["d_ms"] or 0) for r in hr_rows if 0 <= int(r["hr"]) < 24}

        host_rows = conn.execute(
            """
            SELECT
                host,
                MAX(channel) AS ch,
                COUNT(*) AS sessions,
                COALESCE(SUM(active_dwell_ms), 0) AS dwell_ms,
                COALESCE(SUM(scroll_bursts), 0) AS bursts
            FROM feed_sessions
            WHERE started_at >= ? AND started_at <= ?
            GROUP BY host
            ORDER BY dwell_ms DESC, sessions DESC, host ASC
            LIMIT ?
            """,
            (int(from_ts), int(to_ts), max(1, min(20, int(top_limit)))),
        ).fetchall()

        return {
            "total_dwell_ms": int(agg["dwell_sum"] or 0),
            "session_count": session_count,
            "scroll_bursts": int(agg["burst_sum"] or 0),
            "hourly_dwell_ms": hourly,
            "top_hosts": [
                {
                    "host": str(r["host"]),
                    "channel": str(r["ch"] or "other"),
                    "sessions": int(r["sessions"] or 0),
                    "dwell_ms": int(r["dwell_ms"] or 0),
                    "scroll_bursts": int(r["bursts"] or 0),
                }
                for r in host_rows
            ],
        }


def evict_item_curation(db_path: Path | str, *, item_id: int) -> None:
    with _DB_LOCK:
        conn = _get_curation_conn(db_path, create_if_missing=False)
        if conn is None:
            return
        key = _sidecar_key(db_path)
        try:
            conn.execute("DELETE FROM item_curation WHERE item_id = ?", (int(item_id),))
            conn.commit()
        except sqlite3.Error as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            if _CURATION_CONNS.get(key) is conn:
                _CURATION_CONNS.pop(key, None)
            try:
                conn.close()
            except Exception:
                pass
            logger.warning("Failed to evict curation record (%s)", type(exc).__name__)
            return
        try:
            cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if cp is not None and int(cp[0]) != 0:
                logger.warning(
                    "Curation sidecar WAL checkpoint remained busy (busy=%s, log=%s, checkpointed=%s)",
                    int(cp[0]),
                    int(cp[1]),
                    int(cp[2]),
                )
        except sqlite3.Error as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            if _CURATION_CONNS.get(key) is conn:
                _CURATION_CONNS.pop(key, None)
            try:
                conn.close()
            except Exception:
                pass
            logger.warning("Failed to checkpoint curation sidecar WAL (%s)", type(exc).__name__)


def remove_curation_sidecar(db_path: Path | str) -> None:
    if _is_memory_db(db_path):
        return
    base = curation_sidecar_path(db_path)
    key = _sidecar_key(db_path)
    with _DB_LOCK:
        conn = _CURATION_CONNS.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                Path(f"{base}{suffix}").unlink(missing_ok=True)
            except OSError as exc:
                logger.warning(
                    "Failed to unlink curation sidecar file (%s: %s)",
                    suffix or "main",
                    type(exc).__name__,
                )
