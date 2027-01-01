"""Attention dashboard, cognitive metabolism, diet modes, and AI Nutritionist routes."""
from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..llm_nutrition import (
    NutritionConfigError,
    NutritionConflictError,
    NutritionInferenceError,
    test_local_ollama_connection,
)
from ..models import (
    DietModePayload,
    MAX_INGEST_TS,
    NutritionBatchPayload,
    NutritionConfigPayload,
    _reject_optional_bad_chars,
)
from ..owned_work import run_owned_sync

router = APIRouter(tags=["nutrition"])

DEFAULT_VIS_DAYS = 7


class OllamaTestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: Optional[str] = Field(default=None, max_length=512)
    model: Optional[str] = Field(default=None, max_length=120)

    @field_validator("base_url", "model")
    @classmethod
    def validate_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _reject_optional_bad_chars(value)


def _app():
    from .. import app as app_module

    return app_module


def _dashboard_attention_sync(
    *,
    days: int,
    from_ts: Optional[int],
    to_ts: Optional[int],
    tz_offset_minutes: Optional[int],
) -> Dict[str, Any]:
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(400, detail="from_ts cannot be greater than to_ts")
    now_ms = api._now_ms()
    resolved_to = to_ts if to_ts is not None else now_ms
    resolved_from = from_ts if from_ts is not None else max(0, resolved_to - days * 86_400_000)
    if resolved_from > resolved_to:
        raise HTTPException(400, detail="from_ts cannot be greater than the resolved to_ts")
    resolved_tz = 0 if tz_offset_minutes is None else int(tz_offset_minutes)
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        return api.build_attention_summary(
            conn,
            from_ts=resolved_from,
            to_ts=resolved_to,
            days=days,
            tz_offset_minutes=resolved_tz,
        )


@router.get("/dashboard/attention")
async def dashboard_attention(
    days: int = Query(DEFAULT_VIS_DAYS, ge=1, le=365),
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    tz_offset_minutes: Optional[int] = Query(None, ge=-840, le=840),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._dashboard_attention_sync,
        days=days,
        from_ts=from_ts,
        to_ts=to_ts,
        tz_offset_minutes=tz_offset_minutes,
    )


def _dashboard_cognitive_metabolism_sync(
    *,
    days: int,
    tz_offset_minutes: int,
    diet_mode: Optional[str],
) -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        try:
            return api.compute_cognitive_metabolism(
                conn,
                api.db.DB_PATH,
                days=days,
                tz_offset_minutes=tz_offset_minutes,
                diet_mode=diet_mode,
            )
        finally:
            if conn.in_transaction:
                conn.rollback()


@router.get("/dashboard/metabolism")
async def dashboard_cognitive_metabolism(
    days: int = Query(7, ge=1, le=365),
    tz_offset_minutes: int = Query(0, ge=-840, le=840),
    diet_mode: Optional[str] = Query(None, pattern=r"^(balanced|deep_work|exploration|detox)$"),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._dashboard_cognitive_metabolism_sync,
        days=days,
        tz_offset_minutes=tz_offset_minutes,
        diet_mode=diet_mode,
    )


@router.post("/diet/mode")
async def update_diet_mode(payload: DietModePayload) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api.set_active_diet_mode, db_path=api.db.DB_PATH, mode=payload.mode)


@router.get("/diet/pulse")
async def read_diet_pulse() -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api.get_active_diet_mode, db_path=api.db.DB_PATH)


@router.get("/nutrition/config")
async def read_nutrition_config(
    probe_ollama: bool = Query(False),
    ollama_endpoint: Optional[str] = Query(None, max_length=512),
) -> Dict[str, Any]:
    api = _app()
    try:
        return await run_owned_sync(
            api.get_public_llm_config,
            db_path=api.db.DB_PATH,
            probe_ollama=probe_ollama,
            ollama_endpoint=ollama_endpoint,
        )
    except NutritionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/nutrition/ollama/test")
async def test_ollama_connection(payload: OllamaTestPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    nutrition_lock = request.app.state.nutrition_lock
    try:
        await asyncio.wait_for(nutrition_lock.acquire(), timeout=2)
    except TimeoutError:
        raise HTTPException(
            status_code=503,
            detail="AI Nutritionist is busy; retry later",
            headers={"Retry-After": "5"},
        ) from None
    try:
        return await run_owned_sync(
            test_local_ollama_connection,
            db_path=api.db.DB_PATH,
            base_url=payload.base_url,
            model=payload.model,
        )
    except NutritionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    finally:
        nutrition_lock.release()


@router.post("/nutrition/config")
async def update_nutrition_config(payload: NutritionConfigPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    if request.headers.get("X-IDM-Confirm") != "update-llm-config":
        raise HTTPException(status_code=400, detail="Explicit operation confirmation required")
    try:
        return await run_owned_sync(
            api.save_llm_config,
            db_path=api.db.DB_PATH,
            provider=payload.provider,
            base_url=payload.base_url,
            model=payload.model,
            allow_remote_api=payload.allow_remote_api,
            api_key=payload.api_key,
            clear_api_key=payload.clear_api_key,
        )
    except NutritionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/nutrition/analyze/{item_id}")
async def run_item_nutrition(item_id: int, request: Request, force: bool = Query(False)) -> Dict[str, Any]:
    api = _app()
    if not 1 <= item_id <= 2**63 - 1:
        raise HTTPException(status_code=404, detail="Record not found")
    nutrition_lock = request.app.state.nutrition_lock
    try:
        await asyncio.wait_for(nutrition_lock.acquire(), timeout=2)
    except TimeoutError:
        raise HTTPException(status_code=503, detail="AI Nutritionist is busy; retry later",
                            headers={"Retry-After": "5"}) from None
    try:
        card, from_cache = await run_owned_sync(
            api.analyze_single_item_nutrition_two_phase,
            db_path=api.db.DB_PATH,
            item_id=item_id,
            conn_factory=api.get_conn,
            force=force,
        )
        return {"nutrition": card, "cached": from_cache, "experimental": True}
    except KeyError:
        raise HTTPException(status_code=404, detail="Record not found") from None
    except NutritionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except NutritionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except NutritionInferenceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    finally:
        nutrition_lock.release()


@router.post("/nutrition/analyze_batch")
async def run_batch_nutrition(payload: NutritionBatchPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    nutrition_lock = request.app.state.nutrition_lock
    try:
        await asyncio.wait_for(nutrition_lock.acquire(), timeout=2)
    except TimeoutError:
        raise HTTPException(status_code=503, detail="AI Nutritionist is busy; retry later",
                            headers={"Retry-After": "5"}) from None
    try:
        return await run_owned_sync(
            api.analyze_batch_nutrition_two_phase,
            db_path=api.db.DB_PATH,
            conn_factory=api.get_conn,
            limit=payload.limit,
            scope=payload.scope,
            force=payload.force,
        )
    except NutritionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except NutritionConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except NutritionInferenceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    finally:
        nutrition_lock.release()
