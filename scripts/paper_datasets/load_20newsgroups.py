"""Local-path loader for 20 Newsgroups (EN 20-group forum shift, lang1995newsweeder).

Zero network downloads. Reads local ``<newsgroup>/<doc_id>`` directories (directly
or nested under ``20news-bydate-train`` / ``20news-bydate-test``) or a JSONL file.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .common import (
    DEFAULT_MAX_CHARS,
    DatasetRecord,
    build_dataset_manifest,
    build_record,
    infer_split_from_name,
    map_label_conservative,
    print_provenance_notice,
    read_text_with_fallback,
    validate_max_chars,
    write_json,
    write_jsonl,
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


_RFC822_HEADER_NAME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):(?:\s|$)")
_KNOWN_USENET_HEADERS = frozenset({
    "from",
    "subject",
    "newsgroups",
    "date",
    "organization",
    "lines",
    "message-id",
    "path",
    "references",
    "reply-to",
    "sender",
    "keywords",
    "distribution",
    "nntp-posting-host",
    "x-newsreader",
    "x-mailer",
    "xref",
    "followup-to",
    "approved",
    "expires",
    "mime-version",
    "content-type",
    "content-transfer-encoding",
    "in-reply-to",
    "to",
    "cc",
    "originator",
    "posting-front-end",
    "user-agent",
})


def _header_block_stats(lines: Sequence[str]) -> Tuple[bool, int]:
    """Return ``(all_lines_valid_rfc822, known_usenet_header_count)``."""
    if not lines or not _RFC822_HEADER_NAME_RE.match(lines[0]):
        return False, 0
    known_count = 0
    for line in lines:
        if line and line[0] in (" ", "\t"):
            continue
        match = _RFC822_HEADER_NAME_RE.match(line)
        if not match:
            return False, 0
        if match.group(1).lower() in _KNOWN_USENET_HEADERS:
            known_count += 1
    return True, known_count


def _extract_subject(header_lines: Sequence[str]) -> str:
    for line in header_lines:
        if line.lower().startswith("subject:"):
            return line.split(":", 1)[1].strip()
    return ""


def _split_usenet_headers(raw_text: str) -> Tuple[str, str]:
    """Extract Subject header as title and strip RFC-822 header block."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    parts = normalized.split("\n\n", 1)
    if len(parts) == 2:
        header_lines = parts[0].splitlines()
        is_valid, known_count = _header_block_stats(header_lines)
        if is_valid and known_count >= 1:
            return _extract_subject(header_lines), parts[1].strip()
    else:
        non_empty_lines = [ln for ln in normalized.splitlines() if ln.strip()]
        is_valid, known_count = _header_block_stats(non_empty_lines)
        if is_valid and known_count >= 1:
            return _extract_subject(non_empty_lines), ""
        all_lines = normalized.splitlines()
        prefix_end = 0
        for i, line in enumerate(all_lines):
            if i > 0 and line and line[0] in (" ", "\t"):
                prefix_end = i + 1
                continue
            if _RFC822_HEADER_NAME_RE.match(line):
                prefix_end = i + 1
            else:
                break
        if prefix_end > 0:
            is_valid_prefix, prefix_known = _header_block_stats(all_lines[:prefix_end])
            if is_valid_prefix and prefix_known >= 2:
                body = "\n".join(all_lines[prefix_end:]).strip()
                return _extract_subject(all_lines[:prefix_end]), body
    all_lines = normalized.splitlines()
    first_line = all_lines[0].strip() if all_lines else ""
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
            (
                p
                for p in resolved.rglob("*")
                if p.is_file() and p.parent != resolved and p.parent.name.strip() in NEWSGROUPS_MAP_7
            ),
            key=lambda p: p.relative_to(resolved).as_posix(),
        )
        if not doc_files:
            raise ValueError(f"No <newsgroup>/<doc> files found under {resolved}")
        for idx, path in enumerate(doc_files):
            if limit is not None and len(records) >= limit:
                break
            native_label = path.parent.name.strip()
            raw = read_text_with_fallback(path, encodings=("utf-8-sig", "utf-8", "latin-1"))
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
                explicit_title = str(obj.get("title") or "").strip()
                if strip_headers:
                    parsed_title, body = _split_usenet_headers(raw_text)
                    title = explicit_title or parsed_title
                else:
                    title, body = explicit_title, raw_text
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
    parser = argparse.ArgumentParser(
        description="Load locally downloaded 20 Newsgroups dataset (no network access)."
    )
    parser.add_argument(
        "--input-path",
        required=True,
        help="Path to locally downloaded dataset file or directory (never downloaded automatically).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help="Synthetic readability.js truncation cap in characters (default: 1000).",
    )
    parser.add_argument(
        "--no-truncate",
        action="store_true",
        help="Disable synthetic character truncation (keeps max_chars=None).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of records to emit.",
    )
    parser.add_argument(
        "--strip-headers",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Strip RFC-822 Usenet headers when present (default: True).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional destination JSONL path for normalized records.",
    )
    parser.add_argument(
        "--manifest-out",
        default=None,
        help="Optional destination JSON path for deterministic SHA-256 manifest.",
    )
    args = parser.parse_args(argv)

    max_chars: Optional[int] = None if args.no_truncate else validate_max_chars(args.max_chars)
    if args.limit is not None and args.limit < 1:
        raise ValueError(f"--limit must be >= 1, got {args.limit}")

    records, manifest = load_20newsgroups(
        Path(args.input_path),
        max_chars=max_chars,
        limit=args.limit,
        strip_headers=args.strip_headers,
    )
    print_provenance_notice(manifest, stream=sys.stderr)

    if args.out:
        write_jsonl(records, Path(args.out))
    if args.manifest_out:
        write_json(manifest, Path(args.manifest_out))

    print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
