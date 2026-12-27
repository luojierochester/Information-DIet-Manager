from __future__ import annotations

import json
from typing import Annotated, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, field_validator


MAX_INGEST_TS = 253402300799999  # 9999-12-31T23:59:59.999Z
MAX_TAGS = 10
MAX_TAG_LENGTH = 40
MAX_META_BYTES = 8192
MAX_META_DEPTH = 8
MAX_META_NODES = MAX_META_BYTES // 2
MAX_BATCH_COLLECT_ITEMS = 50


def _reject_bad_chars(value: str) -> str:
    if any(0xD800 <= ord(ch) <= 0xDFFF or ch == "\x00" for ch in value):
        raise ValueError("String must not contain null bytes or lone Unicode surrogates")
    return value


def _reject_optional_bad_chars(value: Optional[str]) -> Optional[str]:
    if value is not None:
        _reject_bad_chars(value)
    return value


def _validate_http_url(value: HttpUrl) -> HttpUrl:
    raw = str(value)
    _reject_bad_chars(raw)
    if value.port is not None and not (1 <= value.port <= 65535):
        raise ValueError("URL port must be between 1 and 65535")
    parsed = urlsplit(raw)
    if "\\" in parsed.netloc:
        raise ValueError("Invalid URL netloc")
    try:
        parsed_port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL port") from exc
    if parsed_port is not None and not (1 <= parsed_port <= 65535):
        raise ValueError("URL port must be between 1 and 65535")
    return value


ValidHttpUrl = Annotated[HttpUrl, AfterValidator(_validate_http_url)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300), AfterValidator(_reject_bad_chars)]
Tag = Annotated[str, StringConstraints(max_length=MAX_TAG_LENGTH), AfterValidator(_reject_bad_chars)]


def _check_json_value(value: object, depth: int = 1, budget: Optional[List[int]] = None) -> None:
    """Bound container nesting and node count before serialization, including cyclic Python inputs."""
    if budget is None:
        budget = [0]
    budget[0] += 1
    if budget[0] > MAX_META_NODES:
        raise ValueError(f"meta must contain at most {MAX_META_NODES} JSON values")
    if isinstance(value, (dict, list)):
        if depth > MAX_META_DEPTH:
            raise ValueError(f"meta must have at most {MAX_META_DEPTH} container levels")
        if isinstance(value, dict):
            for key in value:
                if not isinstance(key, str):
                    raise ValueError("meta object keys must be strings")
                _reject_bad_chars(key)
            children = value.values()
        else:
            children = value
        for child in children:
            _check_json_value(child, depth + 1, budget)
    elif isinstance(value, str):
        _reject_bad_chars(value)
    elif value is not None and not isinstance(value, (int, float, bool)):
        raise ValueError("meta values must be JSON serializable")


class IngestItem(BaseModel):
    url: ValidHttpUrl = Field(..., max_length=2048)
    title: Title
    text: Optional[str] = Field(default=None, max_length=2000)
    ts: int = Field(
        ..., strict=True, ge=0, le=MAX_INGEST_TS,
        description="Unix epoch milliseconds (access time), from 1970 through year 9999.",
    )
    source: Literal["plugin", "import"]

    # Optional extension fields (keep stable names for future use)
    lang: Optional[str] = Field(default=None, max_length=16)
    channel: Optional[str] = Field(default=None, max_length=32)
    author: Optional[str] = Field(default=None, max_length=120)
    tags: Optional[List[Tag]] = Field(default=None, max_length=MAX_TAGS)
    meta: Optional[Dict[str, object]] = None

    @field_validator("text", "lang", "channel", "author")
    @classmethod
    def validate_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _reject_optional_bad_chars(value)

    @field_validator("meta")
    @classmethod
    def validate_meta(cls, value: Optional[Dict[str, object]]) -> Optional[Dict[str, object]]:
        if value is None:
            return value
        _check_json_value(value)
        try:
            encoded = json.dumps(
                value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("meta must contain finite, UTF-8 JSON values") from exc
        if len(encoded) > MAX_META_BYTES:
            raise ValueError(f"meta must be at most {MAX_META_BYTES} UTF-8 bytes as compact JSON")
        return value


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: List[IngestItem] = Field(..., min_length=1, max_length=MAX_BATCH_COLLECT_ITEMS)


class IngestAck(BaseModel):
    inserted: int
    duplicates: int
    failed: int = 0


class VisitTelemetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: ValidHttpUrl = Field(..., max_length=2048)
    visited_at: int = Field(
        ..., strict=True, ge=0, le=MAX_INGEST_TS,
        description="Unix epoch milliseconds identifying the visit session.",
    )
    active_dwell_ms: int = Field(
        ..., strict=True, ge=0, le=86_400_000,
        description="Cumulative visible active reading duration in milliseconds.",
    )
    max_scroll_pct: Optional[int] = Field(default=None, strict=True, ge=0, le=100)


class VisitTelemetryAck(BaseModel):
    recorded: int
    matched: bool


class PairingRequestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_name: str = Field(default="Chrome Extension", min_length=1, max_length=48)
    code_challenge: str = Field(..., min_length=64, max_length=64, pattern=r"^[a-fA-F0-9]{64}$")

    @field_validator("client_name")
    @classmethod
    def validate_client_name(cls, value: str) -> str:
        return _reject_bad_chars(value)


class PairingClaimPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(..., min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    code_verifier: str = Field(..., min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class DesktopExchangePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bootstrap_code: str = Field(..., min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class DietModePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = Field(..., pattern=r"^(balanced|deep_work|exploration|detox)$")


class NutritionConfigPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["disabled", "ollama", "openai_compatible"]
    base_url: Optional[str] = Field(default=None, max_length=512)
    model: Optional[str] = Field(default=None, max_length=120)
    allow_remote_api: Optional[bool] = None
    api_key: Optional[str] = Field(default=None, max_length=256)
    clear_api_key: bool = False

    @field_validator("base_url", "model", "api_key")
    @classmethod
    def validate_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _reject_optional_bad_chars(value)


class NutritionBatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=8, strict=True, ge=1, le=20)
    scope: Literal["priority", "recent"] = "priority"
    force: bool = False


class FeedTelemetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: ValidHttpUrl = Field(..., max_length=2048)
    channel: Optional[str] = Field(default="soc", max_length=32)
    started_at: int = Field(..., strict=True, ge=0, le=MAX_INGEST_TS)
    active_dwell_ms: int = Field(..., strict=True, ge=0, le=86_400_000)
    scroll_bursts: int = Field(default=0, strict=True, ge=0, le=10_000)

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        _reject_bad_chars(value)
        stripped = value.strip()
        return stripped if stripped else None


class FeedTelemetryAck(BaseModel):
    recorded: int
    host: str


class ItemCurationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: int = Field(..., strict=True, ge=1, le=2**63 - 1)
    starred: Optional[bool] = None
    digestion_override: Optional[Literal["deep", "dismissed"]] = None
    clear_digestion_override: bool = False
    custom_category: Optional[str] = Field(default=None, max_length=32)
    clear_custom_category: bool = False
    custom_tags: Optional[List[Tag]] = Field(default=None, max_length=8)
    clear_custom_tags: bool = False

    @field_validator("custom_category")
    @classmethod
    def validate_custom_category(cls, value: Optional[str]) -> Optional[str]:
        return _reject_optional_bad_chars(value)

    @field_validator("custom_tags")
    @classmethod
    def validate_custom_tags(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return value
        if any(not entry.strip() for entry in value):
            raise ValueError("custom_tags must not contain blank or whitespace-only entries")
        return value



