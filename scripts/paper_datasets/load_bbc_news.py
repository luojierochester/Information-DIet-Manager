"""Local-path loader for BBC News (EN 5-class news classification, greene2006bbc).

Zero network downloads. Reads local ``<category>/*.txt`` folders or a single CSV
file with ``(category, text)`` or ``(ArticleId, Text, Category)`` columns.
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
    read_text_with_fallback,
    run_loader_cli,
)

DATASET_NAME = "bbc_news"
CITATION_KEY = "greene2006bbc"
LICENSE_NOTE = (
    "BBC News dataset (greene2006bbc, UCD Insight Centre): non-commercial research use only; "
    "attribute BBC & Greene/Cunningham (ICML 2006). Never commit corpus files."
)

# Conservative mapping: tech articles blend News, Learning, and Tools, so left None.
BBC_NEWS_MAP_7: Dict[str, Optional[str]] = {
    "business": "News",
    "entertainment": "Entertainment",
    "politics": "News",
    "sport": "Entertainment",
    "tech": None,
}


def load_bbc_news(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load BBC News from local category folders or CSV file."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"BBC News input path does not exist: {resolved}")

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
            native_label = path.parent.name.strip().lower()
            raw = read_text_with_fallback(path, encodings=("utf-8-sig", "utf-8", "latin-1"))
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            title = lines[0] if lines else ""
            # Retain the headline line in ``text`` (matching ag_news/mind_proxy) so text-only consumers keep it.
            body = "\n".join(lines)
            rel_id = path.relative_to(resolved).as_posix()
            records.append(
                build_record(
                    dataset=DATASET_NAME,
                    record_id=f"{DATASET_NAME}:{rel_id}",
                    lang="en",
                    title=title,
                    text=body,
                    native_label=native_label,
                    mapped_7_label=map_label_conservative(native_label, BBC_NEWS_MAP_7),
                    task_type="topic_classification",
                    max_chars=max_chars,
                    split=infer_split_from_name(rel_id),
                    metadata={"source_index": idx},
                )
            )
    elif resolved.suffix.lower() == ".csv":
        with resolved.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError(f"BBC News CSV missing header row: {resolved}")
            lower_fields = {f.lower(): f for f in reader.fieldnames}
            cat_col = lower_fields.get("category") or lower_fields.get("label")
            text_col = lower_fields.get("text") or lower_fields.get("content")
            id_col = lower_fields.get("articleid") or lower_fields.get("id")
            if not cat_col or not text_col:
                raise ValueError(
                    f"BBC News CSV requires category/label and text/content columns; got {reader.fieldnames}"
                )
            for idx, row in enumerate(reader):
                if limit is not None and len(records) >= limit:
                    break
                native_label = str(row.get(cat_col) or "").strip().lower()
                text = str(row.get(text_col) or "").strip()
                if not native_label or not text:
                    raise ValueError(f"Invalid BBC News CSV row at index {idx}")
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                title = lines[0] if lines else ""
                rec_id = str(row.get(id_col) or idx).strip() if id_col else str(idx)
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{rec_id}",
                        lang="en",
                        title=title,
                        text=text,
                        native_label=native_label,
                        mapped_7_label=map_label_conservative(native_label, BBC_NEWS_MAP_7),
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=infer_split_from_name(resolved.name),
                        metadata={"source_index": idx},
                    )
                )
    else:
        raise ValueError(f"Unsupported BBC News input format: {resolved}")

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        max_chars=max_chars,
        label_mapping=BBC_NEWS_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded BBC News dataset (no network access).",
        load_fn=load_bbc_news,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
