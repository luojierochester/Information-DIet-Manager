"""Local-path loader for CLUE TNEWS (ZH short-headline classification, xu2020clue).

Zero network downloads. Reads local ``train.json`` / ``dev.json`` / ``test.json``
(JSONL format) or a single JSONL file.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .common import (
    DEFAULT_MAX_CHARS,
    DatasetRecord,
    build_dataset_manifest,
    build_record,
    infer_split_from_name,
    map_label_conservative,
    run_loader_cli,
)

DATASET_NAME = "tnews"
CITATION_KEY = "xu2020clue"
LICENSE_NOTE = (
    "CLUE TNEWS benchmark (xu2020clue): research use per CLUE benchmark repository terms; "
    "verify upstream license before redistribution. Never commit corpus files."
)

TNEWS_CODE_TO_DESC: Dict[str, str] = {
    "100": "news_story",
    "101": "news_culture",
    "102": "news_entertainment",
    "103": "news_sports",
    "104": "news_finance",
    "106": "news_house",
    "107": "news_car",
    "108": "news_edu",
    "109": "news_tech",
    "110": "news_military",
    "112": "news_travel",
    "113": "news_world",
    "114": "news_stock",
    "115": "news_agriculture",
    "116": "news_game",
}

# Conservative mapping: ambiguous short-headline topics explicitly remain None.
TNEWS_MAP_7: Dict[str, Optional[str]] = {
    "news_story": None,
    "news_culture": None,
    "news_entertainment": "Entertainment",
    "news_sports": "Entertainment",
    "news_finance": "News",
    "news_house": None,
    "news_car": None,
    "news_edu": "Learning",
    "news_tech": None,
    "news_military": "News",
    "news_travel": None,
    "news_world": "News",
    "news_stock": None,
    "news_agriculture": None,
    "news_game": "Entertainment",
}


def load_tnews(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load CLUE TNEWS JSONL file(s) from a local path."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"TNEWS input path does not exist: {resolved}")

    if resolved.is_dir():
        files = sorted(
            p for p in resolved.glob("*.json*") if p.is_file() and "labels" not in p.name.lower()
        )
        if not files:
            raise ValueError(f"No TNEWS JSON/JSONL files found under {resolved}")
    else:
        files = [resolved]

    records: List[DatasetRecord] = []
    for path in files:
        split = infer_split_from_name(path.name)
        with path.open("r", encoding="utf-8-sig") as handle:
            for idx, line in enumerate(handle):
                if limit is not None and len(records) >= limit:
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                sentence = str(obj.get("sentence") or "").strip()
                if not sentence:
                    raise ValueError(f"Missing 'sentence' in {path.name} line {idx + 1}")
                raw_code = str(obj.get("label") or "").strip()
                raw_desc = str(obj.get("label_desc") or "").strip()
                if raw_desc:
                    native_label = raw_desc
                elif raw_code in TNEWS_CODE_TO_DESC:
                    native_label = TNEWS_CODE_TO_DESC[raw_code]
                elif raw_code:
                    native_label = raw_code
                else:
                    native_label = "unlabeled"

                mapped = (
                    None
                    if native_label == "unlabeled"
                    else map_label_conservative(native_label, TNEWS_MAP_7)
                )
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{path.stem}:{idx}",
                        lang="zh",
                        title=sentence,
                        text=sentence,
                        native_label=native_label,
                        mapped_7_label=mapped,
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=split,
                        metadata={
                            "label_code": raw_code or None,
                            "keywords": obj.get("keywords") or None,
                        },
                    )
                )
        if limit is not None and len(records) >= limit:
            break

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        max_chars=max_chars,
        label_mapping=TNEWS_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded CLUE TNEWS dataset (no network access).",
        load_fn=load_tnews,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
