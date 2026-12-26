"""Dataset export row shaping and privacy filters for training exports."""
from __future__ import annotations

import ipaddress
import re
from typing import Any, Dict, Iterable, Optional
from urllib.parse import parse_qsl, unquote, urlsplit

from . import export_io
from .analysis_json import load_analysis_json
from .ingestion_parsers import _clean_optional_str
from .utils import normalize_text

EXPORT_CSV_COLUMNS = {
    "analysis": ("id", "title", "url", "analysis_text", "text", "channel", "ts",
                 "source", "lang", "author", "tags", "meta"),
    "raw": ("id", "url", "title", "text", "ts", "source", "lang", "channel",
            "author", "tags", "meta", "created_at"),
}
TRAINING_CSV_COLUMNS = ("input", "label", "ts", "url", "title", "source")
TRAINING_RESEARCH_CSV_COLUMNS = TRAINING_CSV_COLUMNS + (
    "item_id",
    "domain_group",
    "url_hash",
    "content_hash",
    "is_title_only",
    "label_provenance",
    "digestion_override",
    "active_dwell_ms",
    "max_scroll_pct",
)


_INTERNAL_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".corp")
_MULTIPART_PUBLIC_SUFFIXES = frozenset({
    "co.uk", "org.uk", "ac.uk", "gov.uk",
    "com.cn", "net.cn", "org.cn", "edu.cn", "gov.cn",
    "co.jp", "ne.jp", "or.jp", "ac.jp",
    "com.au", "net.au", "org.au",
    "co.kr", "com.tw", "org.tw", "com.hk",
    "co.in", "com.br", "com.sg", "co.nz", "com.mx",
})
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_IPV4_NUM_LABEL_RE = re.compile(r"(?:0[xX][0-9a-fA-F]*|[0-9]+)\Z")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_CONTROL_OR_WS_RE = re.compile(r"[\s\x00-\x1f\x7f]")
# Anchor auth URL matching to hostname labels, path segments, and query keys so
# CS/engineering essays mentioning "register", "verify", "callback", or "auth"
# in titles or article slugs are not falsely dropped.
_AUTH_HOST_RE = re.compile(
    r"(?:^|\.)(?:"
    r"login|signin|sign[-_]?in|signup|sign[-_]?up|oauth2?|sso|"
    r"auth|authn|authz|billing|saml|passwd"
    r")(?:\.|$)",
    re.IGNORECASE,
)
_AUTH_PATH_RE = re.compile(
    r"(?:^|/)(?:"
    r"login|signin|sign[-_]?in|signup|sign[-_]?up|oauth2?|authorize|sso|"
    r"callback|logout|sign[-_]?out|register|captcha|verify|auth|authn|authz|"
    r"2fa|mfa|otp|billing|checkout|orders?|payment|cart|saml|password|passwd|"
    r"reset[-_]?password|forgot[-_]?password|verify[-_]?email|auth[-_]?callback|oauth[-_]?callback"
    r")(?:/|\.(?:html?|php|aspx?|jsp|cgi)|$)",
    re.IGNORECASE,
)
_AUTH_QUERY_KEY_RE = re.compile(
    r"^(?:"
    r"login|signin|sign[-_]?in|signup|sign[-_]?up|oauth2?|authorize|sso|"
    r"callback|logout|sign[-_]?out|register|captcha|verify|verify[-_]?token|verification[-_]?token|"
    r"auth|authn|authz|auth[-_]?token|id[-_]?token|access[-_]?token|refresh[-_]?token|"
    r"token|api[-_]?key|key|session|session[-_]?id|sid|phpsessid|jsessionid|"
    r"csrf[-_]?token|xsrf[-_]?token|client[-_]?secret|secret|jwt|sig|signature|"
    r"code|state|nonce|invite[-_]?token|magic[-_]?token|email|"
    r"2fa|mfa|otp|billing|saml|samlrequest|samlresponse|password|passwd|reset[-_]?token"
    r")$",
    re.IGNORECASE,
)
_AUTH_TITLE_ASCII_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"login|signin|sign[-_\s]+in|signup|sign[-_\s]+up|logout|sign[-_\s]+out|"
    r"log[-_\s]+in|log[-_\s]+out|captcha|two[- ]factor\s+authentication|"
    r"reset\s+password|forgot\s+password|enter\s+password|"
    r"verify\s+your\s+(?:email|account)|please\s+verify"
    r")(?![a-z0-9])",
    re.IGNORECASE,
)
_AUTH_CJK_KEYWORDS = (
    "登录", "密码", "我的订单", "订单详情", "确认订单", "订单结算", "提交订单",
    "订单中心", "订单列表", "订单支付", "支付订单", "订单确认", "待付款",
    "取消订单", "历史订单", "全部订单", "去结算", "确认收货",
)
_SEARCH_PATH_RE = re.compile(r"(?:^|/)search(?:/|\.(?:html?|php|aspx?|jsp)|$)", re.IGNORECASE)
_SEARCH_QUERY_KEYS = frozenset({"q", "query", "wd", "kw", "search_query"})
_SEARCH_TITLE_PHRASES = ("code search results", "google search")
_SEARCH_CJK_KEYWORDS = ("搜索",)


def shape_export_rows(rows: Iterable[Dict[str, Any]], view: str) -> Iterable[Dict[str, Any]]:
    for r in rows:
        title = _clean_optional_str(r.get("title")) or ""
        raw_text = _clean_optional_str(r.get("text"))

        tags = load_analysis_json(r.get("tags"))
        meta = load_analysis_json(r.get("meta"))

        if view == "analysis":
            text = raw_text or title
            yield {
                "id": r.get("id"),
                "title": title,
                "url": r.get("url"),
                "analysis_text": text,
                "text": text,
                "channel": _clean_optional_str(r.get("channel")) or "unknown",
                "ts": r.get("ts"),
                "source": r.get("source"),
                "lang": r.get("lang"),
                "author": r.get("author"),
                "tags": tags,
                "meta": meta,
            }
        else:  # raw
            yield {
                "id": r.get("id"),
                "url": r.get("url"),
                "title": title,
                "text": raw_text,
                "ts": r.get("ts"),
                "source": r.get("source"),
                "lang": r.get("lang"),
                "channel": r.get("channel"),
                "author": r.get("author"),
                "tags": tags,
                "meta": meta,
                "created_at": r.get("created_at"),
            }


def _is_non_canonical_ipv4(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if not h or ":" in h:
        return False
    try:
        ip = ipaddress.ip_address(h)
        if isinstance(ip, ipaddress.IPv4Address):
            return str(ip) != h
        return False
    except ValueError:
        pass
    labels = h.split(".")
    return bool(labels) and bool(_IPV4_NUM_LABEL_RE.fullmatch(labels[-1]))


def _is_non_global_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, ipaddress.IPv6Address):
        if address.is_site_local:
            return True
        if address.sixtofour is not None and _is_non_global_ip(address.sixtofour):
            return True
        if address.teredo is not None and any(_is_non_global_ip(ip) for ip in address.teredo):
            return True
    if isinstance(address, ipaddress.IPv4Address) and address in _CGNAT_NETWORK:
        return True
    # Global/private flags alone miss some reserved, multicast, CGNAT and site-local IPs.
    return (
        not address.is_global
        or address.is_private
        or address.is_multicast
        or address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_reserved
    )


def _host_is_private(host: str) -> bool:
    h = (host or "").strip().lower()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    h = h.rstrip(".")
    if not h:
        return True
    if "%" in h or "\\" in h or _CONTROL_OR_WS_RE.search(h):
        return True
    if not h.isascii():
        try:
            h = h.encode("idna").decode("ascii").lower().rstrip(".")
        except (UnicodeError, ValueError):
            return True
        if (
            not h
            or not h.isascii()
            or any(ch in h for ch in ("%", "\\", "@", "/", ":"))
            or _CONTROL_OR_WS_RE.search(h)
        ):
            return True
    if h == "localhost" or h.endswith(_INTERNAL_HOST_SUFFIXES):
        return True
    try:
        address = ipaddress.ip_address(h)
    except ValueError:
        if "." not in h or _is_non_canonical_ipv4(h):
            return True
        # Inspect the URL only: resolving a DNS name leaks browsing hosts and
        # cannot guarantee the address to which it will resolve in the future.
        return False
    return _is_non_global_ip(address)


def _is_internal_url(url: str) -> bool:
    if not isinstance(url, str):
        return True
    raw = url.strip()
    if not raw or _CONTROL_CHAR_RE.search(raw):
        return True
    try:
        u = urlsplit(raw)
        if u.scheme.lower() not in ("http", "https"):
            return True
        if not u.netloc or "\\" in u.netloc or "%" in u.netloc or _CONTROL_OR_WS_RE.search(u.netloc):
            return True
        if u.username is not None or u.password is not None or "@" in u.netloc:
            return True
        # Accessing u.port validates port syntax and range; reject port 0 explicitly.
        port = u.port
        if port is not None and not (1 <= port <= 65535):
            return True
        host = u.hostname or ""
        if not host:
            return True
        return _host_is_private(host)
    except Exception:
        return True


def _unquote_iteratively(value: str, max_passes: int = 4) -> str:
    current = value or ""
    for _ in range(max_passes):
        decoded = unquote(current)
        if decoded == current:
            break
        current = decoded
    return current


def _strip_matrix_params(path: str) -> str:
    if ";" not in path:
        return path
    return "/".join(seg.split(";", 1)[0] for seg in path.split("/"))


def _is_auth_like(url: str, title: Optional[str] = None) -> bool:
    if isinstance(url, str) and url:
        try:
            u = urlsplit(url)
            host = (u.hostname or "").strip().lower().rstrip(".")
            if host and _AUTH_HOST_RE.search(host):
                return True
            path = _strip_matrix_params(_unquote_iteratively(u.path).lower())
            if path and (_AUTH_PATH_RE.search(path) or any(k in path for k in _AUTH_CJK_KEYWORDS)):
                return True
            query_sources = [u.query]
            frag = _unquote_iteratively(u.fragment).lower()
            if frag:
                frag_path, sep, frag_query = frag.partition("?")
                frag_path_clean = _strip_matrix_params(frag_path)
                if frag_path_clean and (
                    _AUTH_PATH_RE.search(frag_path_clean)
                    or any(k in frag_path_clean for k in _AUTH_CJK_KEYWORDS)
                ):
                    return True
                if sep and frag_query:
                    query_sources.append(frag_query)
                if "=" in frag_path:
                    query_sources.append(frag_path)
            for qs in query_sources:
                for k, v in parse_qsl(qs, keep_blank_values=True):
                    k_norm = _unquote_iteratively(k).strip().lower()
                    v_norm = _unquote_iteratively(v).strip().lower()
                    if _AUTH_QUERY_KEY_RE.fullmatch(k_norm):
                        return True
                    if any(kw in k_norm or kw in v_norm for kw in _AUTH_CJK_KEYWORDS):
                        return True
                    if v_norm.startswith(("/", "http://", "https://")):
                        try:
                            vu = urlsplit(v_norm)
                            v_host = (vu.hostname or "").strip().lower().rstrip(".")
                            v_path = _strip_matrix_params(_unquote_iteratively(vu.path).lower())
                            if (v_host and _AUTH_HOST_RE.search(v_host)) or _AUTH_PATH_RE.search(v_path):
                                return True
                        except Exception:
                            pass
        except Exception:
            raw = _unquote_iteratively(url).lower()
            raw_path = _strip_matrix_params(raw.partition("?")[0])
            if _AUTH_PATH_RE.search(raw_path) or _AUTH_PATH_RE.search(raw) or any(k in raw for k in _AUTH_CJK_KEYWORDS):
                return True
    if title:
        t_norm = _unquote_iteratively(title).lower()
        if _AUTH_TITLE_ASCII_RE.search(t_norm) or any(k in t_norm for k in _AUTH_CJK_KEYWORDS):
            return True
    return False


def _extract_domain_group(url: str) -> str:
    """Return lowercased registrable host (eTLD+1 heuristic, IP literals preserved)."""
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        host = (urlsplit(url.strip()).hostname or "").strip().lower().rstrip(".")
    except Exception:
        return ""
    if not host:
        return ""
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if host.startswith("www."):
        host = host[4:]
    labels = [lbl for lbl in host.split(".") if lbl]
    if len(labels) <= 2:
        return ".".join(labels)
    if ".".join(labels[-2:]) in _MULTIPART_PUBLIC_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _is_search_like(url: str, title: Optional[str] = None) -> bool:
    if isinstance(url, str) and url:
        try:
            u = urlsplit(url)
            path = _unquote_iteratively(u.path).lower()
            if _SEARCH_PATH_RE.search(path) or any(k in path for k in _SEARCH_CJK_KEYWORDS):
                return True
            query_sources = [u.query]
            frag = _unquote_iteratively(u.fragment).lower()
            if frag:
                frag_path, sep, frag_query = frag.partition("?")
                if _SEARCH_PATH_RE.search(frag_path) or any(k in frag_path for k in _SEARCH_CJK_KEYWORDS):
                    return True
                if sep and frag_query:
                    query_sources.append(frag_query)
            for qs in query_sources:
                for k, v in parse_qsl(qs, keep_blank_values=True):
                    k_norm = _unquote_iteratively(k).strip().lower()
                    v_norm = _unquote_iteratively(v).strip().lower()
                    if k_norm in _SEARCH_QUERY_KEYS:
                        return True
                    if any(kw in k_norm or kw in v_norm for kw in _SEARCH_CJK_KEYWORDS):
                        return True
        except Exception:
            raw = _unquote_iteratively(url).lower()
            if _SEARCH_PATH_RE.search(raw) or any(kw in raw for kw in _SEARCH_CJK_KEYWORDS):
                return True
    if title:
        t_norm = _unquote_iteratively(title).lower()
        if any(phrase in t_norm for phrase in _SEARCH_TITLE_PHRASES):
            return True
        if any(kw in t_norm for kw in _SEARCH_CJK_KEYWORDS):
            return True
    return False


def _compress_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def prepare_training_rows(
    rows: Iterable[Dict[str, Any]],
    *,
    budget: export_io.PreparationBudget,
    label_field: str,
    exclude_internal: bool,
    exclude_auth_pages: bool,
    exclude_search_pages: bool,
    dedup_by_input: bool,
    max_input_len: int,
    curated_labels: Optional[Dict[int, str]] = None,
    include_research_meta: bool = False,
    curation_meta: Optional[Dict[int, Dict[str, Any]]] = None,
    attention_meta: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Iterable[Dict[str, Any]]:
    if isinstance(max_input_len, bool) or not isinstance(max_input_len, int) or max_input_len <= 0:
        raise ValueError("max_input_len must be a positive integer")
    return _iter_training_rows(
        rows,
        budget=budget,
        label_field=label_field,
        exclude_internal=exclude_internal,
        exclude_auth_pages=exclude_auth_pages,
        exclude_search_pages=exclude_search_pages,
        dedup_by_input=dedup_by_input,
        max_input_len=max_input_len,
        curated_labels=curated_labels,
        include_research_meta=include_research_meta,
        curation_meta=curation_meta,
        attention_meta=attention_meta,
    )


def _iter_training_rows(
    rows: Iterable[Dict[str, Any]],
    *,
    budget: export_io.PreparationBudget,
    label_field: str,
    exclude_internal: bool,
    exclude_auth_pages: bool,
    exclude_search_pages: bool,
    dedup_by_input: bool,
    max_input_len: int,
    curated_labels: Optional[Dict[int, str]] = None,
    include_research_meta: bool = False,
    curation_meta: Optional[Dict[int, Dict[str, Any]]] = None,
    attention_meta: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Iterable[Dict[str, Any]]:
    for r in rows:
        has_id = r.get("id") is not None
        row_id = int(r["id"]) if has_id else -1
        if label_field == "curated":
            if not curated_labels or row_id not in curated_labels:
                continue
            resolved_label = curated_labels[row_id]
        else:
            resolved_label = _clean_optional_str(r.get(label_field)) or "unknown"

        url = str(r.get("url") or "")
        title = _clean_optional_str(r.get("title")) or ""
        raw_text = _clean_optional_str(r.get("text"))
        text = raw_text or title

        if exclude_internal and _is_internal_url(url):
            continue
        if exclude_auth_pages and _is_auth_like(url, title):
            continue
        if exclude_search_pages and _is_search_like(url, title):
            continue

        input_text = _compress_ws(text)
        if not input_text:
            continue
        if len(input_text) > max_input_len:
            input_text = input_text[:max_input_len]

        label = resolved_label

        if dedup_by_input:
            key = normalize_text("", input_text)
            if budget.duplicate(key):
                continue

        out_row: Dict[str, Any] = {
            "input": input_text,
            "label": label,
            "ts": r.get("ts"),
            "url": url,
            "title": title,
            "source": r.get("source"),
        }
        if include_research_meta:
            c_info = (curation_meta or {}).get(row_id) if has_id else None
            a_info = (attention_meta or {}).get(row_id) if has_id else None
            digestion_override = (
                c_info.get("digestion_override")
                if isinstance(c_info, dict)
                else r.get("digestion_override")
            )
            active_dwell_ms = (
                a_info.get("active_dwell_ms")
                if isinstance(a_info, dict) and "active_dwell_ms" in a_info
                else r.get("active_dwell_ms")
            )
            max_scroll_pct = (
                a_info.get("max_scroll_pct")
                if isinstance(a_info, dict) and "max_scroll_pct" in a_info
                else r.get("max_scroll_pct")
            )
            out_row.update({
                "item_id": row_id if has_id else None,
                "domain_group": _extract_domain_group(url),
                "url_hash": r.get("url_hash"),
                "content_hash": r.get("content_hash"),
                "is_title_only": (raw_text is None) or (_compress_ws(raw_text) == _compress_ws(title)),
                "label_provenance": "curated" if label_field == "curated" else f"field:{label_field}",
                "digestion_override": digestion_override,
                "active_dwell_ms": active_dwell_ms,
                "max_scroll_pct": max_scroll_pct,
            })
        yield out_row
