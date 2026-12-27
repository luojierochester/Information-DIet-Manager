"""Per-visit attention telemetry, revisit aggregation, and context-switching analytics."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from .models import VisitTelemetryAck, VisitTelemetryRequest
from .utils import normalize_url, sanitize_ingest_url, sha256_hex
from .visualization_cache import format_timezone_label

DEEP_READ_THRESHOLD_MS = 120_000   # >= 2 minutes active visible reading
SKIM_VISIT_THRESHOLD_MS = 15_000   # < 15 seconds quick bounce / skim
RAPID_SWITCH_GAP_MS = 20_000       # consecutive visits separated by < 20s

CHANNEL_CANONICAL_KEYS = ("ent", "edu", "news", "soc", "shopping", "tools", "other")
CHANNEL_ALIAS_MAP = {
    "ent": "ent",
    "edu": "edu",
    "news": "news",
    "soc": "soc",
    "shopping": "shopping",
    "tools": "tools",
    "other": "other",
    "entertainment": "ent",
    "learning": "edu",
    "social": "soc",
    "娱乐": "ent",
    "学习": "edu",
    "新闻": "news",
    "社交": "soc",
    "购物": "shopping",
    "工具": "tools",
}


def _canonical_channel(raw: Any) -> str:
    if raw is None:
        return "other"
    cleaned = str(raw).strip().lower()
    return CHANNEL_ALIAS_MAP.get(cleaned, "other")


def upsert_page_visit(
    conn: Any,
    *,
    item_id: int,
    visited_at: int,
    active_dwell_ms: int = 0,
    max_scroll_pct: Optional[int] = None,
    source: str = "plugin",
    now_ms: int,
) -> None:
    if isinstance(active_dwell_ms, bool):
        raise TypeError("active_dwell_ms must not be a bool")
    if isinstance(max_scroll_pct, bool):
        raise TypeError("max_scroll_pct must not be a bool")
    dwell = max(0, min(86_400_000, int(active_dwell_ms)))
    scroll = None if max_scroll_pct is None else max(0, min(100, int(max_scroll_pct)))
    src = source if source in {"plugin", "import"} else "plugin"
    conn.execute(
        """
        INSERT INTO page_visits (
            item_id, visited_at, active_dwell_ms, max_scroll_pct, source, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_id, visited_at) DO UPDATE SET
            active_dwell_ms = MAX(page_visits.active_dwell_ms, excluded.active_dwell_ms),
            max_scroll_pct = CASE
                WHEN page_visits.max_scroll_pct IS NULL THEN excluded.max_scroll_pct
                WHEN excluded.max_scroll_pct IS NULL THEN page_visits.max_scroll_pct
                ELSE MAX(page_visits.max_scroll_pct, excluded.max_scroll_pct)
            END
        """,
        (item_id, int(visited_at), dwell, scroll, src, int(now_ms)),
    )


def record_visit_by_url(
    conn: Any,
    event: VisitTelemetryRequest,
    *,
    now_ms: int,
) -> VisitTelemetryAck:
    stored_url = sanitize_ingest_url(str(event.url))
    url_hash = sha256_hex(normalize_url(stored_url))
    row = conn.execute(
        "SELECT id FROM items WHERE url_hash = ? LIMIT 1",
        (url_hash,),
    ).fetchone()
    if row is None:
        return VisitTelemetryAck(recorded=0, matched=False)
    upsert_page_visit(
        conn,
        item_id=int(row["id"]),
        visited_at=event.visited_at,
        active_dwell_ms=event.active_dwell_ms,
        max_scroll_pct=event.max_scroll_pct,
        source="plugin",
        now_ms=now_ms,
    )
    return VisitTelemetryAck(recorded=1, matched=True)


def enrich_items_with_attention(
    conn: Any,
    item_ids: Iterable[int],
) -> Dict[int, Dict[str, Any]]:
    ids = sorted({int(i) for i in item_ids if int(i) > 0})
    if not ids:
        return {}
    result: Dict[int, Dict[str, Any]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT
                item_id,
                COUNT(*) AS visit_count,
                COALESCE(SUM(active_dwell_ms), 0) AS total_dwell_ms,
                MAX(max_scroll_pct) AS max_scroll_pct,
                MAX(visited_at) AS last_visited_at
            FROM page_visits
            WHERE item_id IN ({placeholders})
            GROUP BY item_id
            """,
            tuple(chunk),
        ).fetchall()
        for row in rows:
            result[int(row["item_id"])] = {
                "visit_count": int(row["visit_count"]),
                "total_dwell_ms": int(row["total_dwell_ms"]),
                "max_scroll_pct": int(row["max_scroll_pct"]) if row["max_scroll_pct"] is not None else None,
                "last_visited_at": int(row["last_visited_at"]) if row["last_visited_at"] is not None else None,
            }
    return result


def build_attention_summary(
    conn: Any,
    *,
    from_ts: int,
    to_ts: int,
    days: int,
    tz_offset_minutes: Optional[int] = 0,
    top_limit: int = 5,
) -> Dict[str, Any]:
    """Push window aggregations into SQLite C-engine GROUP BY & index-only LAG scan."""
    if tz_offset_minutes is None:
        resolved_tz_offset = 0
    else:
        if isinstance(tz_offset_minutes, bool) or not isinstance(tz_offset_minutes, int):
            raise ValueError("tz_offset_minutes must be an integer between -840 and 840")
        if not (-840 <= tz_offset_minutes <= 840):
            raise ValueError("tz_offset_minutes must be between -840 and 840")
        resolved_tz_offset = tz_offset_minutes
    channel_dwell_ms = {k: 0 for k in CHANNEL_CANONICAL_KEYS}
    channel_visits = {k: 0 for k in CHANNEL_CANONICAL_KEYS}

    ch_rows = conn.execute(
        """
        SELECT
            i.channel AS raw_channel,
            COUNT(*) AS visits,
            COALESCE(SUM(v.active_dwell_ms), 0) AS dwell_ms,
            COALESCE(SUM(CASE WHEN v.active_dwell_ms > 0 THEN 1 ELSE 0 END), 0) AS measured_visits,
            COALESCE(SUM(CASE WHEN v.active_dwell_ms >= ? THEN 1 ELSE 0 END), 0) AS deep_visits,
            COALESCE(SUM(CASE WHEN v.active_dwell_ms > 0 AND v.active_dwell_ms < ? THEN 1 ELSE 0 END), 0) AS skim_visits
        FROM page_visits AS v
        INNER JOIN items AS i ON i.id = v.item_id
        WHERE v.visited_at >= ? AND v.visited_at <= ?
        GROUP BY i.channel
        """,
        (DEEP_READ_THRESHOLD_MS, SKIM_VISIT_THRESHOLD_MS, from_ts, to_ts),
    ).fetchall()

    total_visits = 0
    total_dwell_ms = 0
    measured_visits = 0
    deep_visits = 0
    skim_visits = 0
    for r in ch_rows:
        ch = _canonical_channel(r["raw_channel"])
        visits = int(r["visits"])
        dwell = int(r["dwell_ms"])
        channel_visits[ch] += visits
        channel_dwell_ms[ch] += dwell
        total_visits += visits
        total_dwell_ms += dwell
        measured_visits += int(r["measured_visits"])
        deep_visits += int(r["deep_visits"])
        skim_visits += int(r["skim_visits"])

    if total_visits == 0:
        return {
            "window": {
                "from_ts": from_ts,
                "to_ts": to_ts,
                "days": days,
                "date_timezone": format_timezone_label(resolved_tz_offset),
            },
            "totals": {
                "unique_pages": 0,
                "total_visits": 0,
                "revisit_pages": 0,
                "total_dwell_ms": 0,
                "measured_visits": 0,
                "avg_dwell_ms": None,
                "deep_visits": 0,
                "skim_visits": 0,
                "deep_visit_ratio": None,
                "rapid_switch_pairs": 0,
                "rapid_switch_ratio": None,
            },
            "channel_dwell_ms": channel_dwell_ms,
            "channel_visits": channel_visits,
            "hourly_visits": {},
            "top_pages": [],
        }

    # Pure covering-index scan on idx_page_visits_visited_at (FK ON DELETE CASCADE keeps item_id valid)
    offset_ms = resolved_tz_offset * 60_000
    hour_rows = conn.execute(
        """
        SELECT
            CAST(((((visited_at + ?) % 86400000) + 86400000) % 86400000) / 3600000 AS INTEGER) AS hr,
            COUNT(*) AS cnt
        FROM page_visits
        WHERE visited_at >= ? AND visited_at <= ?
        GROUP BY hr
        """,
        (offset_ms, from_ts, to_ts),
    ).fetchall()
    hourly_visits = {str(int(r["hr"])): int(r["cnt"]) for r in hour_rows}

    # Covering-index scan on idx_page_visits_item_id / idx_page_visits_visited_at without items join
    page_counts = conn.execute(
        """
        SELECT
            COUNT(*) AS unique_pages,
            COALESCE(SUM(CASE WHEN visit_count >= 2 THEN 1 ELSE 0 END), 0) AS revisit_pages
        FROM (
            SELECT item_id, COUNT(*) AS visit_count
            FROM page_visits
            WHERE visited_at >= ? AND visited_at <= ?
            GROUP BY item_id
        )
        """,
        (from_ts, to_ts),
    ).fetchone()
    unique_pages = int(page_counts["unique_pages"] or 0)
    revisit_pages = int(page_counts["revisit_pages"] or 0)

    # Measured plugin transitions only; exclude unmeasured import rows and self-revisits from both numerator and denominator.
    switch_stats = conn.execute(
        """
        SELECT
            COUNT(*) AS eligible_visits,
            COALESCE(SUM(
                CASE
                    WHEN prev_item_id IS NOT NULL AND item_id != prev_item_id
                    THEN 1
                    ELSE 0
                END
            ), 0) AS cross_item_transitions,
            COALESCE(SUM(
                CASE
                    WHEN prev_item_id IS NOT NULL
                        AND item_id != prev_item_id
                        AND (visited_at - prev_visited_at) >= 0
                        AND (visited_at - prev_visited_at) < ?
                    THEN 1
                    ELSE 0
                END
            ), 0) AS rapid_pairs
        FROM (
            SELECT
                v.item_id AS item_id,
                v.visited_at AS visited_at,
                LAG(v.item_id) OVER (ORDER BY v.visited_at ASC, v.id ASC) AS prev_item_id,
                LAG(v.visited_at) OVER (ORDER BY v.visited_at ASC, v.id ASC) AS prev_visited_at
            FROM page_visits AS v
            WHERE v.visited_at >= ? AND v.visited_at <= ?
                AND v.source = 'plugin'
                AND v.active_dwell_ms > 0
        )
        """,
        (RAPID_SWITCH_GAP_MS, from_ts, to_ts),
    ).fetchone()
    eligible_switch_visits = int(switch_stats["eligible_visits"] or 0)
    cross_item_transitions = int(switch_stats["cross_item_transitions"] or 0)
    rapid_switch_pairs = int(switch_stats["rapid_pairs"] or 0)

    # Top K pages joined with items metadata
    top_rows = conn.execute(
        """
        SELECT
            i.id,
            i.title,
            i.url,
            i.channel,
            agg.visit_count,
            agg.total_dwell_ms,
            agg.max_scroll_pct,
            agg.last_visited_at
        FROM (
            SELECT
                v.item_id,
                COUNT(*) AS visit_count,
                COALESCE(SUM(v.active_dwell_ms), 0) AS total_dwell_ms,
                MAX(v.max_scroll_pct) AS max_scroll_pct,
                MAX(v.visited_at) AS last_visited_at
            FROM page_visits AS v
            WHERE v.visited_at >= ? AND v.visited_at <= ?
            GROUP BY v.item_id
        ) AS agg
        INNER JOIN items AS i ON i.id = agg.item_id
        ORDER BY agg.total_dwell_ms DESC, agg.visit_count DESC, i.id DESC
        LIMIT ?
        """,
        (from_ts, to_ts, max(1, int(top_limit))),
    ).fetchall()

    top_pages: List[Dict[str, Any]] = [
        {
            "id": int(r["id"]),
            "title": r["title"],
            "url": r["url"],
            "channel": _canonical_channel(r["channel"]),
            "visit_count": int(r["visit_count"]),
            "total_dwell_ms": int(r["total_dwell_ms"]),
            "max_scroll_pct": int(r["max_scroll_pct"]) if r["max_scroll_pct"] is not None else None,
            "last_visited_at": int(r["last_visited_at"]),
        }
        for r in top_rows
    ]

    avg_dwell_ms = round(total_dwell_ms / measured_visits) if measured_visits > 0 else None
    deep_visit_ratio = round(deep_visits / measured_visits, 6) if measured_visits > 0 else None
    if cross_item_transitions > 0:
        rapid_switch_ratio: Optional[float] = round(rapid_switch_pairs / cross_item_transitions, 6)
    elif eligible_switch_visits >= 2:
        rapid_switch_ratio = 0.0
    else:
        rapid_switch_ratio = None

    return {
        "window": {
            "from_ts": from_ts,
            "to_ts": to_ts,
            "days": days,
            "date_timezone": format_timezone_label(resolved_tz_offset),
        },
        "totals": {
            "unique_pages": unique_pages,
            "total_visits": total_visits,
            "revisit_pages": revisit_pages,
            "total_dwell_ms": total_dwell_ms,
            "measured_visits": measured_visits,
            "avg_dwell_ms": avg_dwell_ms,
            "deep_visits": deep_visits,
            "skim_visits": skim_visits,
            "deep_visit_ratio": deep_visit_ratio,
            "rapid_switch_pairs": rapid_switch_pairs,
            "rapid_switch_ratio": rapid_switch_ratio,
        },
        "channel_dwell_ms": channel_dwell_ms,
        "channel_visits": channel_visits,
        "hourly_visits": hourly_visits,
        "top_pages": top_pages,
    }
