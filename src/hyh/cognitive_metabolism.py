"""Cognitive Metabolism Engine: 3-Ring Nutrition Metrics, 24h Circadian Spectrum,
Deterministic 256-d Semantic PCA Constellation, Serendipity Resurfacing, and Diet Modes.

Strictly separates measured attention telemetry (page_visits) from experimental
vector/semantic dispersion, never fabricating values when inputs are absent.
"""

from __future__ import annotations

import glob
import json
import logging
import math
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .local_analysis_pipeline import classify_items_categories
from .security import (
    fsync_directory,
    is_symlink_or_reparse_point,
    open_private_file_nofollow,
    protect_private_files,
)
from .taste_curation import (
    _CATEGORY_INPUT_MAP,
    _read_current_database_id,
    _read_db_id_from_conn,
    enrich_items_with_curation,
    get_starred_item_ids,
    summarize_feed_snacking,
)

try:
    import numpy as _np
except Exception:  # pragma: no cover
    _np = None  # type: ignore[assignment]


VALID_DIET_MODES: dict[str, dict[str, Any]] = {
    "balanced": {
        "id": "balanced",
        "target_deep_pct": 35.0,
        "max_rapid_switch_pct": 35.0,
        "target_entropy_pct": 50.0,
        "restricted_channels": [],
        "rapid_switch_threshold": 4,
        "feed_snack_budget_minutes": 5,
        "feed_scroll_burst_limit": 12,
        "sodium_sensitivity": "standard",
    },
    "deep_work": {
        "id": "deep_work",
        "target_deep_pct": 55.0,
        "max_rapid_switch_pct": 20.0,
        "target_entropy_pct": 35.0,
        "restricted_channels": [],
        "rapid_switch_threshold": 3,
        "feed_snack_budget_minutes": 3,
        "feed_scroll_burst_limit": 8,
        "sodium_sensitivity": "standard",
    },
    "exploration": {
        "id": "exploration",
        "target_deep_pct": 30.0,
        "max_rapid_switch_pct": 40.0,
        "target_entropy_pct": 68.0,
        "restricted_channels": [],
        "rapid_switch_threshold": 6,
        "feed_snack_budget_minutes": 6,
        "feed_scroll_burst_limit": 14,
        "sodium_sensitivity": "relaxed",
    },
    "detox": {
        "id": "detox",
        "target_deep_pct": 40.0,
        "max_rapid_switch_pct": 15.0,
        "target_entropy_pct": 45.0,
        "restricted_channels": [],
        "rapid_switch_threshold": 3,
        "feed_snack_budget_minutes": 2,
        "feed_scroll_burst_limit": 6,
        "sodium_sensitivity": "strict",
    },
}

_MODE_LOCK = threading.Lock()
_MEMORY_MODES: dict[str, tuple[str, int, str | None]] = {}
_MAX_DIET_MODE_BYTES = 8192
logger = logging.getLogger(__name__)


def _is_memory_db(db_path: str | Path) -> bool:
    raw = str(db_path or "")
    return not raw or raw == ":memory:" or raw.startswith("file::memory:")


def _mode_cache_key(db_path: str | Path) -> str:
    raw = str(db_path or "")
    if _is_memory_db(raw):
        return raw
    try:
        return str(Path(raw).expanduser().resolve())
    except OSError:
        return str(Path(raw))


def _normalize_database_id(database_id: str | None) -> str | None:
    if database_id is None:
        return None
    if not isinstance(database_id, str):
        raise ValueError("database_id must be a str or None")
    clean = database_id.strip()
    return clean or None


def _canonical_metabolism_channel(raw: Any) -> str:
    if raw is None:
        return "other"
    cleaned = str(raw).strip().lower()
    if not cleaned:
        return "other"
    mapped = _CATEGORY_INPUT_MAP.get(cleaned)
    return mapped.lower() if mapped is not None else "other"


def _mode_sidecar_path(db_path: str | Path) -> Path | None:
    raw = str(db_path or "")
    if _is_memory_db(raw):
        return None
    p = Path(raw)
    return p.with_name(f"{p.name}.diet_mode.json")


def get_active_diet_mode(
    db_path: str | Path,
    *,
    database_id: str | None = None,
) -> dict[str, Any]:
    key = _mode_cache_key(db_path)
    sidecar = _mode_sidecar_path(db_path)
    explicit_db_id = _normalize_database_id(database_id)
    with _MODE_LOCK:
        expected_db_id = explicit_db_id
        if expected_db_id is None and sidecar is not None:
            expected_db_id = _read_current_database_id(db_path)
        if sidecar is not None:
            if os.path.lexists(sidecar):
                if is_symlink_or_reparse_point(sidecar):
                    _MEMORY_MODES.pop(key, None)
                    raise RuntimeError("Diet mode sidecar path must not be a symbolic link.")
                try:
                    fd = open_private_file_nofollow(
                        sidecar, os.O_RDONLY | getattr(os, "O_BINARY", 0)
                    )
                    try:
                        stream = os.fdopen(fd, "rb")
                    except BaseException:
                        os.close(fd)
                        raise
                    with stream:
                        if os.fstat(stream.fileno()).st_size > _MAX_DIET_MODE_BYTES:
                            raise ValueError("diet_mode sidecar exceeds size limit")
                        raw_bytes = stream.read(_MAX_DIET_MODE_BYTES + 1)
                    if len(raw_bytes) > _MAX_DIET_MODE_BYTES:
                        raise ValueError("diet_mode sidecar exceeds size limit")
                    payload = json.loads(raw_bytes.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError("diet_mode sidecar must be a JSON object")
                    raw_mode = payload.get("mode")
                    if not isinstance(raw_mode, str) or raw_mode not in VALID_DIET_MODES:
                        raise ValueError("diet_mode sidecar mode is invalid")
                    raw_updated_at = payload.get("updated_at", 0)
                    if (
                        isinstance(raw_updated_at, bool)
                        or not isinstance(raw_updated_at, int)
                        or raw_updated_at < 0
                    ):
                        raise ValueError("diet_mode sidecar updated_at is invalid")
                    stored_db_id: str | None = None
                    if "database_id" in payload and payload["database_id"] is not None:
                        raw_db_id = payload["database_id"]
                        if not isinstance(raw_db_id, str) or not raw_db_id.strip():
                            raise ValueError("diet_mode sidecar database_id is invalid")
                        stored_db_id = raw_db_id.strip()
                    if (
                        stored_db_id is not None
                        and expected_db_id is not None
                        and stored_db_id != expected_db_id
                    ):
                        _MEMORY_MODES.pop(key, None)
                        try:
                            sidecar.unlink(missing_ok=True)
                        except OSError:
                            pass
                        return _format_diet_mode("balanced", 0)
                    _MEMORY_MODES[key] = (raw_mode, raw_updated_at, stored_db_id)
                except RuntimeError:
                    _MEMORY_MODES.pop(key, None)
                    raise
                except (OSError, UnicodeDecodeError, ValueError, TypeError):
                    _MEMORY_MODES.pop(key, None)
                    return _format_diet_mode("balanced", 0)
            else:
                _MEMORY_MODES.pop(key, None)
                return _format_diet_mode("balanced", 0)
        cached = _MEMORY_MODES.get(key)
        if cached is None:
            return _format_diet_mode("balanced", 0)
        mode_id, updated_at, stored_db_id = cached
        if (
            stored_db_id is not None
            and expected_db_id is not None
            and stored_db_id != expected_db_id
        ):
            _MEMORY_MODES.pop(key, None)
            return _format_diet_mode("balanced", 0)
    return _format_diet_mode(mode_id, updated_at)


def _format_diet_mode(mode_id: str, updated_at: int) -> dict[str, Any]:
    spec = VALID_DIET_MODES.get(mode_id, VALID_DIET_MODES["balanced"])
    return {
        "mode": spec["id"],
        "updated_at": updated_at,
        "targets": {
            "target_deep_pct": spec["target_deep_pct"],
            "max_rapid_switch_pct": spec["max_rapid_switch_pct"],
            "target_entropy_pct": spec["target_entropy_pct"],
            "restricted_channels": list(spec["restricted_channels"]),
            "rapid_switch_threshold": spec["rapid_switch_threshold"],
            "feed_snack_budget_minutes": spec["feed_snack_budget_minutes"],
            "feed_scroll_burst_limit": spec["feed_scroll_burst_limit"],
            "sodium_sensitivity": spec["sodium_sensitivity"],
        },
    }


def set_active_diet_mode(
    db_path: str | Path,
    mode: str,
    *,
    database_id: str | None = None,
) -> dict[str, Any]:
    clean = str(mode or "").strip().lower()
    if clean not in VALID_DIET_MODES:
        raise ValueError(f"Unsupported diet mode: {mode!r}")
    now_ms = int(time.time() * 1000)
    key = _mode_cache_key(db_path)
    sidecar = _mode_sidecar_path(db_path)
    explicit_db_id = _normalize_database_id(database_id)
    with _MODE_LOCK:
        resolved_db_id = explicit_db_id
        if resolved_db_id is None and sidecar is not None:
            resolved_db_id = _read_current_database_id(db_path)
        payload: dict[str, Any] = {"mode": clean, "updated_at": now_ms}
        if resolved_db_id is not None:
            payload["database_id"] = resolved_db_id
        if sidecar is not None:
            if not sidecar.parent.is_dir():
                raise FileNotFoundError(
                    f"Cannot persist diet mode; database directory does not exist: {sidecar.parent}"
                )
            if os.path.lexists(sidecar) and is_symlink_or_reparse_point(sidecar):
                raise RuntimeError("Diet mode sidecar path must not be a symbolic link.")
            tmp = sidecar.with_name(f"{sidecar.name}.{secrets.token_hex(6)}.tmp")
            created = False
            replaced = False
            try:
                fd = open_private_file_nofollow(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                created = True
                try:
                    stream = os.fdopen(fd, "w", encoding="utf-8")
                except BaseException:
                    os.close(fd)
                    raise
                with stream:
                    json.dump(payload, stream, ensure_ascii=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                # Harden permissions on the temp file before atomic swap so lax
                # pre-existing sidecars and retry-after-failure always end private.
                protect_private_files([tmp])
                if os.path.lexists(sidecar) and is_symlink_or_reparse_point(sidecar):
                    raise RuntimeError("Diet mode sidecar path must not be a symbolic link.")
                os.replace(tmp, sidecar)
                replaced = True
                fsync_directory(sidecar.parent)
            finally:
                if created and not replaced:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
        _MEMORY_MODES[key] = (clean, now_ms, resolved_db_id)
    return _format_diet_mode(clean, now_ms)


def remove_diet_mode_sidecar(db_path: str | Path) -> None:
    key = _mode_cache_key(db_path)
    with _MODE_LOCK:
        _MEMORY_MODES.pop(key, None)
        sidecar = _mode_sidecar_path(db_path)
        if sidecar is None:
            return
        targets = [sidecar, sidecar.with_suffix(".tmp")]
        if sidecar.parent.is_dir():
            targets.extend(sidecar.parent.glob(f"{glob.escape(sidecar.name)}.*.tmp"))
        for path in targets:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def _hostname(url: str | None) -> str:
    if not url:
        return ""
    try:
        host = (urlparse(url).hostname or "").strip().lower().rstrip(".")
        if host.startswith("www.") and host.count(".") >= 2:
            host = host[4:]
        return host
    except Exception:
        return ""


def _decode_f32_blob(blob: bytes | memoryview | None, dim: int) -> list[float] | None:
    if blob is None or isinstance(dim, bool) or dim <= 0:
        return None
    try:
        raw = bytes(blob)
    except (TypeError, ValueError):
        return None
    if len(raw) != dim * 4:
        return None
    if _np is not None:
        arr = _np.frombuffer(raw, dtype="<f4")
        if not bool(_np.all(_np.isfinite(arr))):
            return None
        return arr.astype(float).tolist()
    import struct
    vals = list(struct.unpack(f"<{dim}f", raw))
    if not all(math.isfinite(v) for v in vals):
        return None
    return vals


def _project_orthogonal_halves(vectors: list[list[float]]) -> list[tuple[float, float]]:
    """Deterministic pure-Python fallback: project onto two orthogonal halves of centered dimensions."""
    n = len(vectors)
    dim = len(vectors[0])
    mean = [sum(row[d] for row in vectors) / n for d in range(dim)]
    half = max(1, dim // 2)
    raw_xy = []
    for row in vectors:
        cx = sum((row[d] - mean[d]) for d in range(half))
        cy = sum((row[d] - mean[d]) for d in range(half, dim))
        raw_xy.append((cx, cy))
    peak_x = max(max(abs(x) for x, _ in raw_xy), 1e-9)
    peak_y = max(max(abs(y) for _, y in raw_xy), 1e-9)
    return [
        (round(x / peak_x, 4) if math.isfinite(x / peak_x) else 0.0,
         round(y / peak_y, 4) if math.isfinite(y / peak_y) else 0.0)
        for x, y in raw_xy
    ]


def _project_pca_2d(vectors: list[list[float]]) -> list[tuple[float, float]]:
    """Deterministic 2D PCA projection with canonical sign orientation in [-1, 1]."""
    n = len(vectors)
    if n == 0:
        return []
    if n == 1:
        return [(0.0, 0.0)]
    if n == 2:
        return [(-0.55, 0.0), (0.55, 0.0)]

    if _np is not None:
        mat = _np.asarray(vectors, dtype=_np.float64)
        centered = mat - mat.mean(axis=0, keepdims=True)
        if not bool(_np.all(_np.isfinite(centered))):
            return _project_orthogonal_halves(vectors)
        max_abs = float(_np.max(_np.abs(centered)))
        if max_abs < 1e-9:
            # Identical embeddings: arrange cleanly on a small tight cluster ring
            return [
                (round(0.18 * math.cos(2 * math.pi * i / n), 4), round(0.18 * math.sin(2 * math.pi * i / n), 4))
                for i in range(n)
            ]
        try:
            u, s, _vt = _np.linalg.svd(centered, full_matrices=False)
        except _np.linalg.LinAlgError:
            return _project_orthogonal_halves(vectors)
        coords = u[:, :2] * s[:2]
        if coords.shape[1] < 2:
            coords = _np.pad(coords, ((0, 0), (0, 2 - coords.shape[1])))
        # Canonicalize sign using first non-zero element of each component
        for col in range(2):
            col_vals = coords[:, col]
            idx = int(_np.argmax(_np.abs(col_vals)))
            if col_vals[idx] < 0:
                coords[:, col] = -col_vals
            peak = float(_np.max(_np.abs(coords[:, col])))
            if peak > 1e-9:
                coords[:, col] = coords[:, col] / peak
        if not bool(_np.all(_np.isfinite(coords))):
            return _project_orthogonal_halves(vectors)
        return [(round(float(coords[i, 0]), 4), round(float(coords[i, 1]), 4)) for i in range(n)]

    return _project_orthogonal_halves(vectors)


def compute_cognitive_metabolism(
    conn: sqlite3.Connection,
    db_path: str | Path,
    *,
    days: int = 7,
    tz_offset_minutes: int = 0,
    diet_mode: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Compute real 3-ring metabolism, 24h circadian spectrum, 256-d constellation & serendipity."""
    current_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    clamped_days = max(1, min(365, int(days)))
    cutoff_ms = max(0, current_ms - clamped_days * 86_400_000)
    offset_ms = int(tz_offset_minutes) * 60_000

    current_db_id = _read_db_id_from_conn(conn)
    active_mode = get_active_diet_mode(db_path, database_id=current_db_id)
    if diet_mode and diet_mode in VALID_DIET_MODES:
        active_mode = _format_diet_mode(diet_mode, active_mode["updated_at"])

    # 1. Measured Attention Rings + Dual-Ledger Feed Snacking + Previous-Window Delta
    def _query_visit_window(start_ts: int, end_ts: int) -> tuple[int, int, int, int, int, int]:
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total_visits,
                COALESCE(SUM(CASE WHEN active_dwell_ms > 0 THEN 1 ELSE 0 END), 0) AS measured_visits,
                COALESCE(SUM(active_dwell_ms), 0) AS total_dwell_ms,
                COALESCE(SUM(CASE
                    WHEN active_dwell_ms >= 90000 OR (active_dwell_ms >= 45000 AND COALESCE(max_scroll_pct, 0) >= 60)
                    THEN active_dwell_ms ELSE 0 END), 0) AS deep_dwell_ms,
                COALESCE(SUM(CASE
                    WHEN active_dwell_ms >= 90000 OR (active_dwell_ms >= 45000 AND COALESCE(max_scroll_pct, 0) >= 60)
                    THEN 1 ELSE 0 END), 0) AS deep_visits,
                COALESCE(SUM(CASE WHEN active_dwell_ms > 0 AND active_dwell_ms < 15000 THEN 1 ELSE 0 END), 0) AS shallow_visits
            FROM page_visits
            WHERE visited_at >= ? AND visited_at <= ?
            """,
            (start_ts, end_ts),
        ).fetchone()
        return (
            int(agg["total_visits"] or 0),
            int(agg["measured_visits"] or 0),
            int(agg["total_dwell_ms"] or 0),
            int(agg["deep_dwell_ms"] or 0),
            int(agg["deep_visits"] or 0),
            int(agg["shallow_visits"] or 0),
        )

    def _compute_ring_rates_raw(
        v_measured: int,
        v_dwell: int,
        v_deep_dwell: int,
        v_shallow: int,
        f_sessions: int,
        f_dwell: int,
    ) -> tuple[float | None, float | None, float | None]:
        # Feed-only windows (zero measured article page_visits) intentionally return None rings
        # rather than inventing 0% deep-signal or 0% focus-calm reading ratios without article dwell data.
        if v_measured <= 0 or v_dwell <= 0:
            return None, None, None
        combined_sessions = v_measured + f_sessions
        combined_dwell = v_dwell + f_dwell
        if combined_sessions > 0 and combined_dwell > 0:
            d_raw = min(100.0, (v_deep_dwell / combined_dwell) * 100.0)
            r_raw = ((v_shallow + f_sessions) / combined_sessions) * 100.0
            c_raw = max(0.0, 100.0 - r_raw)
            return d_raw, r_raw, c_raw
        return None, None, None

    total_visits, measured_visits, total_dwell_ms, deep_dwell_ms, deep_visits, shallow_visits = (
        _query_visit_window(cutoff_ms, current_ms)
    )
    feed_summary = summarize_feed_snacking(
        db_path,
        from_ts=cutoff_ms,
        to_ts=current_ms,
        tz_offset_minutes=tz_offset_minutes,
    )
    feed_dwell_ms = int(feed_summary["total_dwell_ms"] or 0)
    feed_sessions_count = int(feed_summary["session_count"] or 0)

    deep_raw, rapid_raw, calm_raw = _compute_ring_rates_raw(
        measured_visits, total_dwell_ms, deep_dwell_ms, shallow_visits, feed_sessions_count, feed_dwell_ms
    )
    deep_signal_pct = round(deep_raw, 1) if deep_raw is not None else None
    rapid_switch_pct = round(rapid_raw, 1) if rapid_raw is not None else None
    focus_calm_pct = round(calm_raw, 1) if calm_raw is not None else None

    prev_from_ms = max(0, cutoff_ms - clamped_days * 86_400_000)
    prev_to_ms = cutoff_ms - 1
    _, prev_measured, prev_dwell, prev_deep_dwell, _, prev_shallow = _query_visit_window(prev_from_ms, prev_to_ms)
    prev_feed = summarize_feed_snacking(db_path, from_ts=prev_from_ms, to_ts=prev_to_ms, tz_offset_minutes=tz_offset_minutes)
    prev_feed_dwell = int(prev_feed["total_dwell_ms"] or 0)
    prev_feed_sessions = int(prev_feed["session_count"] or 0)
    prev_deep_raw, _, prev_calm_raw = _compute_ring_rates_raw(
        prev_measured, prev_dwell, prev_deep_dwell, prev_shallow, prev_feed_sessions, prev_feed_dwell
    )

    if (
        prev_measured >= 1
        and prev_deep_raw is not None
        and deep_raw is not None
        and calm_raw is not None
        and prev_calm_raw is not None
    ):
        window_delta: dict[str, Any] = {
            "has_baseline": True,
            "deep_pct_delta": round(deep_raw - prev_deep_raw, 1),
            "focus_calm_delta": round(calm_raw - prev_calm_raw, 1),
            "feed_dwell_delta_ms": feed_dwell_ms - prev_feed_dwell,
            "prev_measured_visits": prev_measured + prev_feed_sessions,
        }
    else:
        window_delta = {
            "has_baseline": False,
            "deep_pct_delta": None,
            "focus_calm_delta": None,
            "feed_dwell_delta_ms": None,
            "prev_measured_visits": prev_measured + prev_feed_sessions,
        }

    # 2. Circadian 24h buckets (items + visits + portal feed snacking)
    circadian = [
        {
            "hour": h,
            "item_count": 0,
            "visit_count": 0,
            "article_dwell_ms": 0,
            "dwell_ms": 0,
            "deep_dwell_ms": 0,
            "feed_dwell_ms": 0,
        }
        for h in range(24)
    ]
    item_hour_rows = conn.execute(
        """
        SELECT CAST((((ts + ?) % 86400000 + 86400000) % 86400000) / 3600000 AS INTEGER) AS hr, COUNT(*) AS cnt
        FROM items
        WHERE ts IS NOT NULL AND ts >= ? AND ts <= ?
        GROUP BY hr
        """,
        (offset_ms, cutoff_ms, current_ms),
    ).fetchall()
    for row in item_hour_rows:
        hr = int(row["hr"])
        if 0 <= hr < 24:
            circadian[hr]["item_count"] = int(row["cnt"] or 0)

    visit_hour_rows = conn.execute(
        """
        SELECT
            CAST((((visited_at + ?) % 86400000 + 86400000) % 86400000) / 3600000 AS INTEGER) AS hr,
            COUNT(*) AS v_cnt,
            COALESCE(SUM(active_dwell_ms), 0) AS d_ms,
            COALESCE(SUM(CASE
                WHEN active_dwell_ms >= 90000 OR (active_dwell_ms >= 45000 AND COALESCE(max_scroll_pct, 0) >= 60)
                THEN active_dwell_ms ELSE 0 END), 0) AS deep_ms
        FROM page_visits
        WHERE visited_at >= ? AND visited_at <= ?
        GROUP BY hr
        """,
        (offset_ms, cutoff_ms, current_ms),
    ).fetchall()
    for row in visit_hour_rows:
        hr = int(row["hr"])
        if 0 <= hr < 24:
            article_ms = int(row["d_ms"] or 0)
            circadian[hr]["visit_count"] = int(row["v_cnt"] or 0)
            circadian[hr]["article_dwell_ms"] = article_ms
            circadian[hr]["dwell_ms"] = article_ms
            circadian[hr]["deep_dwell_ms"] = int(row["deep_ms"] or 0)
    for hr_key, f_ms in (feed_summary.get("hourly_dwell_ms") or {}).items():
        hr = int(hr_key)
        if 0 <= hr < 24 and int(f_ms or 0) > 0:
            circadian[hr]["feed_dwell_ms"] = int(f_ms)
            circadian[hr]["dwell_ms"] += int(f_ms)

    # 3. Load window items + 256-d embeddings for Perspective Entropy & Constellation
    window_rows = conn.execute(
        """
        SELECT
            i.id, i.url, i.title, SUBSTR(COALESCE(i.text, ''), 1, 1200) AS text_head, i.ts, i.channel,
            e.dim, e.vector, e.model,
            COALESCE(v.dwell_sum, 0) AS dwell_ms,
            v.max_scroll AS scroll_pct
        FROM items i
        LEFT JOIN embeddings e ON e.item_id = i.id
        LEFT JOIN (
            SELECT item_id, SUM(active_dwell_ms) AS dwell_sum, MAX(max_scroll_pct) AS max_scroll
            FROM page_visits
            WHERE item_id IS NOT NULL AND visited_at >= ? AND visited_at <= ?
            GROUP BY item_id
        ) v ON v.item_id = i.id
        WHERE i.ts IS NOT NULL AND i.ts >= ? AND i.ts <= ?
        ORDER BY i.ts DESC, i.id DESC
        LIMIT 161
        """,
        (cutoff_ms, current_ms, cutoff_ms, current_ms),
    ).fetchall()
    window_truncated = len(window_rows) > 160
    if window_truncated:
        window_rows = window_rows[:160]
    window_item_ids = {int(row["id"]) for row in window_rows}

    decoded_candidates: list[tuple[sqlite3.Row, str, int, list[float], float]] = []
    group_counts: dict[tuple[str, int], int] = {}
    channel_counts: dict[str, int] = {}
    total_zero_vectors = 0

    for row in window_rows:
        ch = _canonical_metabolism_channel(row["channel"])
        channel_counts[ch] = channel_counts.get(ch, 0) + 1
        if row["vector"] is None or row["dim"] is None:
            continue
        dim = int(row["dim"])
        vec = _decode_f32_blob(row["vector"], dim)
        if vec is None:
            continue
        model_key = str(row["model"]).strip() if row["model"] is not None else ""
        norm = math.sqrt(math.fsum(x * x for x in vec))
        if not math.isfinite(norm):
            continue
        if norm <= 1e-9:
            total_zero_vectors += 1
        else:
            key_pair = (model_key, dim)
            group_counts[key_pair] = group_counts.get(key_pair, 0) + 1
        decoded_candidates.append((row, model_key, dim, vec, norm))

    target_model: str = ""
    target_dim: int | None = None
    if group_counts:
        # Dict preserves newest-first insertion order; pick highest count, newest on tie.
        best_pair = max(group_counts.items(), key=lambda item: item[1])[0]
        target_model, target_dim = best_pair

    embedded_items: list[dict[str, Any]] = []
    zero_vector_count = 0
    for row, model_key, dim, vec, norm in decoded_candidates:
        if target_dim is not None and (dim != target_dim or model_key != target_model):
            continue
        if norm <= 1e-9:
            zero_vector_count += 1
            continue
        unit_vec = [x / norm for x in vec]
        embedded_items.append({
            "id": int(row["id"]),
            "url": row["url"],
            "title": row["title"] or "",
            "text": row["text_head"] or "",
            "domain": _hostname(row["url"]),
            "channel": str(row["channel"] or "other"),
            "canonical_channel": _canonical_metabolism_channel(row["channel"]),
            "ts": row["ts"],
            "dwell_ms": int(row["dwell_ms"] or 0),
            "scroll_pct": int(row["scroll_pct"]) if row["scroll_pct"] is not None else None,
            "vec": unit_vec,
        })
    if target_dim is None:
        zero_vector_count = total_zero_vectors

    # Compute O(N*D) Perspective Entropy
    perspective_entropy_pct: float | None = None
    mean_pairwise_similarity: float | None = None
    n_emb = len(embedded_items)
    if n_emb >= 3 and target_dim:
        if _np is not None:
            vmat = _np.asarray([it["vec"] for it in embedded_items], dtype=_np.float64)
            sum_vec = vmat.sum(axis=0)
            sum_norm_sq = float(_np.dot(sum_vec, sum_vec))
        else:
            sum_vec_py = [0.0] * target_dim
            for it in embedded_items:
                for d, val in enumerate(it["vec"]):
                    sum_vec_py[d] += val
            sum_norm_sq = math.fsum(x * x for x in sum_vec_py)

        mean_cos = (sum_norm_sq - n_emb) / (n_emb * (n_emb - 1))
        if math.isfinite(mean_cos):
            mean_cos = max(-1.0, min(1.0, mean_cos))
            mean_pairwise_similarity = round(mean_cos, 4)
            angular_diversity = max(0.0, min(1.0, 1.0 - max(0.0, mean_cos)))

            total_ch = sum(channel_counts.values())
            if total_ch > 0 and len(channel_counts) > 1:
                shannon = -sum((c / total_ch) * math.log(c / total_ch) for c in channel_counts.values() if c > 0)
                # Normalize against ln(5) so balancing 5+ categories saturates diversity at 100%.
                norm_shannon = min(1.0, shannon / math.log(5.0))
            else:
                norm_shannon = 0.0

            perspective_entropy_pct = round(min(100.0, (0.76 * angular_diversity + 0.24 * norm_shannon) * 100.0), 1)

    # 4. Build 256-d Semantic Constellation (up to 120 stars for crisp visual density & full category coverage)
    galaxy_items = embedded_items[:120]
    constellation_nodes: list[dict[str, Any]] = []
    constellation_edges: list[dict[str, Any]] = []
    cross_domain_bridges = 0
    cross_topic_bridges = 0

    def _select_node_neighbors(
        node_idx: int,
        row_sims: list[tuple[float, int]],
    ) -> list[tuple[float, int]]:
        row_sims.sort(key=lambda pair: (pair[0], -pair[1]), reverse=True)
        selected = list(row_sims[:2])
        selected_indices = {j for _, j in selected}
        cat_i = galaxy_items[node_idx]["category"]
        for s_val, j in row_sims:
            if galaxy_items[j]["category"] != cat_i:
                if j not in selected_indices:
                    selected.append((s_val, j))
                break
        return selected

    if len(galaxy_items) >= 3 and target_dim:
        try:
            galaxy_categories = classify_items_categories(
                galaxy_items,
                db_path=db_path,
                fallback_on_onnx_error=True,
            )
        except (RuntimeError, OSError, ValueError) as exc:
            logger.warning(
                "Constellation classification failed (%s); falling back to canonical channel",
                type(exc).__name__,
            )
            galaxy_categories = [it["canonical_channel"] for it in galaxy_items]
        for it, cat_key in zip(galaxy_items, galaxy_categories):
            it["category"] = cat_key
        coords = _project_pca_2d([it["vec"] for it in galaxy_items])
        for it, (x, y) in zip(galaxy_items, coords):
            constellation_nodes.append({
                "id": it["id"],
                "title": it["title"],
                "url": it["url"],
                "domain": it["domain"],
                "channel": it["channel"],
                "category": it["category"],
                "ts": it["ts"],
                "x": x,
                "y": y,
                "dwell_ms": it["dwell_ms"],
                "scroll_pct": it["scroll_pct"],
            })

        # Pairwise cosine edges (120x120 is tiny: < 0.4ms in NumPy)
        g_len = len(galaxy_items)
        candidate_edges: list[tuple[float, int, int, bool, bool]] = []
        if _np is not None:
            gmat = _np.asarray([it["vec"] for it in galaxy_items], dtype=_np.float32)
            gnorms = _np.linalg.norm(gmat, axis=1, keepdims=True)
            gnorms = _np.where(gnorms > 1e-9, gnorms, 1.0)
            gmat = gmat / gnorms
            sim_mat = gmat @ gmat.T
            for i in range(g_len):
                row_sims: list[tuple[float, int]] = []
                for j in range(g_len):
                    if i == j:
                        continue
                    s_val = float(sim_mat[i, j])
                    if math.isfinite(s_val) and s_val >= 0.28:
                        row_sims.append((s_val, j))
                for s_val, j in _select_node_neighbors(i, row_sims):
                    a, b = (i, j) if i < j else (j, i)
                    is_cross_topic = galaxy_items[a]["category"] != galaxy_items[b]["category"]
                    is_bridge = (
                        is_cross_topic
                        or galaxy_items[a]["canonical_channel"] != galaxy_items[b]["canonical_channel"]
                        or (
                            bool(galaxy_items[a]["domain"])
                            and bool(galaxy_items[b]["domain"])
                            and galaxy_items[a]["domain"] != galaxy_items[b]["domain"]
                        )
                    )
                    candidate_edges.append((s_val, a, b, is_bridge, is_cross_topic))
        else:
            for i in range(g_len):
                row_sims = []
                vi = galaxy_items[i]["vec"]
                for j in range(g_len):
                    if i == j:
                        continue
                    vj = galaxy_items[j]["vec"]
                    s_val = math.fsum(x * y for x, y in zip(vi, vj))
                    if math.isfinite(s_val) and s_val >= 0.28:
                        row_sims.append((s_val, j))
                for s_val, j in _select_node_neighbors(i, row_sims):
                    a, b = (i, j) if i < j else (j, i)
                    is_cross_topic = galaxy_items[a]["category"] != galaxy_items[b]["category"]
                    is_bridge = (
                        is_cross_topic
                        or galaxy_items[a]["canonical_channel"] != galaxy_items[b]["canonical_channel"]
                        or (
                            bool(galaxy_items[a]["domain"])
                            and bool(galaxy_items[b]["domain"])
                            and galaxy_items[a]["domain"] != galaxy_items[b]["domain"]
                        )
                    )
                    candidate_edges.append((s_val, a, b, is_bridge, is_cross_topic))

        seen_pairs: set[tuple[int, int]] = set()
        candidate_edges.sort(key=lambda t: t[0], reverse=True)
        for s_val, a, b, is_bridge, is_cross_topic in candidate_edges:
            if (a, b) in seen_pairs:
                continue
            seen_pairs.add((a, b))
            if is_bridge:
                cross_domain_bridges += 1
            if is_cross_topic:
                cross_topic_bridges += 1
            constellation_edges.append({
                "source": galaxy_items[a]["id"],
                "target": galaxy_items[b]["id"],
                "similarity": round(s_val, 3),
                "bridge": is_bridge,
                "cross_topic": is_cross_topic,
            })
            if len(constellation_edges) >= 110:
                break

    # 5. Serendipity Resurfacing: match recent reading focus against earlier archive gems
    serendipity_gems: list[dict[str, Any]] = []
    if target_dim:
        recent_focus = embedded_items[: min(5, len(embedded_items))]
        recent_ids = {it["id"] for it in recent_focus}
        if recent_focus:
            archive_select = """
                SELECT
                    i.id, i.url, i.title, i.ts, i.channel,
                    e.dim, e.vector, e.model,
                    COALESCE(v.dwell_sum, 0) AS dwell_ms,
                    v.max_scroll AS scroll_pct
                FROM items i
                JOIN embeddings e ON e.item_id = i.id
                LEFT JOIN (
                    SELECT item_id, SUM(active_dwell_ms) AS dwell_sum, MAX(max_scroll_pct) AS max_scroll
                    FROM page_visits
                    WHERE item_id IS NOT NULL
                    GROUP BY item_id
                ) v ON v.item_id = i.id
                WHERE e.dim = ? AND e.vector IS NOT NULL
            """
            model_clause = (
                " AND e.model = ?"
                if target_model
                else " AND (e.model IS NULL OR TRIM(e.model) = '')"
            )
            base_params: list[Any] = [target_dim]
            if target_model:
                base_params.append(target_model)

            # 1) Prioritize archived items outside the active window (most recently archived first)
            #    so users with >400 items still resurface gems beyond the oldest 400 ever saved.
            archive_by_id: dict[int, sqlite3.Row] = {}
            outside_rows = conn.execute(
                archive_select + model_clause + " AND i.ts IS NOT NULL AND i.ts < ? ORDER BY i.ts DESC, i.id DESC LIMIT 400",
                tuple(base_params + [cutoff_ms]),
            ).fetchall()
            for r in outside_rows:
                archive_by_id[int(r["id"])] = r

            # 2) Always include starred gems from any archive depth (even beyond top 400).
            starred_ids = [
                sid for sid in get_starred_item_ids(db_path, limit=200)
                if sid not in archive_by_id and sid not in recent_ids
            ]
            if starred_ids:
                placeholders = ",".join("?" for _ in starred_ids)
                starred_rows = conn.execute(
                    archive_select + model_clause + f" AND i.id IN ({placeholders})",
                    tuple(base_params + starred_ids),
                ).fetchall()
                for r in starred_rows:
                    archive_by_id[int(r["id"])] = r

            # 3) If no/few outside-window archived items exist (e.g. fresh DB), include older/in-window fallback pool.
            if len(outside_rows) < 20:
                fallback_rows = conn.execute(
                    archive_select + model_clause + " ORDER BY COALESCE(i.ts, 0) ASC, i.id ASC LIMIT 200",
                    tuple(base_params),
                ).fetchall()
                for r in fallback_rows:
                    rid = int(r["id"])
                    if rid not in archive_by_id:
                        archive_by_id[rid] = r

            archive_rows = list(archive_by_id.values())

            curation_by_id = enrich_items_with_curation(
                db_path, [int(r["id"]) for r in archive_rows]
            )
            older_gems: list[tuple[float, dict[str, Any]]] = []
            fallback_gems: list[tuple[float, dict[str, Any]]] = []
            for row in archive_rows:
                cand_id = int(row["id"])
                if cand_id in recent_ids:
                    continue
                cand_ts = row["ts"]
                if cand_ts is not None and int(cand_ts) > current_ms:
                    continue
                curation = curation_by_id.get(cand_id, {})
                if curation.get("digestion_override") == "dismissed":
                    continue
                cand_vec = _decode_f32_blob(row["vector"], target_dim)
                if cand_vec is None:
                    continue
                cand_norm = math.sqrt(math.fsum(x * x for x in cand_vec))
                if not math.isfinite(cand_norm) or cand_norm <= 1e-9:
                    continue
                cand_unit = [x / cand_norm for x in cand_vec]
                best_sim = -1.0
                best_anchor_title = ""
                for anchor in recent_focus:
                    if anchor["id"] == cand_id:
                        continue
                    sim = math.fsum(a * b for a, b in zip(cand_unit, anchor["vec"]))
                    if not math.isfinite(sim):
                        continue
                    sim = max(-1.0, min(1.0, sim))
                    if sim > best_sim:
                        best_sim = sim
                        best_anchor_title = anchor["title"]
                if best_sim < 0.26:
                    continue
                dwell_ms = max(0, int(row["dwell_ms"] or 0))
                is_starred = bool(curation.get("starred"))
                depth_bonus = (1.0 + 0.12 * math.log1p(dwell_ms / 10000.0)) * (1.18 if is_starred else 1.0)
                rank_score = best_sim * depth_bonus
                entry = (
                    rank_score,
                    {
                        "id": cand_id,
                        "title": row["title"] or "",
                        "url": row["url"],
                        "domain": _hostname(row["url"]),
                        "channel": str(row["channel"] or "other"),
                        "ts": row["ts"],
                        "similarity_pct": int(round(min(100.0, max(1.0, best_sim * 100.0)))),
                        "anchor_title": best_anchor_title,
                        "dwell_ms": dwell_ms,
                        "scroll_pct": int(row["scroll_pct"]) if row["scroll_pct"] is not None else None,
                        "starred": is_starred,
                    },
                )
                is_older = (
                    cand_id not in window_item_ids
                    and cand_ts is not None
                    and int(cand_ts) < cutoff_ms
                )
                if is_older:
                    older_gems.append(entry)
                else:
                    fallback_gems.append(entry)
            chosen_pool = older_gems if older_gems else fallback_gems
            chosen_pool.sort(key=lambda item: item[0], reverse=True)
            serendipity_gems = [item[1] for item in chosen_pool[:3]]

    return {
        "schema_version": 1,
        "generated_at": current_ms,
        "window_days": clamped_days,
        "window_truncated": window_truncated,
        "diet_mode": active_mode,
        "rings": {
            "deep_signal": {
                "score": deep_signal_pct,
                "target": active_mode["targets"]["target_deep_pct"],
                "provenance": "measured_visits",
                "total_visits": total_visits,
                "total_dwell_ms": total_dwell_ms + feed_dwell_ms,
                "deep_dwell_ms": deep_dwell_ms,
                "feed_dwell_ms": feed_dwell_ms,
            },
            "focus_calm": {
                "score": focus_calm_pct,
                "rapid_switch_pct": rapid_switch_pct,
                "target": round(100.0 - active_mode["targets"]["max_rapid_switch_pct"], 1),
                "provenance": "measured_visits",
                "shallow_visits": shallow_visits,
                "feed_sessions": feed_sessions_count,
            },
            "perspective_entropy": {
                "score": perspective_entropy_pct,
                "mean_similarity": mean_pairwise_similarity,
                "target": active_mode["targets"]["target_entropy_pct"],
                "provenance": "experimental_vector_entropy",
                "embedded_count": n_emb,
                "zero_vector_count": zero_vector_count,
            },
        },
        "circadian_hours": circadian,
        "constellation": {
            "dim": target_dim,
            "node_count": len(constellation_nodes),
            "edge_count": len(constellation_edges),
            "cross_domain_bridges": cross_domain_bridges,
            "cross_topic_bridges": cross_topic_bridges,
            "nodes": constellation_nodes,
            "edges": constellation_edges,
        },
        "serendipity": serendipity_gems,
        "feed_snacking": {
            "total_dwell_ms": feed_dwell_ms,
            "session_count": feed_sessions_count,
            "scroll_bursts": int(feed_summary.get("scroll_bursts") or 0),
            "top_hosts": list(feed_summary.get("top_hosts") or []),
        },
        "window_delta": window_delta,
    }
