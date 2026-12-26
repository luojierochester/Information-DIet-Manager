"""Local-path loader for 20 Newsgroups (EN 20-group forum shift, lang1995newsweeder).

Zero network downloads. Reads local ``<newsgroup>/<doc_id>`` directories (directly
or nested under ``20news-bydate-train`` / ``20news-bydate-test``) or a JSONL file.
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
    read_text_with_fallback,
    run_loader_cli,
)

DATASET_NAME = "20newsgroups"
CITATION_KEY = "lang1995newsweeder"
LICENSE_NOTE = (
    "20 Newsgroups (lang1995newsweeder; Usenet archive via UCI/qwone): "
    "research use only; strip PII headers when publishing derivatives. Never commit corpus files."
)

# Conservative mapping across all 20 Usenet groups.
# Discussion/forum groups blend Social, Tools, Learning, and News, so most remain None.
NEWSGROUPS_MAP_7: Dict[str, Optional[str]] = {
    "alt.atheism": None,
    "comp.graphics": None,
    "comp.os.ms-windows.misc": None,
    "comp.sys.ibm.pc.hardware": None,
    "comp.sys.mac.hardware": None,
    "comp.windows.x": None,
    "misc.forsale": "Shopping",
    "rec.autos": None,
    "rec.motorcycles": None,
    "rec.sport.baseball": "Entertainment",
    "rec.sport.hockey": "Entertainment",
    "sci.crypt": None,
    "sci.electronics": None,
    "sci.med": None,
    "sci.space": None,
    "soc.religion.christian": None,
    "talk.politics.guns": None,
    "talk.politics.mideast": None,
    "talk.politics.misc": None,
    "talk.religion.misc": None,
}


def _split_usenet_headers(raw_text: str) -> Tuple[str, str]:
    """Extract Subject header as title and strip RFC-822 header block up to first blank line."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    subject = ""
    parts = normalized.split("\n\n", 1)
    header_lines = parts[0].splitlines() if len(parts) == 2 else []
    if len(parts) == 2 and header_lines and ":" in header_lines[0]:
        header_block, body = parts
        for line in header_lines:
            if line.lower().startswith("subject:"):
                subject = line.split(":", 1)[1].strip()
                break
        return subject, body.strip()
    first_line = normalized.splitlines()[0].strip() if normalized.splitlines() else ""
    return first_line, normalized.strip()


def load_20newsgroups(
    input_path: Path,
    *,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    limit: Optional[int] = None,
    strip_headers: bool = True,
) -> Tuple[List[DatasetRecord], Dict[str, Any]]:
    """Load 20 Newsgroups from a local directory tree or JSONL file."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"20 Newsgroups input path does not exist: {resolved}")

    records: List[DatasetRecord] = []

    if resolved.is_dir():
        doc_files = sorted(
            (p for p in resolved.rglob("*") if p.is_file() and p.parent != resolved),
            key=lambda p: p.relative_to(resolved).as_posix(),
        )
        if not doc_files:
            raise ValueError(f"No <newsgroup>/<doc> files found under {resolved}")
        for idx, path in enumerate(doc_files):
            if limit is not None and len(records) >= limit:
                break
            native_label = path.parent.name.strip()
            raw = read_text_with_fallback(path, encodings=("latin-1", "utf-8", "utf-8-sig"))
            if strip_headers:
                title, body = _split_usenet_headers(raw)
            else:
                lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                title = lines[0] if lines else ""
                body = raw.strip()
            rel_id = path.relative_to(resolved).as_posix()
            records.append(
                build_record(
                    dataset=DATASET_NAME,
                    record_id=f"{DATASET_NAME}:{rel_id}",
                    lang="en",
                    title=title,
                    text=body,
                    native_label=native_label,
                    mapped_7_label=map_label_conservative(native_label, NEWSGROUPS_MAP_7),
                    task_type="topic_classification",
                    max_chars=max_chars,
                    split=infer_split_from_name(rel_id),
                    metadata={"headers_stripped": strip_headers, "source_index": idx},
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
                native_label = str(obj.get("newsgroup") or obj.get("label") or "").strip()
                raw_text = str(obj.get("text") or "").strip()
                if not native_label or not raw_text:
                    raise ValueError(f"Invalid 20 Newsgroups JSONL row at line {idx + 1}")
                if strip_headers:
                    title, body = _split_usenet_headers(raw_text)
                else:
                    title, body = str(obj.get("title") or "").strip(), raw_text
                if obj.get("title"):
                    title = str(obj["title"]).strip()
                records.append(
                    build_record(
                        dataset=DATASET_NAME,
                        record_id=str(obj.get("id") or f"{DATASET_NAME}:{idx}"),
                        lang="en",
                        title=title,
                        text=body,
                        native_label=native_label,
                        mapped_7_label=map_label_conservative(native_label, NEWSGROUPS_MAP_7),
                        task_type="topic_classification",
                        max_chars=max_chars,
                        split=infer_split_from_name(resolved.name),
                        metadata={"headers_stripped": strip_headers, "source_index": idx},
                    )
                )
    else:
        raise ValueError(f"Unsupported 20 Newsgroups input format: {resolved}")

    manifest = build_dataset_manifest(
        DATASET_NAME,
        resolved,
        records,
        license_note=LICENSE_NOTE,
        citation_key=CITATION_KEY,
        max_chars=max_chars,
        label_mapping=NEWSGROUPS_MAP_7,
    )
    return records, manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_loader_cli(
        dataset_name=DATASET_NAME,
        description="Load locally downloaded 20 Newsgroups dataset (no network access).",
        load_fn=load_20newsgroups,
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
