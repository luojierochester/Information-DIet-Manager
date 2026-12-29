"""Saved item browsing, hybrid search, similarity, and taste curation routes."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request

from ..analysis_json import InvalidStoredAnalysis, load_analysis_json
from ..models import ItemCurationPayload, MAX_INGEST_TS
from ..owned_work import run_owned_sync
from ..taste_curation import CurationValidationError

router = APIRouter(tags=["items"])


def _app():
    from .. import app as app_module

    return app_module


def _read_stored_item_json(value: Any) -> Any:
    """Apply shared JSON safety checks without imposing ingest-field shapes."""
    try:
        return load_analysis_json(value)
    except InvalidStoredAnalysis:
        raise HTTPException(409, detail={
            "code": "stored_item_invalid", "message": "Stored item JSON is invalid.",
        }) from None


def _validate_filter_text(value: Optional[str], label: str) -> Optional[str]:
    if value is None:
        return None
    if any(0xD800 <= ord(ch) <= 0xDFFF or ch == "\x00" for ch in value):
        raise HTTPException(400, detail=f"Invalid {label} parameter.")
    cleaned = value.strip()
    if not cleaned:
        raise HTTPException(400, detail=f"{label} cannot be blank.")
    return cleaned


def _build_items_filter(
    *,
    conn: Optional[Any] = None,
    q: Optional[str],
    source: Optional[str],
    channel: Optional[str],
    from_ts: Optional[int],
    to_ts: Optional[int],
) -> Tuple[str, Tuple[Any, ...], Optional[str]]:
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(400, detail="from_ts cannot be greater than to_ts")
    q_clean = _validate_filter_text(q, "q")
    channel_clean = _validate_filter_text(channel, "channel")
    if channel_clean is not None:
        channel_clean = channel_clean.lower()

    clauses: List[str] = ["1=1"]
    params: List[Any] = []
    active: Dict[str, Any] = {}

    if q_clean is not None:
        if conn is not None:
            candidate_ids = api.fts_prefilter_ids(conn, api.db.DB_PATH, q_clean)
            if candidate_ids is not None:
                if not candidate_ids:
                    clauses.append("1=0")
                elif len(candidate_ids) <= 2000:
                    sorted_ids = sorted(candidate_ids)
                    clauses.append(f"id IN ({','.join('?' for _ in sorted_ids)})")
                    params.extend(sorted_ids)
        escaped = q_clean.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like_pattern = f"%{escaped}%"
        clauses.append("(title LIKE ? ESCAPE '\\' OR url LIKE ? ESCAPE '\\' OR COALESCE(text, '') LIKE ? ESCAPE '\\')")
        params.extend((like_pattern, like_pattern, like_pattern))
        active["q"] = q_clean
    if source is not None:
        clauses.append("source = ?")
        params.append(source)
        active["source"] = source
    if channel_clean is not None:
        clauses.append("LOWER(TRIM(COALESCE(channel, ''))) = ?")
        params.append(channel_clean)
        active["channel"] = channel_clean
    if from_ts is not None:
        clauses.append("ts >= ?")
        params.append(from_ts)
        active["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("ts <= ?")
        params.append(to_ts)
        active["to_ts"] = to_ts

    filter_hash = api._stable_hash_payload(active) if active else None
    return " AND ".join(clauses), tuple(params), filter_hash


def _list_items_sync(
    *,
    page: int,
    page_size: int,
    limit: Optional[int],
    pagination: str,
    cursor: Optional[str],
    q: Optional[str],
    source: Optional[str],
    channel: Optional[str],
    from_ts: Optional[int],
    to_ts: Optional[int],
    include_attention: bool,
    include_nutrition: bool,
    include_curation: bool,
) -> Dict[str, Any]:
    api = _app()
    if cursor is not None and pagination != "cursor":
        raise HTTPException(400, detail="A cursor requires pagination=cursor.")
    if pagination == "cursor" and (page != 1 or limit is not None):
        raise HTTPException(400, detail="Cursor pagination uses page_size and cursor only.")
    # Validate filter syntax before entering SQLite.
    api._build_items_filter(q=q, source=source, channel=channel, from_ts=from_ts, to_ts=to_ts)
    if limit is not None:
        page_size = limit
    offset = (page - 1) * page_size
    attention_by_id: Dict[int, Dict[str, Any]] = {}
    nutrition_by_id: Dict[int, Dict[str, Any]] = {}
    curation_by_id: Dict[int, Dict[str, Any]] = {}
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        where_sql, where_params, filter_hash = api._build_items_filter(
            conn=conn, q=q, source=source, channel=channel, from_ts=from_ts, to_ts=to_ts,
        )
        if pagination == "cursor":
            rows, metadata = api.read_cursor_page(
                conn, page_size=page_size, cursor=cursor,
                where_sql=where_sql, where_params=where_params, filter_hash=filter_hash,
            )
        else:
            # Legacy page-number clients retain their contract, but each count
            # and page now share a SQLite snapshot within this request.
            total = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM items WHERE {where_sql}", where_params
            ).fetchone()["cnt"]
            rows = conn.execute(
                f"SELECT * FROM items WHERE {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*where_params, page_size, min(offset, 2**63 - 1)),
            ).fetchall()
            metadata = {"page": page, "page_size": page_size, "total": total}
        if include_attention and rows:
            attention_by_id = api.enrich_items_with_attention(conn, [int(r["id"]) for r in rows])
    if include_nutrition and rows:
        nutrition_by_id = api.enrich_items_with_nutrition(api.db.DB_PATH, [int(r["id"]) for r in rows])
    if include_curation and rows:
        curation_by_id = api.enrich_items_with_curation(api.db.DB_PATH, [int(r["id"]) for r in rows])
    items: List[Dict[str, Any]] = []
    for row in rows:
        item: Dict[str, Any] = dict(row)
        for field in ("tags", "meta"):
            item[field] = api._read_stored_item_json(item.get(field))
        if include_attention:
            item["attention"] = attention_by_id.get(
                int(item["id"]),
                {"visit_count": 0, "total_dwell_ms": 0, "max_scroll_pct": None, "last_visited_at": None},
            )
        if include_nutrition:
            item["nutrition"] = nutrition_by_id.get(int(item["id"]))
        if include_curation:
            item["curation"] = curation_by_id.get(int(item["id"]))
        items.append(item)
    return {**metadata, "items": items}


@router.get("/items")
async def list_items(
    page: int = Query(1, ge=1, le=100_000),
    page_size: int = Query(20, ge=1, le=200),
    limit: Optional[int] = Query(None, ge=1, le=200),
    pagination: str = Query("offset", pattern="^(offset|cursor)$"),
    cursor: Optional[str] = Query(None, min_length=1, max_length=2048),
    q: Optional[str] = Query(None, min_length=1, max_length=200),
    source: Optional[str] = Query(None, pattern="^(plugin|import)$"),
    channel: Optional[str] = Query(None, min_length=1, max_length=32),
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    include_attention: bool = Query(False),
    include_nutrition: bool = Query(False),
    include_curation: bool = Query(False),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._list_items_sync,
        page=page,
        page_size=page_size,
        limit=limit,
        pagination=pagination,
        cursor=cursor,
        q=q,
        source=source,
        channel=channel,
        from_ts=from_ts,
        to_ts=to_ts,
        include_attention=include_attention,
        include_nutrition=include_nutrition,
        include_curation=include_curation,
    )


def _ranked_search_items_sync(
    *,
    q: str,
    mode: str,
    limit: int,
    source: Optional[str],
    channel: Optional[str],
    from_ts: Optional[int],
    to_ts: Optional[int],
    include_attention: bool,
    include_curation: bool,
) -> Dict[str, Any]:
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(400, detail="from_ts cannot be greater than to_ts")
    q_clean = _validate_filter_text(q, "q")
    assert q_clean is not None
    channel_clean = _validate_filter_text(channel, "channel")
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        payload = api.search_items(
            conn,
            api.db.DB_PATH,
            query=q_clean,
            mode=mode,
            limit=limit,
            source=source,
            channel=channel_clean,
            from_ts=from_ts,
            to_ts=to_ts,
            decode_json_fn=api._read_stored_item_json,
        )
        if include_attention and payload["items"]:
            att_map = api.enrich_items_with_attention(conn, [int(r["id"]) for r in payload["items"]])
            for item in payload["items"]:
                item["attention"] = att_map.get(
                    int(item["id"]),
                    {"visit_count": 0, "total_dwell_ms": 0, "max_scroll_pct": None, "last_visited_at": None},
                )
    if include_curation and payload["items"]:
        curation_map = api.enrich_items_with_curation(api.db.DB_PATH, [int(r["id"]) for r in payload["items"]])
        for item in payload["items"]:
            item["curation"] = curation_map.get(int(item["id"]))
    return payload


@router.get("/items/search")
async def ranked_search_items(
    q: str = Query(..., min_length=1, max_length=200),
    mode: str = Query("hybrid", pattern="^(fts|semantic|hybrid)$"),
    limit: int = Query(20, ge=1, le=100),
    source: Optional[str] = Query(None, pattern="^(plugin|import)$"),
    channel: Optional[str] = Query(None, min_length=1, max_length=32),
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    include_attention: bool = Query(True),
    include_curation: bool = Query(False),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._ranked_search_items_sync,
        q=q,
        mode=mode,
        limit=limit,
        source=source,
        channel=channel,
        from_ts=from_ts,
        to_ts=to_ts,
        include_attention=include_attention,
        include_curation=include_curation,
    )


def _similar_items_sync(*, item_id: int, limit: int) -> Dict[str, Any]:
    api = _app()
    if not 1 <= item_id <= 2**63 - 1:
        raise HTTPException(404, detail="Record not found")
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        exists = conn.execute("SELECT 1 FROM items WHERE id = ? LIMIT 1", (item_id,)).fetchone()
        if exists is None:
            raise HTTPException(404, detail="Record not found")
        related = api.find_related_items(
            conn,
            api.db.DB_PATH,
            item_id=item_id,
            limit=limit,
            decode_json_fn=api._read_stored_item_json,
        )
    return {"item_id": item_id, "items": related}


@router.get("/items/{item_id}/similar")
async def similar_items(
    item_id: int,
    limit: int = Query(5, ge=1, le=20),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._similar_items_sync, item_id=item_id, limit=limit)


def _update_item_curation_sync(payload: ItemCurationPayload) -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        curation = api.upsert_item_curation(
            conn,
            api.db.DB_PATH,
            item_id=payload.item_id,
            starred=payload.starred,
            digestion_override=payload.digestion_override,
            clear_digestion_override=payload.clear_digestion_override,
            custom_category=payload.custom_category,
            clear_custom_category=payload.clear_custom_category,
            custom_tags=payload.custom_tags,
            clear_custom_tags=payload.clear_custom_tags,
            now_ms=api._now_ms(),
        )
    return {"curation": curation}


@router.post("/curation/item")
async def update_item_curation(payload: ItemCurationPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    if request.headers.get("X-IDM-Confirm") != "update-curation":
        raise HTTPException(status_code=400, detail="Explicit operation confirmation required")
    try:
        return await run_owned_sync(api._update_item_curation_sync, payload=payload)
    except KeyError:
        raise HTTPException(status_code=404, detail="Record not found") from None
    except CurationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
