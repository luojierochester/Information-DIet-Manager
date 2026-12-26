"""Pure-stdlib, local-path-only public dataset loaders for paper evaluation.

No loader in this package performs network downloads or modifies repository data.
Downloaded public corpora must remain outside git tracking.
"""
from __future__ import annotations

from .common import (
    CANONICAL_7_LABELS,
    DatasetRecord,
    apply_truncation,
    build_dataset_manifest,
    print_provenance_notice,
    sha256_file,
    truncate_chars,
    write_json,
    write_jsonl,
)

__all__ = [
    "CANONICAL_7_LABELS",
    "DatasetRecord",
    "apply_truncation",
    "build_dataset_manifest",
    "print_provenance_notice",
    "sha256_file",
    "truncate_chars",
    "write_json",
    "write_jsonl",
]
