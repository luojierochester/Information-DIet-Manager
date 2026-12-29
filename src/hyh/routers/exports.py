"""Programmatic LSJ and training dataset export routes."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from ..models import MAX_INGEST_TS
from ..training_export import (
    EXPORT_CSV_COLUMNS,
    TRAINING_CSV_COLUMNS,
    TRAINING_RESEARCH_CSV_COLUMNS,
)

router = APIRouter(tags=["exports"])


def _app():
    from .. import app as app_module

    return app_module


@router.get("/export/lsj")
async def export_lsj(
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    limit_rows: int = Query(5000, ge=1, le=200000),
    view: str = Query("analysis", pattern="^(analysis|raw)$"),
    fmt: str = Query("json", pattern="^(json|jsonl|csv)$"),
) -> Any:
    """
    导出给 lsj 使用：
    - view=analysis: 含 analysis_text/channel/ts（推荐给分析）
    - view=raw: 接近原始采集字段
    - fmt=json|jsonl|csv
    """
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(
            status_code=400, detail="from_ts cannot be greater than to_ts"
        )

    return await api.export_io.prepare_export_response(
        transform=lambda rows, budget: api._shape_export_rows(rows, view),
        from_ts=from_ts, to_ts=to_ts, limit_rows=limit_rows, fmt=fmt,
        columns=EXPORT_CSV_COLUMNS[view],
        metadata={"view": view, "from_ts": from_ts, "to_ts": to_ts},
        filename=f"lsj_export_{view}",
    )


@router.get("/export/lsj/training")
async def export_lsj_training(
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    limit_rows: int = Query(5000, ge=1, le=200000),
    label_field: str = Query("channel", pattern="^(channel|source|curated)$"),
    fmt: str = Query("json", pattern="^(json|jsonl|csv)$"),
    bare: bool = Query(True, description="json格式时仅返回数组，适配 data_cleaning.py"),
    exclude_internal: bool = Query(
        True, description="过滤本地域名与非公网、组播 IP 字面量；不解析 DNS"
    ),
    exclude_auth_pages: bool = Query(True, description="过滤登录/oauth/授权回调等页面"),
    exclude_search_pages: bool = Query(False, description="过滤搜索结果页"),
    dedup_by_input: bool = Query(True, description="按 input 去重"),
    max_input_len: int = Query(1000, ge=50, le=5000),
    include_research_meta: bool = Query(
        False, description="附加研究元数据列（domain_group、哈希、人工标注来源与阅读行为）"
    ),
) -> Any:
    """
    导出为 data_cleaning.py 友好结构:
    [{input, label, ts, url, title, source}]
    """
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(
            status_code=400, detail="from_ts cannot be greater than to_ts"
        )

    def _transform_training(
        rows: Iterable[Dict[str, Any]],
        budget: Any,
        meta_conn: Any,
    ) -> Iterable[Dict[str, Any]]:
        # Load curation inside the export preparation snapshot (under operation_lock) to avoid skew.
        curated_map = api.get_all_curated_categories(api.db.DB_PATH) if label_field == "curated" else None
        if not include_research_meta:
            yield from api._prepare_training_rows(
                rows,
                budget=budget,
                label_field=label_field,
                curated_labels=curated_map,
                exclude_internal=exclude_internal,
                exclude_auth_pages=exclude_auth_pages,
                exclude_search_pages=exclude_search_pages,
                dedup_by_input=dedup_by_input,
                max_input_len=max_input_len,
            )
            return

        chunk_size = 256
        chunk: List[Dict[str, Any]] = []

        def _flush(batch: List[Dict[str, Any]]) -> Iterable[Dict[str, Any]]:
            batch_ids = [int(r["id"]) for r in batch if r.get("id") is not None]
            curation_meta = api.enrich_items_with_curation(api.db.DB_PATH, batch_ids) if batch_ids else {}
            attention_meta: Dict[int, Dict[str, Any]] = {}
            hashes_by_id: Dict[int, Tuple[Any, Any]] = {}
            if batch_ids:
                att_raw = api.enrich_items_with_attention(meta_conn, batch_ids)
                for item_id, info in att_raw.items():
                    attention_meta[item_id] = {
                        "active_dwell_ms": info.get("total_dwell_ms"),
                        "max_scroll_pct": info.get("max_scroll_pct"),
                    }
                placeholders = ",".join("?" for _ in batch_ids)
                for hr in meta_conn.execute(
                    f"SELECT id, url_hash, content_hash FROM items WHERE id IN ({placeholders})",
                    tuple(batch_ids),
                ).fetchall():
                    hashes_by_id[int(hr["id"])] = (hr["url_hash"], hr["content_hash"])
            enriched_batch: List[Dict[str, Any]] = []
            for r in batch:
                item_id = r.get("id")
                if item_id is not None and int(item_id) in hashes_by_id:
                    url_hash, content_hash = hashes_by_id[int(item_id)]
                    enriched_batch.append({**r, "url_hash": url_hash, "content_hash": content_hash})
                else:
                    enriched_batch.append(r)
            yield from api._prepare_training_rows(
                enriched_batch,
                budget=budget,
                label_field=label_field,
                curated_labels=curated_map,
                exclude_internal=exclude_internal,
                exclude_auth_pages=exclude_auth_pages,
                exclude_search_pages=exclude_search_pages,
                dedup_by_input=dedup_by_input,
                max_input_len=max_input_len,
                include_research_meta=True,
                curation_meta=curation_meta,
                attention_meta=attention_meta,
            )

        for r in rows:
            chunk.append(r)
            if len(chunk) >= chunk_size:
                yield from _flush(chunk)
                chunk = []
        if chunk:
            yield from _flush(chunk)

    return await api.export_io.prepare_export_response(
        transform=_transform_training,
        pass_conn=True,
        from_ts=from_ts, to_ts=to_ts, limit_rows=limit_rows, fmt=fmt,
        columns=TRAINING_RESEARCH_CSV_COLUMNS if include_research_meta else TRAINING_CSV_COLUMNS,
        metadata=None if bare else {"label_field": label_field, "from_ts": from_ts, "to_ts": to_ts},
        filename="lsj_training",
    )
