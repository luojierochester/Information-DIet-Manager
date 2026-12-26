"""Local-path loader for AG News (EN 4-class topic classification, zhang2015agnews).

Zero network downloads. Reads local ``train.csv`` / ``test.csv`` or a single CSV
with columns ``class_index,title,description`` (header optional).
"""
from __future__ import annotations

import csv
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

DATASET_NAME = "ag_news"
CITATION_KEY = "zhang2015agnews"
LICENSE_NOTE = (
    "AG News (zhang2015agnews; originally AG's corpus of news articles): "
    "non-commercial research use only; verify original source terms. Never commit corpus files."
)

AG_NEWS_CODE_TO_LABEL: Dict[str, str] = {
    "1": "World",
    "2": "Sports",
    "3": "Business",
    "4": "Sci/Tech",
}

# Conservative mapping: Sci/Tech blends News, Learning, and Tools, so left None.
AG_NEWS_MAP_7: Dict[str, Optional[str]] = {
    "World": "News",
    "Sports": "Entertainment",
    "Business": "News",
    "Sci/Tech": None,
}
_AG_NEWS_RECOGNIZED_LABELS: Dict[str, str] = {
    label.lower(): label for label in AG_NEWS_MAP_7
}


def load_ag_news(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load AG News CSV file(s) from a local path."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"AG News input path does not exist: {resolved}")

    if resolved.is_dir():
        files = sorted(p for p in resolved.glob("*.csv") if p.is_file())
        if not files:
            raise ValueError(f"No CSV files found under {resolved}")
    else:
        files = [resolved]

    records: List[DatasetRecord] = []
    for path in files:
        split = infer_split_from_name(path.name)
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            for idx, row in enumerate(reader):
                if limit is not None and len(records) >= limit:
                    break
                if len(row) < 3:
                    continue
                first = row[0].strip()
                if idx == 0 and first.lower() in {"class index", "class_index", "label"}:
                    continue
                if first == "0":
                    raise ValueError(
                        f"Detected 0-indexed AG News class label '0' at {path.name}:{idx + 1}; "
                        "expected 1-indexed codes 1-4 (1=World, 2=Sports, 3=Business, 4=Sci/Tech) or label names."
                    )
                if first in AG_NEWS_CODE_TO_LABEL:
                    native_label = AG_NEWS_CODE_TO_LABEL[first]
                elif first.lower() in _AG_NEWS_RECOGNIZED_LABELS:
                    native_label = _AG_NEWS_RECOGNIZED_LABELS[first.lower()]
                else:
                    raise ValueError(
                        f"Unrecognized AG News class label {first!r} at {path.name}:{idx + 1}; "
                        f"expected one of {sorted(AG_NEWS_CODE_TO_LABEL)} or {sorted(AG_NEWS_MAP_7)}."
                    )
                title = row[1].strip()
                desc = row[2].strip()
                combined_text = f"{title}\n{desc}".strip() if desc else title
                if not native_label or not combined_text:
                    raise ValueError(f"Invalid AG News row at {path.name}:{idx + 1}")
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{path.stem}:{idx}",
                        lang="en",
                        title=title,
                        text=combined_text,
                        native_label=native_label,
                        mapped_7_label=map_label_conservative(native_label, AG_NEWS_MAP_7),
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=split,
                        metadata={"class_index": first},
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
        label_mapping=AG_NEWS_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded AG News dataset (no network access).",
        load_fn=load_ag_news,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
