"""Shared utilities for pure-stdlib, local-path-only paper dataset loaders.

Design invariants:
1. Zero network access — every loader strictly reads local files via ``--input-path``.
2. Dual-label transparency — every record emits both ``native_label`` and optional
   ``mapped_7_label`` (explicitly ``None`` when unmapped; never invent categories).
3. Missing-data honesty — absent behavioral/proxy signals stay ``None`` (never ``0``).
4. Synthetic truncation labeling — ``truncate_chars(text, max_chars=1000)`` mimics
   ``readability.js`` length capping and is flagged separately from real DOM failures.
5. Deterministic SHA-256 manifests — exclude wall-clock timestamps so identical
   local inputs produce identical ``manifest_sha256`` digests.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

CANONICAL_7_LABELS: Tuple[str, ...] = (
    "Entertainment",
    "Learning",
    "News",
    "Other",
    "Shopping",
    "Social",
    "Tools",
)
CANONICAL_7_LABEL_SET = frozenset(CANONICAL_7_LABELS)

DEFAULT_MAX_CHARS = 1000
DEFAULT_MAX_TITLE_CHARS = 300
_HASH_CHUNK_BYTES = 1024 * 1024
_WHITESPACE_RE = re.compile(r"\s+")
_LONE_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_SPLIT_TOKEN_RE = re.compile(
    r"(?:^|[^a-z0-9])(train|dev|val|valid|validation|test)(?:$|[^a-z0-9])"
)


def _sanitize_and_collapse_whitespace(value: str) -> str:
    """Strip NUL bytes and lone UTF-16 surrogates, then collapse whitespace runs."""
    if not isinstance(value, str):
        raise ValueError(f"text must be a str, got {type(value).__name__}")
    cleaned = value.replace("\x00", "")
    cleaned = _LONE_SURROGATE_RE.sub("", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def validate_max_chars(max_chars: Optional[int]) -> Optional[int]:
    """Validate optional positive integer character cap (rejects booleans)."""
    if max_chars is None:
        return None
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError(f"max_chars must be an int >= 1 (or None), got {max_chars!r}")
    return max_chars


def truncate_chars(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Truncate ``text`` to at most ``max_chars`` characters (simulates readability.js cap)."""
    if not isinstance(text, str):
        raise ValueError(f"text must be a str, got {type(text).__name__}")
    cap = validate_max_chars(max_chars)
    assert cap is not None
    if len(text) <= cap:
        return text
    return text[:cap]


def apply_truncation(text: str, max_chars: Optional[int] = DEFAULT_MAX_CHARS) -> Tuple[str, bool]:
    """Return ``(possibly_truncated_text, was_truncated)``."""
    if not isinstance(text, str):
        raise ValueError(f"text must be a str, got {type(text).__name__}")
    cap = validate_max_chars(max_chars)
    if cap is None or len(text) <= cap:
        return text, False
    return text[:cap], True


def sha256_file(path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 digest for a local regular file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def collect_source_files(input_path: Path) -> List[Path]:
    """Resolve ``input_path`` to a deterministically sorted list of regular files."""
    resolved = input_path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Input path does not exist: {resolved}")
    if resolved.is_file():
        return [resolved]
    if resolved.is_dir():
        files: List[Path] = []
        for p in resolved.rglob("*"):
            if p.is_symlink():
                raise ValueError(f"Refusing symlink inside input directory: {p}")
            if hasattr(p, "is_junction") and p.is_junction():
                raise ValueError(f"Refusing junction inside input directory: {p}")
            target = p.resolve()
            if not target.is_relative_to(resolved):
                raise ValueError(f"Refusing path escaping input directory: {p}")
            if target.is_file():
                files.append(p)
        files.sort(key=lambda p: p.relative_to(resolved).as_posix())
        if not files:
            raise ValueError(f"Input directory contains no files: {resolved}")
        return files
    raise ValueError(f"Input path must be a regular file or directory: {resolved}")


@dataclass(frozen=True)
class DatasetRecord:
    """Normalized record emitted by every loader in ``scripts/paper_datasets/``."""

    dataset: str
    record_id: str
    lang: str
    title: str
    text: str
    truncated_text: str
    truncated: bool
    max_chars: Optional[int]
    native_label: str
    mapped_7_label: Optional[str]
    task_type: str
    split: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mapped_7_label is not None and self.mapped_7_label not in CANONICAL_7_LABEL_SET:
            raise ValueError(
                f"mapped_7_label must be None or one of {CANONICAL_7_LABELS}, "
                f"got {self.mapped_7_label!r}"
            )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "dataset": self.dataset,
            "record_id": self.record_id,
            "lang": self.lang,
            "title": self.title,
            "text": self.text,
            "truncated_text": self.truncated_text,
            "truncated": self.truncated,
            "max_chars": self.max_chars,
            "native_label": self.native_label,
            "mapped_7_label": self.mapped_7_label,
            "task_type": self.task_type,
            "split": self.split,
            "metadata": self.metadata,
        }


def build_record(
    *,
    dataset: str,
    record_id: str,
    lang: str,
    title: str,
    text: str,
    native_label: str,
    mapped_7_label: Optional[str],
    task_type: str,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    split: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
) -> DatasetRecord:
    """Construct a validated ``DatasetRecord`` with readability-style truncation."""
    cap = validate_max_chars(max_chars)
    clean_title = _sanitize_and_collapse_whitespace(title)
    if cap is not None and len(clean_title) > DEFAULT_MAX_TITLE_CHARS:
        clean_title = clean_title[:DEFAULT_MAX_TITLE_CHARS]
    clean_text = _sanitize_and_collapse_whitespace(text)
    truncated_text, was_truncated = apply_truncation(clean_text, cap)
    meta = dict(metadata) if metadata is not None else {}
    meta.setdefault("synthetic_truncation", cap is not None)
    return DatasetRecord(
        dataset=dataset,
        record_id=record_id,
        lang=lang,
        title=clean_title,
        text=clean_text,
        truncated_text=truncated_text,
        truncated=was_truncated,
        max_chars=cap,
        native_label=native_label,
        mapped_7_label=mapped_7_label,
        task_type=task_type,
        split=split,
        metadata=meta,
    )


def map_label_conservative(
    native_label: str,
    mapping: Mapping[str, Optional[str]],
) -> Optional[str]:
    """Look up ``native_label`` in ``mapping``; return ``None`` if absent or unmapped."""
    mapped = mapping.get(native_label)
    if mapped is not None and mapped not in CANONICAL_7_LABEL_SET:
        raise ValueError(f"Invalid canonical 7-class mapping target: {mapped!r}")
    return mapped


def build_dataset_manifest(
    dataset: str,
    input_path: Path,
    records: Sequence[DatasetRecord],
    *,
    license_note: str,
    citation_key: str,
    proxy_warning: Optional[str] = None,
    max_chars: Optional[int] = DEFAULT_MAX_CHARS,
    label_mapping: Optional[Mapping[str, Optional[str]]] = None,
) -> Dict[str, Any]:
    """Build a deterministic SHA-256 provenance manifest for loaded records."""
    resolved = input_path.expanduser().resolve()
    files = collect_source_files(resolved)
    base_dir = resolved if resolved.is_dir() else resolved.parent

    file_entries: List[Dict[str, Any]] = []
    for path in files:
        if path.is_symlink() or not path.resolve().is_relative_to(base_dir):
            raise ValueError(f"Refusing symlink or escaping path in manifest: {path}")
        rel_name = path.relative_to(base_dir).as_posix()
        file_entries.append(
            {
                "relative_path": rel_name,
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )

    native_counts = Counter(r.native_label for r in records)
    mapped_counts = Counter(
        r.mapped_7_label if r.mapped_7_label is not None else "__unmapped__" for r in records
    )
    truncated_count = sum(1 for r in records if r.truncated)

    normalized_mapping: Optional[Dict[str, Optional[str]]] = None
    if label_mapping is not None:
        normalized_mapping = {k: label_mapping[k] for k in sorted(label_mapping)}

    core_payload = {
        "schema_version": "1.0",
        "dataset": dataset,
        "citation_key": citation_key,
        "license_note": license_note,
        "proxy_warning": proxy_warning,
        "source_kind": "directory" if resolved.is_dir() else "file",
        "files": file_entries,
        "record_count": len(records),
        "truncated_count": truncated_count,
        "max_chars": validate_max_chars(max_chars),
        "native_label_counts": dict(sorted(native_counts.items())),
        "mapped_7_label_counts": dict(sorted(mapped_counts.items())),
        "label_mapping": normalized_mapping,
        "no_network_download": True,
    }
    canonical_bytes = json.dumps(
        core_payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    manifest_sha256 = hashlib.sha256(canonical_bytes).hexdigest()

    return {
        **core_payload,
        "manifest_sha256": manifest_sha256,
    }


def print_provenance_notice(manifest: Mapping[str, Any], *, stream: Any = None) -> None:
    """Print license metadata, SHA-256 summary, and any proxy warning."""
    target = sys.stderr if stream is None else stream
    print(
        f"[paper_datasets:{manifest['dataset']}] citation={manifest['citation_key']} "
        f"records={manifest['record_count']} truncated={manifest['truncated_count']} "
        f"manifest_sha256={manifest['manifest_sha256']}",
        file=target,
    )
    print(
        f"[paper_datasets:{manifest['dataset']}] LICENSE: {manifest['license_note']}",
        file=target,
    )
    proxy_warning = manifest.get("proxy_warning")
    if proxy_warning:
        print(
            f"[paper_datasets:{manifest['dataset']}] PROXY WARNING: {proxy_warning}",
            file=target,
        )


def write_jsonl(records: Sequence[DatasetRecord], out_path: Path) -> None:
    """Write ``records`` deterministically to UTF-8 JSONL."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(
                json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
            )


def write_json(data: Mapping[str, Any], out_path: Path) -> None:
    """Write ``data`` deterministically to UTF-8 JSON."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")


def infer_split_from_name(name: str) -> Optional[str]:
    """Infer standard split label from filename stem/parent without guessing."""
    match = _SPLIT_TOKEN_RE.search(name.lower())
    if not match:
        return None
    token = match.group(1)
    return "dev" if token in ("val", "valid", "validation") else token


def read_text_with_fallback(path: Path, encodings: Sequence[str] = ("utf-8-sig", "utf-8", "gb18030", "latin-1")) -> str:
    """Read a local text file trying common encodings strictly in order."""
    last_err: Optional[UnicodeDecodeError] = None
    for enc in encodings:
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError as exc:
            last_err = exc
    assert last_err is not None
    raise last_err


def run_loader_cli(
    *,
    dataset_name: str,
    description: str,
    load_fn: Callable[..., Tuple[List[DatasetRecord], Dict[str, Any]]],
    argv: Optional[Sequence[str]] = None,
) -> int:
    """Standard CLI entrypoint shared by every dataset loader."""
    parser = argparse.ArgumentParser(description=description)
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

    records, manifest = load_fn(
        Path(args.input_path),
        max_chars=max_chars,
        limit=args.limit,
    )
    print_provenance_notice(manifest, stream=sys.stderr)

    if args.out:
        write_jsonl(records, Path(args.out))
    if args.manifest_out:
        write_json(manifest, Path(args.manifest_out))

    print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
    return 0
