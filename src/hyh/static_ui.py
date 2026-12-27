"""Single-process static frontend hosting for packaged/desktop local deployment.

Active ONLY when ``IDM_SERVE_FRONTEND=1`` so pure API tests and Vite dev servers
retain strict API-only behavior. Never serves files outside ``frontend/dist``.
"""
from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
import re
from typing import Optional

from fastapi.responses import JSONResponse, Response

_ASSET_PATH_RE = re.compile(r"^/assets/[A-Za-z0-9_.-]{1,128}\Z")
_BLOCKED_ASSET_SUFFIXES = frozenset({".html", ".htm", ".xml", ".xhtml"})
_SAME_ORIGIN_META_RE = re.compile(
    r"""<meta\b[^>]*\bname\s*=\s*["']?idm-same-origin-api["']?(?=[\s/>])""",
    re.IGNORECASE,
)
_DEMO_SANDBOX_META_RE = re.compile(
    r"""<meta\b[^>]*\bname\s*=\s*["']?idm-demo-sandbox["']?(?=[\s/>])""",
    re.IGNORECASE,
)
_HEAD_OPEN_RE = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_ROOT_FILES = frozenset({"/", "/index.html", "/vite.svg", "/favicon.svg", "/favicon.ico"})
_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_INDEX_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "connect-src 'self' http://127.0.0.1:* http://localhost:* http://[::1]:* https://127.0.0.1:* https://localhost:* https://[::1]:*; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def ui_serving_enabled() -> bool:
    return os.environ.get("IDM_SERVE_FRONTEND", "").strip().lower() in {"1", "true", "yes"}


def desktop_mode_enabled() -> bool:
    return os.environ.get("IDM_DESKTOP_MODE", "").strip().lower() in {"1", "true", "yes"}


def demo_mode_enabled() -> bool:
    return os.environ.get("IDM_DEMO_MODE", "").strip().lower() in {"1", "true", "yes"}


def frontend_dist_dir() -> Path:
    configured = (os.environ.get("IDM_FRONTEND_DIST") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path(__file__).resolve().parents[2] / "frontend" / "dist").resolve()


def is_public_ui_asset_request(path: str, method: str) -> bool:
    if method not in {"GET", "HEAD"} or not ui_serving_enabled():
        return False
    return path in _ROOT_FILES or bool(_ASSET_PATH_RE.fullmatch(path))


def serve_ui_asset(path: str) -> Optional[Response]:
    if not ui_serving_enabled():
        return None
    try:
        dist = frontend_dist_dir()
        if not dist.is_dir():
            return None
        rel = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (dist / rel).resolve()
        if not target.is_relative_to(dist) or not target.is_file():
            return None

        suffix = target.suffix.lower()
        if rel.startswith("assets/") and suffix in _BLOCKED_ASSET_SUFFIXES:
            return None
        media_type = _CONTENT_TYPES.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        raw = target.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        logging.getLogger("uvicorn.error").warning(
            "Failed to read static UI asset (%s)",
            type(exc).__name__,
        )
        return JSONResponse(
            {"detail": "Static asset unavailable"},
            status_code=500,
            headers={**_SECURITY_HEADERS, "Cache-Control": "no-store"},
        )
    if rel == "index.html":
        html = raw.decode("utf-8", errors="replace")
        meta_tags = []
        if not _SAME_ORIGIN_META_RE.search(html):
            meta_tags.append('<meta name="idm-same-origin-api" content="1">')
        if demo_mode_enabled() and not _DEMO_SANDBOX_META_RE.search(html):
            meta_tags.append('<meta name="idm-demo-sandbox" content="1">')
        if meta_tags:
            head_match = _HEAD_OPEN_RE.search(html)
            if head_match is not None:
                pos = head_match.end()
                html = html[:pos] + "".join(meta_tags) + html[pos:]
        return Response(
            content=html.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                **_SECURITY_HEADERS,
                "Cache-Control": "no-store",
                "Content-Security-Policy": _INDEX_CSP,
            },
        )
    headers = dict(_SECURITY_HEADERS)
    if suffix == ".svg":
        headers["Content-Security-Policy"] = "sandbox"
    return Response(content=raw, media_type=media_type, headers=headers)
