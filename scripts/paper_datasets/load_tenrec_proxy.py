"""Local-path loader for Tenrec engagement proxy (yuan2022tenrec).

PROXY WARNING: Tenrec provides recommender-feed engagement signals (click, like,
share, follow, optional watching/read proxies). It is NOT browser active tab
dwell time, NOT browser scroll depth, and NOT cognitive reading comprehension.
Zero network downloads.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .common import (
    DEFAULT_MAX_CHARS,
    DatasetRecord,
    build_dataset_manifest,
    build_record,
    infer_split_from_name,
    run_loader_cli,
)

DATASET_NAME = "tenrec_proxy"
CITATION_KEY = "yuan2022tenrec"
LICENSE_NOTE = (
    "Tenrec (yuan2022tenrec, Tencent): academic non-commercial research use only; "
    "review official dataset terms before use. Never commit corpus files."
)
PROXY_WARNING = (
    "Tenrec is a multi-signal recommender ENGAGEMENT PROXY (click/like/share/follow) "
    "— NOT browser active tab dwell time, NOT browser scroll depth, and NOT reading comprehension!"
)

_OPTIONAL_INT_SIGNALS = ("click", "like", "share", "follow", "watching_times")
_OPTIONAL_FLOAT_SIGNALS = ("read_percentage",)
_MISSING_TOKENS = frozenset({"", "none", "null", "na"})
_INT_STRING_RE = re.compile(r"^[+-]?\d+(?:\.0+)?$")


def _parse_optional_int(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"Expected integer or missing value, got bool {raw!r}")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer():
            raise ValueError(f"Expected integer value, got {raw!r}")
        return int(raw)
    s = str(raw).strip()
    if s.lower() in _MISSING_TOKENS:
        return None
    if not _INT_STRING_RE.match(s):
        raise ValueError(f"Expected integer value, got {raw!r}")
    return int(s.split(".", 1)[0])


def _parse_optional_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"Expected float or missing value, got bool {raw!r}")
    s = str(raw).strip()
    if s.lower() in _MISSING_TOKENS:
        return None
    val = float(s)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite float value is not allowed: {raw!r}")
    return val


def _row_to_record(
    row: Mapping[str, Any],
    *,
    idx: int,
    split: Optional[str],
    max_chars: Optional[int],
) -> DatasetRecord:
    item_id = str(row.get("item_id") or row.get("article_id") or row.get("video_id") or "").strip()
    if not item_id:
        raise ValueError(f"Tenrec row {idx} missing item_id/article_id/video_id")

    signals: Dict[str, Any] = {}
    has_any_signal = False
    for key in _OPTIONAL_INT_SIGNALS:
        if key in row:
            val = _parse_optional_int(row.get(key))
            signals[key] = val
            if val is not None:
                has_any_signal = True
        else:
            signals[key] = None

    for key in _OPTIONAL_FLOAT_SIGNALS:
        if key in row:
            val = _parse_optional_float(row.get(key))
            signals[key] = val
            if val is not None:
                has_any_signal = True
        else:
            signals[key] = None

    if not has_any_signal:
        raise ValueError(
            f"Tenrec row {idx} has no recognizable engagement signal "
            f"(expected at least one of {_OPTIONAL_INT_SIGNALS + _OPTIONAL_FLOAT_SIGNALS})"
        )

    raw_cat = str(row.get("video_category") or row.get("category") or "").strip()
    click_val = signals["click"]
    if raw_cat:
        native_label = raw_cat
    elif click_val is not None:
        native_label = f"click_{click_val}"
    else:
        native_label = "engagement_row"

    title = str(row.get("title") or "").strip()
    text = str(row.get("text") or row.get("content") or title).strip()

    user_id = str(row.get("user_id") or "").strip() or None
    metadata: Dict[str, Any] = {
        "user_id": user_id,
        "item_id": item_id,
        "proxy_type": "feed_engagement_not_browser_dwell",
        "browser_dwell_ms": None,
        "browser_scroll_pct": None,
        **signals,
    }
    return build_record(
        dataset=DATASET_NAME,
        record_id=f"{DATASET_NAME}:{item_id}:{idx}",
        lang="zh",
        title=title,
        text=text,
        native_label=native_label,
        mapped_7_label=None,
        task_type="engagement_proxy",
        max_chars=max_chars,
        split=split,
        metadata=metadata,
    )


def load_tenrec_proxy(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load Tenrec interaction file(s) from a local path as engagement proxies."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Tenrec input path does not exist: {resolved}")

    if resolved.is_dir():
        files = sorted(
            p
            for p in resolved.rglob("*")
            if p.is_file() and p.suffix.lower() in {".csv", ".tsv", ".jsonl", ".json"}
        )
        if not files:
            raise ValueError(f"No CSV/TSV/JSONL files found under {resolved}")
    else:
        files = [resolved]

    records: List[DatasetRecord] = []
    global_idx = 0
    for path in files:
        split = infer_split_from_name(path.name)
        suffix = path.suffix.lower()
        if suffix in {".jsonl", ".json"}:
            with path.open("r", encoding="utf-8-sig") as handle:
                for line in handle:
                    if limit is not None and len(records) >= limit:
                        break
                    stripped = line.strip()
                    if not stripped:
                        continue
                    obj = json.loads(stripped)
                    records.append(
                        _row_to_record(obj, idx=global_idx, split=split, max_chars=max_chars)
                    )
                    global_idx += 1
        elif suffix in {".csv", ".tsv"}:
            delim = "\t" if suffix == ".tsv" else ","
            quoting = csv.QUOTE_NONE if suffix == ".tsv" else csv.QUOTE_MINIMAL
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, delimiter=delim, quoting=quoting)
                if reader.fieldnames is None:
                    raise ValueError(f"Tenrec table missing header row: {path}")
                for row in reader:
                    if limit is not None and len(records) >= limit:
                        break
                    records.append(
                        _row_to_record(row, idx=global_idx, split=split, max_chars=max_chars)
                    )
                    global_idx += 1
        else:
            raise ValueError(f"Unsupported Tenrec input format: {path}")
        if limit is not None and len(records) >= limit:
            break

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        proxy_warning=PROXY_WARNING,
        max_chars=max_chars,
        label_mapping=None,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description=(
            "Load locally downloaded Tenrec engagement proxy (NOT browser scroll/dwell; "
            "no network access)."
        ),
        load_fn=load_tenrec_proxy,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
