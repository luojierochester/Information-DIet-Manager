"""Enterprise sanitized diagnostics bundle builder (pure stdlib).

Produces a strictly scrubbed JSON payload safe to attach to public GitHub Issues.
Guarantees zero URLs, zero page titles, zero auth tokens/API keys, zero OS
usernames/absolute filesystem paths, and zero raw exception messages.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import re
import sqlite3
from typing import Any, Dict, List, Optional

from .llm_nutrition import nutrition_sidecar_path
from .model_manager import _is_symlink_or_junction, _safe_lstat_regular_file, get_model_hub_status
from .search_engine import fts_sidecar_path
from .taste_curation import curation_sidecar_path

BUNDLE_VERSION = 1
MAX_RECENT_ERRORS = 10
_MAX_VALID_EPOCH_MS = 253402300799999
_VALID_JOURNAL_MODES = frozenset({"delete", "truncate", "persist", "memory", "wal", "off"})
_SAFE_VERSION_RE = re.compile(r"^[0-9A-Za-z._+-]{1,32}$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _epoch_ms_to_utc_iso(value: Any) -> Optional[str]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > _MAX_VALID_EPOCH_MS:
        return None
    try:
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def _is_memory_db(db_path: Optional[Path | str]) -> bool:
    raw = str(db_path or "").strip()
    return not raw or raw == ":memory:" or raw.startswith("file::memory:")


def _regular_sidecar_exists(path: Path) -> bool:
    return _safe_lstat_regular_file(path) is not None


def _safe_table_count(conn: sqlite3.Connection, table_name: str) -> int:
    if table_name not in {"items", "page_visits"}:
        return 0
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0
    except sqlite3.Error:
        return 0


def _read_schema_version(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("PRAGMA user_version").fetchone()
        if row is not None and isinstance(row[0], int) and row[0] > 0:
            return int(row[0])
    except sqlite3.Error:
        pass
    try:
        tables = {
            str(r[0]).lower()
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if {"items", "items_revision", "page_visits", "analysis_jobs"}.issubset(tables):
            return 1
    except sqlite3.Error:
        pass
    return 0


def _read_journal_mode(conn: sqlite3.Connection) -> str:
    try:
        row = conn.execute("PRAGMA journal_mode").fetchone()
        if row is not None and row[0] is not None:
            mode = str(row[0]).strip().lower()
            if mode in _VALID_JOURNAL_MODES:
                return mode
    except sqlite3.Error:
        pass
    return "unknown"


def _read_primary_database_id(conn: sqlite3.Connection) -> Optional[str]:
    try:
        row = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()
        if row is not None and row[0]:
            return str(row[0])
    except sqlite3.Error:
        pass
    return None


def _count_feed_sessions_readonly(
    db_path: Optional[Path],
    *,
    primary_database_id: Optional[str],
) -> int:
    if db_path is None or _is_memory_db(db_path):
        return 0
    curation_path = curation_sidecar_path(db_path)
    if _safe_lstat_regular_file(curation_path) is None:
        return 0
    for suffix in ("-wal", "-shm", "-journal"):
        if _is_symlink_or_junction(Path(f"{curation_path}{suffix}")):
            return 0
    sidecar_conn: Optional[sqlite3.Connection] = None
    try:
        uri = f"{curation_path.resolve().as_uri()}?mode=ro"
        sidecar_conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        sidecar_conn.execute("PRAGMA trusted_schema = OFF")
        if primary_database_id:
            try:
                meta = sidecar_conn.execute(
                    "SELECT value FROM sidecar_meta WHERE key = 'database_id'"
                ).fetchone()
                if meta is not None and meta[0] and str(meta[0]) != primary_database_id:
                    return 0
            except sqlite3.Error:
                pass
        row = sidecar_conn.execute("SELECT COUNT(*) FROM feed_sessions").fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0
    except (OSError, ValueError, sqlite3.Error):
        return 0
    finally:
        if sidecar_conn is not None:
            try:
                sidecar_conn.close()
            except Exception:
                pass


def _read_sanitized_recent_errors(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Return at most 10 failed analysis job summaries using strictly fixed safe fields."""
    try:
        rows = conn.execute(
            """
            SELECT finished_at, updated_at, created_at
            FROM analysis_jobs
            WHERE status = 'failed'
            ORDER BY id DESC
            LIMIT ?
            """,
            (MAX_RECENT_ERRORS,),
        ).fetchall()
    except sqlite3.Error:
        return []

    sanitized: List[Dict[str, Any]] = []
    for row in rows:
        raw_ts = row[0] if row[0] is not None else (row[1] if row[1] is not None else row[2])
        sanitized.append({
            "code": "analysis_failed",
            "status": "failed",
            "timestamp": _epoch_ms_to_utc_iso(raw_ts),
        })
    return sanitized


def _detect_sidecars(db_path: Optional[Path]) -> Dict[str, bool]:
    if db_path is None or _is_memory_db(db_path):
        return {
            "fts5": False,
            "curation": False,
            "nutrition": False,
            "diet_mode": False,
        }
    return {
        "fts5": _regular_sidecar_exists(fts_sidecar_path(db_path)),
        "curation": _regular_sidecar_exists(curation_sidecar_path(db_path)),
        "nutrition": _regular_sidecar_exists(nutrition_sidecar_path(db_path)),
        "diet_mode": _regular_sidecar_exists(Path(f"{db_path}.diet_mode.json")),
    }


def _sanitize_app_version(app_version: str) -> str:
    clean = str(app_version or "").strip()
    if _SAFE_VERSION_RE.fullmatch(clean):
        return clean
    return "unknown"


def build_diagnostics_bundle(
    conn: sqlite3.Connection,
    db_path: Optional[Path] = None,
    *,
    app_version: str = "0.6.0",
    model_status: Optional[Dict[str, Any]] = None,
    probe_ollama: bool = True,
) -> Dict[str, Any]:
    """Build an enterprise scrubbed diagnostics bundle safe for GitHub Issues."""
    primary_db_id = _read_primary_database_id(conn)
    schema_version = _read_schema_version(conn)
    journal_mode = _read_journal_mode(conn)
    item_count = _safe_table_count(conn, "items")
    visit_count = _safe_table_count(conn, "page_visits")
    feed_session_count = _count_feed_sessions_readonly(db_path, primary_database_id=primary_db_id)
    sidecars = _detect_sidecars(db_path)
    recent_errors = _read_sanitized_recent_errors(conn)

    status = model_status if model_status is not None else get_model_hub_status(
        db_path,
        probe_ollama=probe_ollama,
    )
    engine_tier = str(status.get("engine_tier") or "heuristic_only")
    if engine_tier not in {"ollama_hybrid", "onnx_local", "heuristic_only"}:
        engine_tier = "heuristic_only"
    ollama_info = status.get("ollama") if isinstance(status.get("ollama"), dict) else {}

    return {
        "bundle_version": BUNDLE_VERSION,
        "generated_at": _utc_now_iso(),
        "app_version": _sanitize_app_version(app_version),
        "platform": {
            "os": platform.system(),
            "python_version": platform.python_version(),
            "arch": platform.machine(),
        },
        "database": {
            "schema_version": schema_version,
            "journal_mode": journal_mode,
            "item_count": item_count,
            "visit_count": visit_count,
            "feed_session_count": feed_session_count,
            "sidecars": sidecars,
        },
        "engine": {
            "tier": engine_tier,
            "onnx_runtime_available": bool(status.get("onnx_runtime_available", False)),
            "ollama_configured": bool(ollama_info.get("configured", False)),
        },
        "recent_errors": recent_errors,
        "privacy_guarantees": {
            "contains_urls": False,
            "contains_titles": False,
            "contains_tokens": False,
            "contains_user_paths": False,
        },
    }
