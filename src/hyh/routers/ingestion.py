"""Ingestion & import routes (/collect, /collect/batch, /collect/visit, /collect/feed, /import)."""
from __future__ import annotations

import csv
from typing import Any, Dict, List

from fastapi import APIRouter, File, HTTPException, UploadFile

from ..ingestion_parsers import ImportLimitError, MAX_IMPORT_ITEMS
from ..models import (
    FeedTelemetryAck,
    FeedTelemetryRequest,
    IngestAck,
    IngestItem,
    IngestRequest,
    VisitTelemetryAck,
    VisitTelemetryRequest,
)
from ..owned_work import run_owned_sync
from ..taste_curation import CurationValidationError

router = APIRouter(tags=["ingestion"])


def _app():
    from .. import app as app_module

    return app_module


def _collect_sync(item: IngestItem) -> IngestAck:
    api = _app()
    inserted, duplicates = api.insert_items([item])
    return IngestAck(inserted=inserted, duplicates=duplicates, failed=0)


def _collect_batch_sync(payload: IngestRequest) -> IngestAck:
    api = _app()
    inserted, duplicates = api.insert_items(payload.items)
    return IngestAck(inserted=inserted, duplicates=duplicates, failed=0)


@router.post("/collect", response_model=IngestAck)
async def collect(item: IngestItem) -> IngestAck:
    api = _app()
    return await run_owned_sync(api._collect_sync, item=item)


@router.post("/collect/batch", response_model=IngestAck)
async def collect_batch(payload: IngestRequest) -> IngestAck:
    api = _app()
    return await run_owned_sync(api._collect_batch_sync, payload=payload)


def _collect_visit_sync(payload: VisitTelemetryRequest) -> VisitTelemetryAck:
    api = _app()
    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return api.record_visit_by_url(conn, payload, now_ms=api._now_ms())


@router.post("/collect/visit", response_model=VisitTelemetryAck)
async def collect_visit(payload: VisitTelemetryRequest) -> VisitTelemetryAck:
    api = _app()
    return await run_owned_sync(api._collect_visit_sync, payload=payload)


def _collect_feed_sync(payload: FeedTelemetryRequest) -> FeedTelemetryAck:
    api = _app()
    try:
        res = api.record_feed_session(
            api.db.DB_PATH,
            url_or_host=str(payload.url),
            channel=payload.channel,
            started_at=payload.started_at,
            active_dwell_ms=payload.active_dwell_ms,
            scroll_bursts=payload.scroll_bursts,
            now_ms=api._now_ms(),
        )
    except CurationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return FeedTelemetryAck(recorded=int(res["recorded"]), host=str(res["host"]))


@router.post("/collect/feed", response_model=FeedTelemetryAck)
async def collect_feed(payload: FeedTelemetryRequest) -> FeedTelemetryAck:
    api = _app()
    return await run_owned_sync(api._collect_feed_sync, payload=payload)


@router.post("/import", response_model=IngestAck)
async def import_items(file: UploadFile = File(...)) -> IngestAck:
    # Keep FastAPI's request-owned upload open until its worker stops reading.
    api = _app()
    return await run_owned_sync(api._import_items_sync, file=file)


def _import_items_sync(file: UploadFile) -> IngestAck:
    api = _app()
    filename = (file.filename or "").lower()
    text = api._read_upload(file)
    failed = 0
    raw_items: List[Dict[str, Any]] = []
    try:
        if filename.endswith(".csv"):
            raw_items = api._load_items_from_csv(text)
        elif filename.endswith(".jsonl"):
            raw_items = api._load_items_from_jsonl(text)
        elif filename.endswith(".json"):
            raw_items = api._load_items_from_json(text)
        else:
            raise HTTPException(status_code=400, detail="Unsupported file type.")
    except ImportLimitError:
        raise HTTPException(
            status_code=413,
            detail=f"Import exceeds maximum allowed record count ({MAX_IMPORT_ITEMS}).",
        ) from None
    except (ValueError, csv.Error, RecursionError):
        raise HTTPException(
            status_code=400, detail="Invalid file contents."
        ) from None
    items: List[IngestItem] = []
    for raw in raw_items:
        try:
            items.append(api._prepare_item(raw))
        except Exception:
            failed += 1
    inserted, duplicates = api.insert_items(items)
    return IngestAck(inserted=inserted, duplicates=duplicates, failed=failed)
