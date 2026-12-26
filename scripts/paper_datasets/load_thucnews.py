"""Local-path loader for THUCNews (ZH Chinese news classification, sun2016thuctc).

Zero network downloads. Expects a local directory of ``<category>/*.txt`` files
or a single UTF-8 ``.jsonl`` / ``.tsv`` file with label and text fields.
"""
from __future__ import annotations

import csv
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
    read_text_with_fallback,
    run_loader_cli,
)

DATASET_NAME = "thucnews"
CITATION_KEY = "sun2016thuctc"
LICENSE_NOTE = (
    "THUCNews (THUNLP, Tsinghua University): academic research use only; "
    "verify official terms at http://thuctc.thunlp.org/ before redistribution. Never commit corpus files."
)

# Conservative native -> canonical 7-class mapping.
# Ambiguous/specialized news folders are explicitly left None (unmapped).
THUCNEWS_MAP_7: Dict[str, Optional[str]] = {
    "体育": "Entertainment",
    "娱乐": "Entertainment",
    "游戏": "Entertainment",
    "教育": "Learning",
    "财经": "News",
    "时政": "News",
    "社会": "News",
    "科技": None,
    "股票": None,
    "房产": None,
    "家居": None,
    "时尚": None,
    "星座": None,
    "彩票": None,
}


def load_thucnews(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load THUCNews from a local directory or JSONL/TSV file."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"THUCNews input path does not exist: {resolved}")

    records: List[DatasetRecord] = []

    if resolved.is_dir():
        txt_files = sorted(
            (p for p in resolved.rglob("*.txt") if p.is_file() and p.parent != resolved),
            key=lambda p: p.relative_to(resolved).as_posix(),
        )
        if not txt_files:
            raise ValueError(f"No <category>/*.txt files found under {resolved}")
        for idx, path in enumerate(txt_files):
            if limit is not None and len(records) >= limit:
                break
            native_label = path.parent.name
            raw = read_text_with_fallback(path)
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            title = lines[0] if lines else ""
            body = "\n".join(lines[1:]) if len(lines) > 1 else raw.strip()
            split = infer_split_from_name(str(path.relative_to(resolved)))
            rel_id = path.relative_to(resolved).as_posix()
            records.append(
                build_record(
                    dataset=DATASET_NAME,
                    record_id=f"{DATASET_NAME}:{rel_id}",
                    lang="zh",
                    title=title,
                    text=body,
                    native_label=native_label,
                    mapped_7_label=map_label_conservative(native_label, THUCNEWS_MAP_7),
                    task_type="topic_classification",
                    max_chars=max_chars,
                    split=split,
                    metadata={"source_index": idx},
                )
            )
    elif resolved.suffix.lower() in {".jsonl", ".json"}:
        with resolved.open("r", encoding="utf-8-sig") as handle:
            for idx, line in enumerate(handle):
                if limit is not None and len(records) >= limit:
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                native_label = str(obj.get("label") or obj.get("category") or "").strip()
                title = str(obj.get("title") or "").strip()
                text = str(obj.get("text") or obj.get("content") or title).strip()
                if not native_label or not text:
                    raise ValueError(f"Invalid THUCNews JSONL row at line {idx + 1}")
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=str(obj.get("id") or f"{DATASET_NAME}:{idx}"),
                        lang="zh",
                        title=title,
                        text=text,
                        native_label=native_label,
                        mapped_7_label=map_label_conservative(native_label, THUCNEWS_MAP_7),
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=infer_split_from_name(resolved.name),
                        metadata={"source_index": idx},
                    )
                )
    elif resolved.suffix.lower() == ".tsv":
        with resolved.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
            for idx, row in enumerate(reader):
                if limit is not None and len(records) >= limit:
                    break
                if len(row) < 2:
                    continue
                if idx == 0 and row[0].lower() in {"label", "category"}:
                    continue
                native_label = row[0].strip()
                text = row[1].strip()
                if not native_label or not text:
                    continue
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                title = lines[0] if lines else ""
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{idx}",
                        lang="zh",
                        title=title,
                        text=text,
                        native_label=native_label,
                        mapped_7_label=map_label_conservative(native_label, THUCNEWS_MAP_7),
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=infer_split_from_name(resolved.name),
                        metadata={"source_index": idx},
                    )
                )
    else:
        raise ValueError(f"Unsupported THUCNews input format: {resolved}")

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        max_chars=max_chars,
        label_mapping=THUCNEWS_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded THUCNews dataset (no network access).",
        load_fn=load_thucnews,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
