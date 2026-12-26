from __future__ import annotations

import hashlib
import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunparse, urlunsplit


_WS_RE = re.compile(r"\s+")
_PRIVATE_QUERY_PARAM_RE = re.compile(
    r"^(access_token|refresh_token|id_token|token|auth_token|code|auth|authorization|"
    r"password|passwd|api_key|apikey|key|session|sessionid|session_id|sid|"
    r"phpsessid|jsessionid|csrf_token|xsrf_token|csrf|xsrf|client_secret|secret|"
    r"secret_key|private_key|bearer|cookie|jwt|"
    r"sig|signature|x-amz-signature|x-amz-credential|x-amz-security-token|"
    r"x-goog-signature|state|nonce|reset_token|invite_token|magic_token|"
    r"verify_token|verification_token|session_token|samlrequest|samlresponse|"
    r"access_key|otp|email)$",
    re.IGNORECASE,
)


def sanitize_ingest_url(url: str) -> str:
    """Remove browser-only URL state and credential-bearing components.

    The extension applies the same policy before sending a page. Applying it
    at the service boundary also covers direct API imports and keeps stored
    records from retaining userinfo, fragments or common token parameters.
    """
    parsed = urlsplit(url)
    if "\\" in parsed.netloc:
        raise ValueError("Invalid URL netloc")
    hostname = parsed.hostname or ""
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    port = parsed.port
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Invalid URL port")
    netloc = hostname
    if port is not None:
        netloc += f":{port}"

    query = parsed.query
    pairs = parse_qsl(query, keep_blank_values=True)
    if any(_PRIVATE_QUERY_PARAM_RE.fullmatch(key) for key, _ in pairs):
        query = urlencode(
            [(key, value) for key, value in pairs
             if not _PRIVATE_QUERY_PARAM_RE.fullmatch(key)],
            doseq=True,
        )
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, ""))


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if "\\" in parsed.netloc:
        raise ValueError("Invalid URL netloc")
    # Normalize scheme/host, strip userinfo/default ports, drop fragment, keep query
    scheme = parsed.scheme.lower() if parsed.scheme else "http"
    hostname = (parsed.hostname or "").lower()
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    port = parsed.port
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Invalid URL port")
    if port is not None and ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        port = None
    netloc = f"{hostname}:{port}" if port is not None else hostname
    path = (parsed.path or "/").rstrip("/") or "/"
    normalized = urlunparse((scheme, netloc, path, parsed.params, parsed.query, ""))
    return normalized


def normalize_text(title: str, text: Optional[str]) -> str:
    parts = [title or "", text or ""]
    joined = " ".join(parts).strip().lower()
    return _WS_RE.sub(" ", joined)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
