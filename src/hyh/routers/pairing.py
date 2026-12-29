"""Browser extension PKCE pairing and single-process desktop bootstrap routes."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request

from ..models import DesktopExchangePayload, PairingClaimPayload, PairingRequestPayload

router = APIRouter(tags=["pairing"])


def _app():
    from .. import app as app_module

    return app_module


@router.post("/pair/request")
def request_extension_pairing(payload: PairingRequestPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        raise HTTPException(status_code=403, detail="Origin required for pairing")
    try:
        return api.GLOBAL_PAIRING.create_pairing_request(
            origin=origin,
            client_name=payload.client_name,
            code_challenge=payload.code_challenge,
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid pairing challenge")
    except OverflowError:
        raise HTTPException(status_code=429, detail="Too many pending pairing requests; approve or wait")


@router.post("/pair/claim")
def claim_extension_pairing(payload: PairingClaimPayload, request: Request) -> Dict[str, Any]:
    api = _app()
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        raise HTTPException(status_code=403, detail="Origin required for pairing")
    try:
        status_label, vcode = api.GLOBAL_PAIRING.claim(
            request_id=payload.request_id,
            code_verifier=payload.code_verifier,
            origin=origin,
        )
    except PermissionError:
        raise HTTPException(status_code=403, detail="Pairing verification failed")

    if status_label == "approved":
        security = request.app.state.security
        return {
            "status": "approved",
            "collector_token": security.collector_token,
        }
    return {
        "status": status_label,
        "verification_code": vcode,
    }


@router.get("/pair/pending")
def list_pending_pairings() -> Dict[str, Any]:
    api = _app()
    return {"pending": api.GLOBAL_PAIRING.list_pending()}


@router.post("/pair/approve/{request_id}")
def approve_extension_pairing(request_id: str, request: Request) -> Dict[str, Any]:
    api = _app()
    if request.headers.get("X-IDM-Confirm") != "approve-pairing":
        raise HTTPException(status_code=400, detail="Explicit operation confirmation required")
    if not api.GLOBAL_PAIRING.resolve(request_id, approve=True):
        raise HTTPException(status_code=404, detail="Pairing request not found or expired")
    return {"approved": True, "request_id": request_id}


@router.post("/pair/reject/{request_id}")
def reject_extension_pairing(request_id: str, request: Request) -> Dict[str, Any]:
    api = _app()
    if request.headers.get("X-IDM-Confirm") != "reject-pairing":
        raise HTTPException(status_code=400, detail="Explicit operation confirmation required")
    if not api.GLOBAL_PAIRING.resolve(request_id, approve=False):
        raise HTTPException(status_code=404, detail="Pairing request not found or expired")
    return {"rejected": True, "request_id": request_id}


@router.post("/desktop/exchange")
def exchange_desktop_bootstrap(payload: DesktopExchangePayload, request: Request) -> Dict[str, Any]:
    api = _app()
    if not api.desktop_mode_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    origin = (request.headers.get("origin") or "").strip()
    if not api.GLOBAL_PAIRING.consume_desktop_bootstrap(payload.bootstrap_code, origin=origin):
        raise HTTPException(status_code=403, detail="Bootstrap ticket invalid or expired")
    return {"admin_token": request.app.state.security.admin_token}
