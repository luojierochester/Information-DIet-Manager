"""Enterprise FastAPI router package for Information Diet Manager."""
from __future__ import annotations

from fastapi import FastAPI

from . import analysis, enterprise, exports, ingestion, items, nutrition, pairing

__all__ = [
    "analysis",
    "enterprise",
    "exports",
    "include_all_routers",
    "ingestion",
    "items",
    "nutrition",
    "pairing",
]


def include_all_routers(app: FastAPI) -> None:
    """Mount all domain routers onto the FastAPI application."""
    app.include_router(ingestion.router)
    app.include_router(items.router)
    app.include_router(analysis.router)
    app.include_router(pairing.router)
    app.include_router(nutrition.router)
    app.include_router(exports.router)
    app.include_router(enterprise.router)
