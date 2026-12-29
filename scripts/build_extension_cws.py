"""Build a reproducible, allowlist-only Chrome Web Store (CWS) zip package.

Outputs:
  output/cws/information-diet-manager-<version>.zip
  output/cws/information-diet-manager-<version>.zip.sha256

Never writes inside ``chrome-extension/``. All pre-flight security, CSP, MV3,
version-parity, PNG, Readability provenance, license, secret, and remote-eval
gates must pass before an archive is written.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
from typing import Dict, List, Sequence
import zipfile
import zlib

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = PROJECT_ROOT / "chrome-extension"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "output" / "cws"

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FIXED_FILE_MODE = 0o100644

CWS_ALLOWLIST: tuple[str, ...] = tuple(sorted((
    "manifest.json",
    "_locales/en/messages.json",
    "_locales/zh_CN/messages.json",
    "background.js",
    "collector-core.js",
    "content.js",
    "popup.html",
    "popup.css",
    "popup.js",
    "readability.js",
    "readability.provenance.json",
    "NOTICE",
    "THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt",
    "PRIVACY.md",
    "privacy.html",
    "icons/icon-16.png",
    "icons/icon-32.png",
    "icons/icon-48.png",
    "icons/icon-128.png",
)))

REQUIRED_LOCALES: tuple[str, ...] = ("zh_CN", "en")
MAX_EXT_NAME_LENGTH = 75
MAX_EXT_DESCRIPTION_LENGTH = 132
MSG_PLACEHOLDER_PATTERN = re.compile(r"^__MSG_([A-Za-z0-9_@]+)__$")

ALLOWED_PERMISSIONS = frozenset({"storage", "alarms", "scripting", "activeTab"})
ALLOWED_LOOPBACK_HOST_PERMISSIONS = frozenset({
    "http://127.0.0.1/*",
    "http://localhost/*",
    "http://[::1]/*",
    "https://127.0.0.1/*",
    "https://localhost/*",
    "https://[::1]/*",
})
ALLOWED_OPTIONAL_HOST_PERMISSIONS = frozenset({
    "http://*/*",
    "https://*/*",
})
DANGEROUS_PERMISSIONS = frozenset({
    "bookmarks", "clipboardRead", "cookies", "debugger", "downloads",
    "history", "management", "nativeMessaging", "privacy", "proxy",
    "tabCapture", "topSites", "webRequest", "webRequestBlocking",
})
REQUIRED_LOOPBACK_EXCLUDES = frozenset({
    "http://localhost/*",
    "https://localhost/*",
    "http://*.localhost/*",
    "https://*.localhost/*",
    "http://127.0.0.1/*",
    "https://127.0.0.1/*",
    "http://[::1]/*",
    "https://[::1]/*",
    "http://0.0.0.0/*",
    "https://0.0.0.0/*",
})
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
LOOPBACK_CONNECT_TOKEN = re.compile(
    r"^https?://(?:127\.0\.0\.1|localhost|\[::1\]):(?:\*|\d{1,5})$"
)
VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+){1,3}$")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    (
        "hardcoded_collector_token",
        re.compile(r"""(?:apiToken|collector_token)\s*[:=]\s*['"][A-Za-z0-9_-]{43,128}['"]"""),
    ),
    (
        "env_token_assignment",
        re.compile(r"\bIDM_(?:ADMIN|COLLECTOR)_TOKEN\s*=\s*['\"]?[A-Za-z0-9_-]{16,}"),
    ),
)

FIRST_PARTY_CODE_FILES = (
    "background.js",
    "collector-core.js",
    "content.js",
    "popup.js",
    "popup.html",
    "popup.css",
    "privacy.html",
)
REMOTE_EVAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("eval_call", re.compile(r"\beval\s*\(")),
    ("new_function", re.compile(r"\bnew\s+Function\s*\(")),
    ("document_write", re.compile(r"\bdocument\.write(?:ln)?\s*\(")),
    ("inner_html_assign", re.compile(r"\.(?:innerHTML|outerHTML)\s*=")),
    ("remote_script_tag", re.compile(r"""<script\b[^>]*\bsrc\s*=\s*['"]https?://""", re.IGNORECASE)),
    ("remote_import_scripts", re.compile(r"""\bimportScripts\s*\(\s*['"]https?://""")),
    (
        "hardcoded_remote_fetch",
        re.compile(r"""\bfetch\s*\(\s*['"`]https?://(?!(?:127\.0\.0\.1|localhost|\[::1\])[:/])"""),
    ),
    ("xml_http_request", re.compile(r"\bXMLHttpRequest\b")),
    ("websocket", re.compile(r"\bWebSocket\b")),
    ("event_source", re.compile(r"\bEventSource\b")),
    ("send_beacon", re.compile(r"\bsendBeacon\s*\(")),
    ("insert_adjacent_html", re.compile(r"\binsertAdjacentHTML\s*\(")),
)
VENDOR_EVAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("eval_call", re.compile(r"\beval\s*\(")),
    ("new_function", re.compile(r"\bnew\s+Function\s*\(")),
    ("remote_script_tag", re.compile(r"""<script\b[^>]*\bsrc\s*=\s*['"]https?://""", re.IGNORECASE)),
    ("remote_import_scripts", re.compile(r"""\bimportScripts\s*\(\s*['"]https?://""")),
)


class BuildGateError(RuntimeError):
    """Raised when one or more CWS pre-flight or post-write gates fail."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("CWS packaging failed:\n- " + "\n- ".join(self.errors))


@dataclass(frozen=True)
class BuildResult:
    zip_path: Path
    sha256_path: Path
    sha256: str
    version: str
    file_count: int
    size_bytes: int
    normalized_readability_lf: bool
    warnings: tuple[str, ...] = ()
    normalized_text_lf: bool = False


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_PNG_ALLOWED_BIT_DEPTHS: Dict[int, frozenset[int]] = {
    0: frozenset({1, 2, 4, 8, 16}),
    2: frozenset({8, 16}),
    3: frozenset({1, 2, 4, 8}),
    4: frozenset({8, 16}),
    6: frozenset({8, 16}),
}


def _parse_csp(csp_value: str) -> Dict[str, List[str]]:
    directives: Dict[str, List[str]] = {}
    for raw_part in csp_value.split(";"):
        part = raw_part.strip()
        if not part:
            continue
        tokens = part.split()
        name = tokens[0].lower()
        if name in directives:
            raise ValueError(f"duplicate CSP directive {name!r}")
        directives[name] = tokens[1:]
    return directives


def _validate_png_bytes(rel_path: str, data: bytes, expected_size: int | None, errors: List[str]) -> None:
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        errors.append(f"{rel_path}: invalid PNG signature")
        return
    pos = 8
    chunk_index = 0
    saw_ihdr = False
    saw_idat = False
    saw_iend = False
    width = height = 0
    while pos < len(data):
        if pos + 12 > len(data):
            errors.append(f"{rel_path}: truncated PNG chunk")
            return
        length, chunk_type = struct.unpack(">I4s", data[pos:pos + 8])
        chunk_start = pos + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > len(data):
            errors.append(f"{rel_path}: truncated PNG chunk payload ({chunk_type!r})")
            return
        chunk = data[chunk_start:chunk_end]
        crc_actual = struct.unpack(">I", data[chunk_end:chunk_end + 4])[0]
        crc_expected = zlib.crc32(chunk_type + chunk) & 0xFFFFFFFF
        if crc_actual != crc_expected:
            errors.append(f"{rel_path}: PNG CRC mismatch in chunk {chunk_type!r}")
            return
        if chunk_index == 0:
            if chunk_type != b"IHDR" or length != 13:
                errors.append(f"{rel_path}: missing or malformed PNG IHDR chunk")
                return
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk)
            if width <= 0 or height <= 0:
                errors.append(f"{rel_path}: invalid PNG dimensions {width}x{height}")
            elif expected_size is not None and (width != expected_size or height != expected_size):
                errors.append(f"{rel_path}: PNG dimensions {width}x{height} != declared {expected_size}x{expected_size}")
            allowed_depths = _PNG_ALLOWED_BIT_DEPTHS.get(color_type)
            if allowed_depths is None or bit_depth not in allowed_depths:
                errors.append(f"{rel_path}: invalid PNG color_type={color_type}/bit_depth={bit_depth}")
            if comp != 0 or flt != 0 or interlace not in (0, 1):
                errors.append(f"{rel_path}: invalid PNG compression/filter/interlace {(comp, flt, interlace)}")
            saw_ihdr = True
        elif chunk_type == b"IHDR":
            errors.append(f"{rel_path}: duplicate PNG IHDR chunk")
            return
        elif chunk_type == b"IDAT":
            saw_idat = True
        elif chunk_type == b"IEND":
            if length != 0:
                errors.append(f"{rel_path}: invalid non-empty PNG IEND chunk")
                return
            saw_iend = True
            pos = chunk_end + 4
            break
        chunk_index += 1
        pos = chunk_end + 4
    if not saw_ihdr:
        errors.append(f"{rel_path}: missing PNG IHDR chunk")
    if not saw_idat:
        errors.append(f"{rel_path}: missing PNG IDAT chunk")
    if not saw_iend:
        errors.append(f"{rel_path}: missing PNG IEND chunk")
    elif pos != len(data):
        errors.append(f"{rel_path}: trailing bytes after PNG IEND chunk")


def _measure_png_transparent_margin(data: bytes) -> tuple[int, int, int, int] | None:
    """Return (left, right, top, bottom) transparent margins for 8-bit non-interlaced alpha PNGs."""
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        return None
    pos = 8
    width = height = bit_depth = color_type = 0
    comp = flt = interlace = -1
    saw_ihdr = False
    saw_iend = False
    idat_chunks: List[bytes] = []
    while pos + 12 <= len(data):
        length, chunk_type = struct.unpack(">I4s", data[pos:pos + 8])
        chunk_start = pos + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > len(data):
            return None
        chunk = data[chunk_start:chunk_end]
        crc_actual = struct.unpack(">I", data[chunk_end:chunk_end + 4])[0]
        if crc_actual != (zlib.crc32(chunk_type + chunk) & 0xFFFFFFFF):
            return None
        pos = chunk_end + 4
        if chunk_type == b"IHDR":
            if saw_ihdr or length != 13:
                return None
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", chunk)
            saw_ihdr = True
        elif chunk_type == b"IDAT":
            if not saw_ihdr:
                return None
            idat_chunks.append(chunk)
        elif chunk_type == b"IEND":
            if length != 0:
                return None
            saw_iend = True
            break
    if (
        not saw_ihdr
        or not saw_iend
        or width <= 0
        or height <= 0
        or bit_depth != 8
        or color_type not in (4, 6)
        or (comp, flt, interlace) != (0, 0, 0)
        or not idat_chunks
    ):
        return None
    bpp = 4 if color_type == 6 else 2
    stride = width * bpp
    expected_len = height * (stride + 1)
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(b"".join(idat_chunks), expected_len + 1)
        if len(raw) <= expected_len:
            raw += decomp.flush()
    except zlib.error:
        return None
    if len(raw) != expected_len or decomp.unconsumed_tail:
        return None

    def paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    rows: List[bytearray] = []
    offset = 0
    for _ in range(height):
        filt = raw[offset]
        offset += 1
        row = bytearray(raw[offset:offset + stride])
        offset += stride
        prev = rows[-1] if rows else bytearray(stride)
        if filt == 1:
            for x in range(bpp, stride):
                row[x] = (row[x] + row[x - bpp]) & 0xFF
        elif filt == 2:
            for x in range(stride):
                row[x] = (row[x] + prev[x]) & 0xFF
        elif filt == 3:
            for x in range(stride):
                left = row[x - bpp] if x >= bpp else 0
                row[x] = (row[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif filt == 4:
            for x in range(stride):
                left = row[x - bpp] if x >= bpp else 0
                up_left = prev[x - bpp] if x >= bpp else 0
                row[x] = (row[x] + paeth(left, prev[x], up_left)) & 0xFF
        elif filt != 0:
            return None
        rows.append(row)

    alpha_offset = bpp - 1
    min_x, max_x = width, -1
    min_y, max_y = height, -1
    for y in range(height):
        row = rows[y]
        for x in range(width):
            if row[x * bpp + alpha_offset] > 8:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < min_x or max_y < min_y:
        return None
    return (min_x, width - 1 - max_x, min_y, height - 1 - max_y)


def _check_store_icon_margin_warning(payloads: Dict[str, bytes], warnings: List[str]) -> None:
    data = payloads.get("icons/icon-128.png")
    if not data:
        return
    margins = _measure_png_transparent_margin(data)
    if margins is None:
        return
    min_margin = min(margins)
    if min_margin < 16:
        warnings.append(
            f"icons/icon-128.png transparent margin is {min_margin}px (L/R/T/B={margins}); "
            "CWS Dashboard store uploads recommend a 16px margin (upload store-assets/store-icon-128.png separately on the Dashboard)."
        )


def _load_strict_json_object(raw: bytes, rel_path: str, errors: List[str]) -> dict | None:
    def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
        obj: dict = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON key {key!r}")
            obj[key] = value
        return obj

    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except Exception as exc:
        errors.append(f"{rel_path}: invalid JSON ({exc})")
        return None
    if not isinstance(parsed, dict):
        errors.append(f"{rel_path}: root must be an object")
        return None
    return parsed


def _check_store_text_limits(label: str, text: str, max_len: int, errors: List[str]) -> None:
    if not text.strip():
        errors.append(f"{label}: message must not be empty")
        return
    if any(ch in text for ch in ("\r", "\n", "\0")):
        errors.append(f"{label}: must be single-line plain text without control newlines/NUL")
    char_len = len(text)
    utf16_len = len(text.encode("utf-16-le")) // 2
    if char_len > max_len or utf16_len > max_len:
        errors.append(f"{label}: length {char_len} (UTF-16: {utf16_len}) exceeds CWS limit {max_len}")


def _validate_locales(
    manifest: dict,
    payloads: Dict[str, bytes],
    errors: List[str],
) -> None:
    parsed_locales: Dict[str, Dict[str, str]] = {}
    key_sets: Dict[str, set[str]] = {}
    for locale in REQUIRED_LOCALES:
        rel = f"_locales/{locale}/messages.json"
        if rel not in payloads:
            errors.append(f"{rel}: missing required locale messages file")
            continue
        data = _load_strict_json_object(payloads[rel], rel, errors)
        if data is None:
            continue
        messages: Dict[str, str] = {}
        for key, entry in data.items():
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_@]+", key):
                errors.append(f"{rel}: invalid message key {key!r}")
                continue
            if not isinstance(entry, dict):
                errors.append(f"{rel}: entry {key!r} must be an object")
                continue
            msg = entry.get("message")
            if not isinstance(msg, str) or not msg.strip():
                errors.append(f"{rel}: entry {key!r} must have a non-empty string 'message'")
                continue
            if "description" in entry and not isinstance(entry["description"], str):
                errors.append(f"{rel}: entry {key!r} 'description' must be a string")
            if "placeholders" in entry and not isinstance(entry["placeholders"], dict):
                errors.append(f"{rel}: entry {key!r} 'placeholders' must be an object")
            messages[key] = msg
        parsed_locales[locale] = messages
        key_sets[locale] = set(data.keys())

    if len(key_sets) == len(REQUIRED_LOCALES):
        reference_locale = REQUIRED_LOCALES[0]
        reference_keys = key_sets[reference_locale]
        for locale in REQUIRED_LOCALES[1:]:
            missing = sorted(reference_keys - key_sets[locale])
            extra = sorted(key_sets[locale] - reference_keys)
            if missing or extra:
                errors.append(
                    f"_locales key mismatch ({locale} vs {reference_locale}): "
                    f"missing={missing}, extra={extra}"
                )

    default_locale = manifest.get("default_locale")
    if not isinstance(default_locale, str) or default_locale not in REQUIRED_LOCALES:
        errors.append(
            f"manifest.json: default_locale must be one of {list(REQUIRED_LOCALES)}, got {default_locale!r}"
        )

    for field, max_len in (
        ("name", MAX_EXT_NAME_LENGTH),
        ("description", MAX_EXT_DESCRIPTION_LENGTH),
    ):
        raw_val = manifest.get(field)
        if not isinstance(raw_val, str) or not raw_val.strip():
            errors.append(f"manifest.json: {field} must be a non-empty string")
            continue
        match = MSG_PLACEHOLDER_PATTERN.match(raw_val)
        if match:
            msg_key = match.group(1)
            for locale in REQUIRED_LOCALES:
                if locale not in parsed_locales:
                    continue
                msg_text = parsed_locales[locale].get(msg_key)
                if msg_text is None:
                    errors.append(
                        f"manifest.json: {field} references missing message key {msg_key!r} in _locales/{locale}/messages.json"
                    )
                else:
                    _check_store_text_limits(
                        f"_locales/{locale}/messages.json[{msg_key}] ({field})",
                        msg_text,
                        max_len,
                        errors,
                    )
        elif "__MSG_" in raw_val:
            errors.append(f"manifest.json: malformed __MSG_*__ placeholder in {field}: {raw_val!r}")
        else:
            _check_store_text_limits(f"manifest.json[{field}]", raw_val, max_len, errors)


def _validate_manifest_and_csp(
    source_dir: Path,
    payloads: Dict[str, bytes],
    errors: List[str],
) -> str:
    manifest = _load_strict_json_object(payloads["manifest.json"], "manifest.json", errors)
    if manifest is None:
        return "0.0.0"

    _validate_locales(manifest, payloads, errors)

    if manifest.get("manifest_version") != 3:
        errors.append(f"manifest.json: manifest_version must be 3, got {manifest.get('manifest_version')!r}")

    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_PATTERN.match(version):
        errors.append(f"manifest.json: invalid version {version!r}")
        version = "0.0.0"

    pkg_path = source_dir / "package.json"
    if pkg_path.is_file():
        pkg = _load_strict_json_object(pkg_path.read_bytes(), "package.json", errors)
        if pkg is not None and pkg.get("version") != version:
            errors.append(
                f"version mismatch: manifest.json={version!r} vs package.json={pkg.get('version')!r}"
            )

    if manifest.get("incognito") != "not_allowed":
        errors.append(f"manifest.json: incognito must be 'not_allowed', got {manifest.get('incognito')!r}")

    if not manifest.get("minimum_chrome_version"):
        errors.append("manifest.json: minimum_chrome_version must be set")

    if "sandbox" in manifest:
        errors.append("manifest.json: unexpected sandbox field is forbidden")
    if "externally_connectable" in manifest:
        errors.append("manifest.json: unexpected externally_connectable field is forbidden")

    for perm_field in ("permissions", "optional_permissions"):
        if perm_field not in manifest:
            continue
        permissions = manifest.get(perm_field, [])
        if not isinstance(permissions, list) or not all(isinstance(p, str) for p in permissions):
            errors.append(f"manifest.json: {perm_field} must be a list of strings")
        else:
            for perm in permissions:
                if perm in DANGEROUS_PERMISSIONS:
                    errors.append(f"manifest.json: dangerous {perm_field} forbidden: {perm}")
                elif perm not in ALLOWED_PERMISSIONS:
                    errors.append(f"manifest.json: unexpected {perm_field} not in allowlist: {perm}")

    csp_obj = manifest.get("content_security_policy")
    if not isinstance(csp_obj, dict) or not isinstance(csp_obj.get("extension_pages"), str):
        errors.append("manifest.json: explicit content_security_policy.extension_pages is required")
    else:
        try:
            directives = _parse_csp(csp_obj["extension_pages"])
        except ValueError as exc:
            errors.append(f"CSP: {exc}")
            directives = None
        if directives is not None:
            if directives.get("script-src") != ["'self'"]:
                errors.append(f"CSP: script-src must be exactly [\"'self'\"], got {directives.get('script-src')!r}")
            if directives.get("object-src") != ["'none'"]:
                errors.append(f"CSP: object-src must be [\"'none'\"], got {directives.get('object-src')!r}")
            if directives.get("base-uri") != ["'none'"]:
                errors.append(f"CSP: base-uri must be [\"'none'\"], got {directives.get('base-uri')!r}")
            if directives.get("form-action") != ["'none'"]:
                errors.append(f"CSP: form-action must be [\"'none'\"], got {directives.get('form-action')!r}")
            connect_tokens = directives.get("connect-src")
            if not connect_tokens:
                errors.append("CSP: connect-src directive must be present and loopback-only")
            else:
                for token in connect_tokens:
                    if not LOOPBACK_CONNECT_TOKEN.match(token):
                        errors.append(f"CSP: non-loopback or invalid connect-src token: {token!r}")

    host_permissions = manifest.get("host_permissions")
    if not isinstance(host_permissions, list) or not host_permissions or not all(isinstance(h, str) for h in host_permissions):
        errors.append("manifest.json: host_permissions must be a non-empty list of loopback match patterns")
    else:
        for pattern in host_permissions:
            if pattern not in ALLOWED_LOOPBACK_HOST_PERMISSIONS:
                errors.append(f"manifest.json: non-loopback host_permissions forbidden: {pattern!r}")

    optional_hosts = manifest.get("optional_host_permissions")
    if not isinstance(optional_hosts, list) or not optional_hosts or not all(isinstance(h, str) for h in optional_hosts):
        errors.append("manifest.json: optional_host_permissions must be a non-empty list of HTTP(S) match patterns")
    else:
        for pattern in optional_hosts:
            if pattern not in ALLOWED_OPTIONAL_HOST_PERMISSIONS:
                errors.append(f"manifest.json: disallowed optional_host_permissions pattern: {pattern!r}")

    content_scripts = manifest.get("content_scripts")
    if content_scripts is not None and content_scripts != []:
        errors.append("manifest.json: static content_scripts must be absent or empty in Stage B")

    icon_maps: List[tuple[str, object]] = [("icons", manifest.get("icons"))]
    action = manifest.get("action")
    if isinstance(action, dict):
        icon_maps.append(("action.default_icon", action.get("default_icon")))
    for label, icon_map in icon_maps:
        if not isinstance(icon_map, dict) or not icon_map:
            errors.append(f"manifest.json: {label} must declare PNG icons")
            continue
        for size_key, rel in icon_map.items():
            if not isinstance(size_key, str) or not size_key.isdigit():
                errors.append(f"manifest.json: {label} has non-numeric icon size {size_key!r}")
                continue
            expected_size = int(size_key)
            if not isinstance(rel, str):
                errors.append(f"manifest.json: {label}[{size_key}] path must be a string, got {rel!r}")
                continue
            if rel not in payloads:
                errors.append(f"manifest.json: {label}[{size_key}]={rel!r} is not in CWS allowlist")
                continue
            _validate_png_bytes(rel, payloads[rel], expected_size, errors)

    return version


def _decode_utf8_strict(rel_path: str, data: bytes, errors: List[str]) -> str | None:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append(f"{rel_path}: invalid UTF-8 ({exc})")
        return None


_JS_REGEX_PREFIX_KEYWORDS = frozenset({
    "return", "case", "throw", "in", "of", "typeof", "void",
    "delete", "new", "else", "do", "yield", "await", "export", "default",
})
_JS_REGEX_PREFIX_PUNCT = frozenset("([{,;:=!&|?+-*%^~<>")
_JS_ARRAY_BODY = r"""(?:[^\]'"`]|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)*"""


def _strip_js_comments(source: str) -> str:
    """Strip JS // and /* */ comments while preserving string, template, and regex literals."""
    out: List[str] = []
    n = len(source)
    i = 0
    prev_token = ""
    template_brace_stack: List[int] = []

    def _can_start_regex(token: str) -> bool:
        return not token or token in _JS_REGEX_PREFIX_PUNCT or token in _JS_REGEX_PREFIX_KEYWORDS

    def _scan_template(idx: int) -> int:
        while idx < n:
            ch = source[idx]
            if ch == "\\":
                out.append(source[idx:idx + 2])
                idx += 2
                continue
            if ch == "`":
                out.append("`")
                return idx + 1
            if ch == "$" and idx + 1 < n and source[idx + 1] == "{":
                out.append("${")
                template_brace_stack.append(0)
                return idx + 2
            out.append(ch)
            idx += 1
        return idx

    while i < n:
        ch = source[i]

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            i += 2
            while i < n and source[i] not in ("\n", "\r"):
                i += 1
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            i += 2
            has_newline = False
            while i < n:
                if source[i] == "\n":
                    has_newline = True
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    i += 2
                    break
                i += 1
            out.append("\n" if has_newline else " ")
            continue

        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                c = source[i]
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                if c in ("\n", "\r"):
                    break
                i += 1
            out.append(source[start:i])
            prev_token = "LITERAL"
            continue

        if ch == "`":
            out.append("`")
            i = _scan_template(i + 1)
            prev_token = "{" if template_brace_stack and source[i - 2:i] == "${" else "LITERAL"
            continue

        if ch == "/" and _can_start_regex(prev_token):
            start = i
            i += 1
            in_class = False
            while i < n:
                c = source[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "[" and not in_class:
                    in_class = True
                    i += 1
                    continue
                if c == "]" and in_class:
                    in_class = False
                    i += 1
                    continue
                if c == "/" and not in_class:
                    i += 1
                    while i < n and source[i].isalpha():
                        i += 1
                    break
                if c in ("\n", "\r"):
                    break
                i += 1
            out.append(source[start:i])
            prev_token = "LITERAL"
            continue

        if template_brace_stack:
            if ch == "{":
                template_brace_stack[-1] += 1
                out.append(ch)
                prev_token = "{"
                i += 1
                continue
            if ch == "}":
                if template_brace_stack[-1] == 0:
                    template_brace_stack.pop()
                    out.append("}")
                    i = _scan_template(i + 1)
                    prev_token = "{" if template_brace_stack and source[i - 2:i] == "${" else "LITERAL"
                    continue
                template_brace_stack[-1] -= 1
                out.append(ch)
                prev_token = "}"
                i += 1
                continue

        if ch.isalpha() or ch in ("_", "$"):
            start = i
            i += 1
            while i < n and (source[i].isalnum() or source[i] in ("_", "$")):
                i += 1
            word = source[start:i]
            out.append(word)
            prev_token = word
            continue

        if ch.isdigit():
            start = i
            i += 1
            while i < n and (source[i].isalnum() or source[i] in (".", "_")):
                i += 1
            out.append(source[start:i])
            prev_token = "NUMBER"
            continue

        if ch.isspace():
            out.append(ch)
            i += 1
            continue

        out.append(ch)
        prev_token = ch
        i += 1

    return "".join(out)


def _validate_dynamic_content_scripts(
    payloads: Dict[str, bytes],
    errors: List[str],
) -> None:
    raw_bg = _decode_utf8_strict("background.js", payloads["background.js"], errors)
    if raw_bg is None:
        return
    bg = _strip_js_comments(raw_bg)

    if not re.search(r"""\bconst\s+DYNAMIC_SCRIPT_ID\s*=\s*['"]idm-collector-content['"]""", bg):
        errors.append("background.js: missing DYNAMIC_SCRIPT_ID = 'idm-collector-content' declaration")

    if "chrome.scripting.registerContentScripts" not in bg:
        errors.append("background.js: missing chrome.scripting.registerContentScripts call")

    excludes_match = re.search(
        rf"""\bconst\s+LOOPBACK_EXCLUDES\s*=\s*(?:Object\.freeze\s*\(\s*\[({_JS_ARRAY_BODY})\]\s*\)|\[({_JS_ARRAY_BODY})\])\s*;?""",
        bg,
        flags=re.DOTALL,
    )
    if excludes_match is None:
        errors.append("background.js: missing LOOPBACK_EXCLUDES array declaration")
    else:
        body = excludes_match.group(1) if excludes_match.group(1) is not None else excludes_match.group(2)
        found_excludes = {
            s1 or s2
            for s1, s2 in re.findall(r"'((?:\\.|[^'\\])*)'|\"((?:\\.|[^\"\\])*)\"", body)
        }
        missing = sorted(REQUIRED_LOOPBACK_EXCLUDES - found_excludes)
        if missing:
            errors.append(f"background.js: LOOPBACK_EXCLUDES missing loopback patterns: {missing}")

    if not re.search(r"""\bexcludeMatches\s*:\s*(?:\[\s*\.\.\.\s*LOOPBACK_EXCLUDES\s*\]|LOOPBACK_EXCLUDES\b)""", bg):
        errors.append("background.js: dynamic registration must bind excludeMatches to LOOPBACK_EXCLUDES")

    if not re.search(r"""\bid\s*:\s*DYNAMIC_SCRIPT_ID\b""", bg):
        errors.append("background.js: dynamic registration spec must use id: DYNAMIC_SCRIPT_ID")

    if not re.search(r"""\bjs\s*:\s*\[\s*['"]readability\.js['"]\s*,\s*['"]content\.js['"]\s*\]""", bg):
        errors.append("background.js: dynamic registration must keep js: ['readability.js', 'content.js']")

    if re.search(r"""\ballFrames\s*:\s*true\b""", bg) or not re.search(r"""\ballFrames\s*:\s*false\b""", bg):
        errors.append("background.js: dynamic registration must enforce allFrames: false")

    if not re.search(r"""\bpersistAcrossSessions\s*:\s*true\b""", bg):
        errors.append("background.js: dynamic registration must enforce persistAcrossSessions: true")


def _validate_readability_and_licenses(
    payloads: Dict[str, bytes],
    *,
    normalize_readability_lf: bool,
    errors: List[str],
) -> None:
    prov = _load_strict_json_object(
        payloads["readability.provenance.json"],
        "readability.provenance.json",
        errors,
    )
    if prov is None:
        return

    raw_bytes = payloads["readability.js"]
    digest = _sha256_bytes(raw_bytes)
    size = len(raw_bytes)
    files_meta = prov.get("files") if isinstance(prov, dict) else None
    if not isinstance(files_meta, dict):
        errors.append("readability.provenance.json: missing 'files' map")
        return

    if normalize_readability_lf:
        lf_meta = files_meta.get("lf") or {}
        if digest != lf_meta.get("sha256") or size != lf_meta.get("size_bytes"):
            errors.append(
                f"readability.js (LF-normalized): hash/size mismatch "
                f"(got {digest} / {size}B, expected {lf_meta.get('sha256')} / {lf_meta.get('size_bytes')}B)"
            )
    else:
        matched = any(
            isinstance(meta, dict)
            and digest == meta.get("sha256")
            and size == meta.get("size_bytes")
            for meta in (files_meta.get("lf"), files_meta.get("crlf"))
        )
        if not matched:
            errors.append(
                f"readability.js: hash/size {digest} ({size}B) does not match provenance LF or CRLF entry"
            )

    notice_text = _decode_utf8_strict("NOTICE", payloads["NOTICE"], errors)
    if notice_text is not None and ("Readability" not in notice_text or "Apache" not in notice_text):
        errors.append("NOTICE: must attribute Mozilla Readability and Apache License")

    license_rel = "THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt"
    license_text = _decode_utf8_strict(license_rel, payloads[license_rel], errors)
    if license_text is not None and (
        "Apache License" not in license_text or "Version 2.0, January 2004" not in license_text
    ):
        errors.append(f"{license_rel}: missing official Apache 2.0 header")

    privacy_text = _decode_utf8_strict("PRIVACY.md", payloads["PRIVACY.md"], errors)
    if privacy_text is not None and (
        "Limited Use" not in privacy_text or "loopback" not in privacy_text.casefold()
    ):
        errors.append("PRIVACY.md: must include CWS Limited Use and loopback-only disclosures")

    privacy_html = _decode_utf8_strict("privacy.html", payloads["privacy.html"], errors)
    if privacy_html is not None:
        if "<script" in privacy_html.casefold():
            errors.append("privacy.html: inline or external <script> tags are forbidden")
        if "Limited Use" not in privacy_html or "loopback" not in privacy_html.casefold():
            errors.append("privacy.html: must include CWS Limited Use and loopback-only disclosures")
        for ep in ("/collect", "/collect/visit", "/collect/feed", "/diet/pulse", "/pair/request", "/pair/claim"):
            if ep not in privacy_html:
                errors.append(f"privacy.html: missing endpoint disclosure {ep}")


def _scan_secrets_and_eval(payloads: Dict[str, bytes], errors: List[str]) -> None:
    text_skip = {"THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt"}
    for rel, data in payloads.items():
        if rel.endswith(".png") or rel in text_skip:
            continue
        content = _decode_utf8_strict(rel, data, errors)
        if content is None:
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                errors.append(f"{rel}: potential secret detected ({label})")
        if rel in FIRST_PARTY_CODE_FILES:
            for label, pattern in REMOTE_EVAL_PATTERNS:
                if pattern.search(content):
                    errors.append(f"{rel}: forbidden dynamic/remote pattern ({label})")
        elif rel == "readability.js":
            for label, pattern in VENDOR_EVAL_PATTERNS:
                if pattern.search(content):
                    errors.append(f"{rel}: forbidden remote/eval pattern ({label})")


def _is_reparse_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _collect_payloads(
    source_dir: Path,
    *,
    normalize_readability_lf: bool,
    normalize_text_lf: bool = False,
    errors: List[str],
) -> Dict[str, bytes]:
    resolved_source = source_dir.resolve()
    payloads: Dict[str, bytes] = {}
    for rel in CWS_ALLOWLIST:
        target = source_dir / rel
        current = source_dir
        blocked_link = False
        for part in Path(rel).parts:
            current = current / part
            if _is_reparse_link(current):
                errors.append(f"symlink or junction not permitted in CWS package: {rel}")
                blocked_link = True
                break
        if blocked_link:
            continue
        if not os.path.lexists(target) or not target.exists():
            errors.append(f"missing allowlisted file: {rel}")
            continue
        resolved_target = target.resolve()
        try:
            resolved_target.relative_to(resolved_source)
        except ValueError:
            errors.append(f"allowlisted file escapes source directory: {rel}")
            continue
        if not target.is_file():
            errors.append(f"allowlisted path is not a regular file: {rel}")
            continue
        data = target.read_bytes()
        if (normalize_text_lf and not rel.endswith(".png")) or (
            rel == "readability.js" and normalize_readability_lf
        ):
            data = data.replace(b"\r\n", b"\n")
        payloads[rel] = data
    return payloads


def build_cws_package(
    source_dir: Path = DEFAULT_SOURCE_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    normalize_readability_lf: bool = False,
    normalize_text_lf: bool = False,
) -> BuildResult:
    resolved_source = source_dir.resolve()
    resolved_output = output_dir.resolve()
    try:
        resolved_output.relative_to(resolved_source)
    except ValueError:
        pass
    else:
        raise BuildGateError([
            f"output directory {resolved_output} must NOT be inside extension source {resolved_source}"
        ])

    errors: List[str] = []
    warnings: List[str] = []
    payloads = _collect_payloads(
        resolved_source,
        normalize_readability_lf=normalize_readability_lf,
        normalize_text_lf=normalize_text_lf,
        errors=errors,
    )
    if errors:
        raise BuildGateError(errors)

    version = _validate_manifest_and_csp(resolved_source, payloads, errors)
    _validate_dynamic_content_scripts(payloads, errors)
    _validate_readability_and_licenses(
        payloads,
        normalize_readability_lf=normalize_readability_lf or normalize_text_lf,
        errors=errors,
    )
    _scan_secrets_and_eval(payloads, errors)
    if errors:
        raise BuildGateError(errors)
    _check_store_icon_margin_warning(payloads, warnings)

    resolved_output.mkdir(parents=True, exist_ok=True)
    zip_name = f"information-diet-manager-{version}.zip"
    zip_path = resolved_output / zip_name
    sha_path = resolved_output / f"{zip_name}.sha256"
    tmp_zip: Path | None = None
    tmp_sha: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{zip_name}.",
            suffix=".tmp",
            dir=resolved_output,
            delete=False,
        ) as raw_zip:
            tmp_zip = Path(raw_zip.name)

        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for rel in sorted(CWS_ALLOWLIST):
                info = zipfile.ZipInfo(filename=rel, date_time=FIXED_ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = FIXED_FILE_MODE << 16
                zf.writestr(info, payloads[rel])

        # Post-write integrity verification on temp archive before atomic replace
        with zipfile.ZipFile(tmp_zip, mode="r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise BuildGateError([f"zip CRC check failed on member: {bad_member}"])
            names = zf.namelist()
            if set(names) != set(CWS_ALLOWLIST) or names != sorted(CWS_ALLOWLIST):
                raise BuildGateError([
                    f"zip entries do not strictly match sorted CWS allowlist: {names!r}"
                ])

        archive_bytes = tmp_zip.read_bytes()
        digest = _sha256_bytes(archive_bytes)
        os.replace(tmp_zip, zip_path)
        tmp_zip = None

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=f".{zip_name}.sha256.",
            suffix=".tmp",
            dir=resolved_output,
            delete=False,
        ) as raw_sha:
            tmp_sha = Path(raw_sha.name)
            raw_sha.write(f"{digest}  {zip_name}\n")
        os.replace(tmp_sha, sha_path)
        tmp_sha = None
    finally:
        if tmp_zip is not None:
            tmp_zip.unlink(missing_ok=True)
        if tmp_sha is not None:
            tmp_sha.unlink(missing_ok=True)

    return BuildResult(
        zip_path=zip_path,
        sha256_path=sha_path,
        sha256=digest,
        version=version,
        file_count=len(CWS_ALLOWLIST),
        size_bytes=len(archive_bytes),
        normalized_readability_lf=normalize_readability_lf or normalize_text_lf,
        warnings=tuple(warnings),
        normalized_text_lf=normalize_text_lf,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--normalize-readability-lf",
        action="store_true",
        help="Normalize CRLF to LF for readability.js inside the zip (does not alter source).",
    )
    parser.add_argument(
        "--normalize-text-lf",
        action="store_true",
        help="Normalize CRLF to LF for all text files inside the zip for cross-OS deterministic digests (does not alter source).",
    )
    args = parser.parse_args(argv)
    try:
        result = build_cws_package(
            args.source,
            args.output_dir,
            normalize_readability_lf=args.normalize_readability_lf,
            normalize_text_lf=args.normalize_text_lf,
        )
    except BuildGateError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(
        f"CWS package built: {result.zip_path} "
        f"({result.file_count} files, {result.size_bytes} bytes, sha256={result.sha256})"
    )
    print(f"Checksum sidecar : {result.sha256_path}")
    for note in result.warnings:
        print(f"NOTE: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
