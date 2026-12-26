"""Local-path loader for ChnSentiCorp (ZH binary sentiment, tan2008chnsenticorp).

Zero network downloads. Sentiment polarity is orthogonal to IDM's 7-class topic
taxonomy, so ``mapped_7_label`` is explicitly ``None`` for every record.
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
    read_text_with_fallback,
    run_loader_cli,
)

DATASET_NAME = "chnsenticorp"
CITATION_KEY = "tan2008chnsenticorp"
LICENSE_NOTE = (
    "ChnSentiCorp (tan2008chnsenticorp): academic research use only; "
    "verify distribution terms of the local copy. Never commit corpus files."
)

SENTIMENT_LABEL_MAP: Dict[str, str] = {
    "0": "Negative",
    "1": "Positive",
    "neg": "Negative",
    "pos": "Positive",
    "negative": "Negative",
    "positive": "Positive",
}

# Explicitly unmapped: sentiment polarity != topic category.
CHNSENTICORP_MAP_7: Dict[str, Optional[str]] = {
    "Negative": None,
    "Positive": None,
}


def _normalize_sentiment(raw: str) -> str:
    key = raw.strip().lower()
    if key not in SENTIMENT_LABEL_MAP:
        raise ValueError(f"Unrecognized ChnSentiCorp sentiment label: {raw!r}")
    return SENTIMENT_LABEL_MAP[key]


def _parse_delimited_file(
    path: Path,
    *,
    delimiter: str,
    max_chars: Optional[int],
    remaining: Optional[int],
) -> List[DatasetRecord]:
    split = infer_split_from_name(path.name)
    out: List[DatasetRecord] = []
    quoting = csv.QUOTE_NONE if delimiter == "\t" else csv.QUOTE_MINIMAL
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter, quoting=quoting)
        for idx, row in enumerate(reader):
            if remaining is not None and len(out) >= remaining:
                break
            if len(row) < 2:
                continue
            first = row[0].strip().lower()
            second = row[1].strip().lower()
            if idx == 0 and (first in {"label", "qid", "id"} or second in {"label", "text_a", "review"}):
                continue
            if len(row) >= 3 and second in SENTIMENT_LABEL_MAP:
                rec_id = row[0].strip()
                native_label = _normalize_sentiment(row[1])
                text = row[2].strip()
            else:
                rec_id = f"{path.stem}:{idx}"
                native_label = _normalize_sentiment(row[0])
                text = row[1].strip()
            if not text:
                raise ValueError(f"Empty review text in {path.name} row {idx + 1}")
            out.append(
                build_record(
                    dataset=DATASET_NAME,
                    record_id=f"{DATASET_NAME}:{rec_id}",
                    lang="zh",
                    title="",
                    text=text,
                    native_label=native_label,
                    mapped_7_label=None,
                    task_type="sentiment",
                    max_chars=max_chars,
                    split=split,
                    metadata={"source_index": idx, "taxonomy_orthogonal": True},
                )
            )
    return out


def load_chnsenticorp(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load ChnSentiCorp from local TSV/CSV file(s) or ``pos/`` + ``neg/`` directories."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"ChnSentiCorp input path does not exist: {resolved}")

    records: List[DatasetRecord] = []

    if resolved.is_file():
        delim = "\t" if resolved.suffix.lower() == ".tsv" else ","
        records = _parse_delimited_file(resolved, delimiter=delim, max_chars=max_chars, remaining=limit)
    elif resolved.is_dir():
        table_files = sorted(
            p for p in resolved.glob("*") if p.is_file() and p.suffix.lower() in {".tsv", ".csv"}
        )
        if table_files:
            for path in table_files:
                rem = None if limit is None else max(0, limit - len(records))
                if rem == 0:
                    break
                delim = "\t" if path.suffix.lower() == ".tsv" else ","
                records.extend(
                    _parse_delimited_file(path, delimiter=delim, max_chars=max_chars, remaining=rem)
                )
        else:
            txt_files = sorted(
                (p for p in resolved.rglob("*.txt") if p.is_file() and p.parent != resolved),
                key=lambda p: p.relative_to(resolved).as_posix(),
            )
            if not txt_files:
                raise ValueError(f"No TSV/CSV or pos/neg *.txt files found under {resolved}")
            for idx, path in enumerate(txt_files):
                if limit is not None and len(records) >= limit:
                    break
                native_label = _normalize_sentiment(path.parent.name)
                text = read_text_with_fallback(path).strip()
                if not text:
                    continue
                rel_id = path.relative_to(resolved).as_posix()
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=f"{DATASET_NAME}:{rel_id}",
                        lang="zh",
                        title="",
                        text=text,
                        native_label=native_label,
                        mapped_7_label=None,
                        task_type="sentiment",
                        max_chars=max_chars,
                        split=infer_split_from_name(rel_id),
                        metadata={"source_index": idx, "taxonomy_orthogonal": True},
                    )
                )
    else:
        raise ValueError(f"Unsupported ChnSentiCorp input path: {resolved}")

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        max_chars=max_chars,
        label_mapping=CHNSENTICORP_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded ChnSentiCorp dataset (no network access).",
        load_fn=load_chnsenticorp,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
