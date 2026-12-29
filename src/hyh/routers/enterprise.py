"""Enterprise routes: Local Model Hub readiness and sanitized diagnostics bundle.

Both endpoints are strictly admin-only (enforced by LocalAccessMiddleware;
unauthenticated requests receive 401 and collector tokens receive 403).
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Request

from ..owned_work import run_owned_sync

router = APIRouter(tags=["enterprise"])


def _app():
    from .. import app as app_module

    return app_module


def _models_status_sync() -> Dict[str, Any]:
    api = _app()
    return api.get_model_hub_status(api.db.DB_PATH)


def _diagnostics_bundle_sync(*, app_version: str) -> Dict[str, Any]:
    api = _app()
    model_status = api.get_model_hub_status(api.db.DB_PATH)
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        try:
            return api.build_diagnostics_bundle(
                conn,
                api.db.DB_PATH,
                app_version=app_version,
                model_status=model_status,
            )
        finally:
            if conn.in_transaction:
                conn.rollback()


@router.get("/models/status")
async def models_status() -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._models_status_sync)


@router.get("/diagnostics/bundle")
async def diagnostics_bundle(request: Request) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._diagnostics_bundle_sync,
        app_version=request.app.version,
    )
