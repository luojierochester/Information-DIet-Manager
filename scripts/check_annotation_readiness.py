"""Pre-annotation Go/No-Go readiness gate CLI (pure stdlib).

Validates frozen ``gold.jsonl``, zero-leakage ``splits.json``, and
``iaa_summary.json`` before committing compute or drafting empirical tables.

Exit codes:
  - ``0``: ready (zero blockers)
  - ``1``: blocked (one or more gate blockers)
  - ``2``: missing/unreadable/corrupt input or invalid CLI arguments

Always emits a structured JSON report on stdout (``ready``, ``blockers``,
``warnings``, ``stats``).
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.paper_annotation_tools import (  # noqa: E402
    CATEGORIES,
    EXTRACTION_STATUS_SET,
    SENTIMENT_LOOKUP,
    canonicalize_url,
    compute_content_hash,
    extract_registrable_domain,
)

DEFAULT_MAX_CHARS = 1000
DEFAULT_MIN_KAPPA = 0.75
DEFAULT_MIN_ITEMS = 100
DEFAULT_MIN_CLASS_COUNT = 5
REQUIRED_LANGS: Tuple[str, ...] = ("zh", "en")


class _InputError(ValueError):
    """Raised on missing, unreadable, or syntactically corrupt gate inputs."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_finite_real(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant not allowed: {token!r}")


def _read_jsonl_strict(path: Path, label: str) -> List[Dict[str, Any]]:
    if not path.is_file():
        raise _InputError(f"Missing {label} file: {path}")
    records: List[Dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise _InputError(f"Cannot read {label} file {path}: {exc}") from exc
    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            raise _InputError(f"Corrupt JSON in {label} at {path}:{line_no}: {exc}") from exc
        if not isinstance(obj, dict):
            raise _InputError(f"Expected JSON object in {label} at {path}:{line_no}")
        records.append(obj)
    return records


def _read_json_object_strict(path: Path, label: str) -> Dict[str, Any]:
    if not path.is_file():
        raise _InputError(f"Missing {label} file: {path}")
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise _InputError(f"Cannot read {label} file {path}: {exc}") from exc
    try:
        obj = json.loads(raw, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise _InputError(f"Corrupt JSON in {label} at {path}: {exc}") from exc
    if not isinstance(obj, dict):
        raise _InputError(f"Expected top-level JSON object in {label} at {path}")
    return obj


def _record_canonical_url(rec: Mapping[str, Any]) -> str:
    raw_url = rec.get("url")
    if isinstance(raw_url, str) and raw_url.strip():
        return canonicalize_url(raw_url.strip())
    return ""


def _record_url_key(rec: Mapping[str, Any]) -> str:
    canon = _record_canonical_url(rec)
    if canon:
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()
    existing = rec.get("canonical_url_hash") or rec.get("url_hash")
    if isinstance(existing, str) and existing.strip():
        return existing.strip().lower()
    return ""


def _record_content_key(rec: Mapping[str, Any]) -> str:
    return compute_content_hash(dict(rec))


def _record_domain_key(rec: Mapping[str, Any]) -> str:
    explicit = rec.get("domain_group")
    if isinstance(explicit, str) and explicit.strip():
        return extract_registrable_domain(explicit.strip())
    return extract_registrable_domain(rec.get("url") if isinstance(rec.get("url"), str) else None)


def _check_gold(
    gold_records: Sequence[Mapping[str, Any]],
    *,
    gold_sha256: str,
    min_items: int,
    max_chars: int,
    blockers: List[str],
    warnings: List[str],
    stats: Dict[str, Any],
) -> Tuple[Dict[str, Mapping[str, Any]], Counter[str]]:
    category_set = frozenset(CATEGORIES)
    gold_by_uid: Dict[str, Mapping[str, Any]] = {}
    uid_counts: Counter[str] = Counter()
    url_to_uids: Dict[str, List[str]] = defaultdict(list)

    cat_counts: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    sentiment_counts: Counter[str] = Counter()

    missing_uid_rows = 0
    invalid_cat_samples: List[str] = []
    invalid_status_samples: List[str] = []
    invalid_sentiment_samples: List[str] = []
    empty_text_uids: List[str] = []
    over_cap_uids: List[str] = []
    missing_lang_uids: List[str] = []

    total = len(gold_records)
    if total == 0:
        blockers.append("gold.jsonl is empty (0 records).")
    elif total < min_items:
        blockers.append(f"gold.jsonl item count {total} is below --min-items={min_items}.")

    for idx, rec in enumerate(gold_records, start=1):
        raw_uid = rec.get("doc_uid")
        if not isinstance(raw_uid, str) or not raw_uid.strip():
            missing_uid_rows += 1
            uid = f"<row_{idx}>"
        else:
            uid = raw_uid.strip()
            uid_counts[uid] += 1
            if uid not in gold_by_uid:
                gold_by_uid[uid] = rec

        cat = rec.get("category")
        if not isinstance(cat, str) or cat not in category_set:
            if len(invalid_cat_samples) < 5:
                invalid_cat_samples.append(f"{uid}:{cat!r}")
        else:
            cat_counts[cat] += 1

        lang_raw = rec.get("lang")
        if not isinstance(lang_raw, str) or not lang_raw.strip():
            missing_lang_uids.append(uid)
            lang_counts["unknown"] += 1
        else:
            lang_counts[lang_raw.strip().lower()] += 1

        st_raw = rec.get("extraction_status")
        if st_raw is None or (isinstance(st_raw, str) and not st_raw.strip()):
            status_counts["unspecified"] += 1
        elif isinstance(st_raw, str) and st_raw.strip().lower() in EXTRACTION_STATUS_SET:
            status_counts[st_raw.strip().lower()] += 1
        else:
            if len(invalid_status_samples) < 5:
                invalid_status_samples.append(f"{uid}:{st_raw!r}")

        sent_raw = rec.get("sentiment")
        if sent_raw is None or (isinstance(sent_raw, str) and not sent_raw.strip()):
            sentiment_counts["unspecified"] += 1
        elif isinstance(sent_raw, str) and (canon_sent := SENTIMENT_LOOKUP.get(sent_raw.strip().lower())) is not None:
            sentiment_counts[canon_sent] += 1
        else:
            if len(invalid_sentiment_samples) < 5:
                invalid_sentiment_samples.append(f"{uid}:{sent_raw!r}")

        text_raw = rec.get("text")
        if not isinstance(text_raw, str) or not text_raw.strip():
            empty_text_uids.append(uid)
        elif len(text_raw) > max_chars:
            over_cap_uids.append(f"{uid}({len(text_raw)})")

        ukey = _record_url_key(rec)
        if ukey:
            url_to_uids[ukey].append(uid)

    dup_uids = sorted(u for u, c in uid_counts.items() if c > 1)
    dup_url_groups = {k: v for k, v in url_to_uids.items() if len(v) > 1}
    dup_url_excess = sum(len(v) - 1 for v in dup_url_groups.values())

    if missing_uid_rows:
        blockers.append(f"gold.jsonl has {missing_uid_rows} record(s) missing valid doc_uid.")
    if dup_uids:
        blockers.append(
            f"gold.jsonl contains {len(dup_uids)} duplicate doc_uid(s) (e.g. {', '.join(dup_uids[:5])})."
        )
    if invalid_cat_samples:
        blockers.append(
            f"gold.jsonl contains invalid canonical category label(s): {', '.join(invalid_cat_samples)}."
        )
    if invalid_status_samples:
        blockers.append(
            f"gold.jsonl contains invalid extraction_status value(s): {', '.join(invalid_status_samples)}."
        )
    if invalid_sentiment_samples:
        blockers.append(
            f"gold.jsonl contains invalid sentiment value(s): {', '.join(invalid_sentiment_samples)}."
        )
    if empty_text_uids:
        blockers.append(
            f"gold.jsonl has {len(empty_text_uids)} record(s) with empty/missing text "
            f"(e.g. {', '.join(empty_text_uids[:5])})."
        )
    if over_cap_uids:
        blockers.append(
            f"gold.jsonl has {len(over_cap_uids)} record(s) exceeding max_chars={max_chars} "
            f"(e.g. {', '.join(over_cap_uids[:5])})."
        )

    missing_required_langs = [lg for lg in REQUIRED_LANGS if lang_counts.get(lg, 0) == 0]
    if missing_required_langs:
        blockers.append(
            f"gold.jsonl lacks bilingual coverage; missing language(s): {', '.join(missing_required_langs)}."
        )
    if missing_lang_uids:
        warnings.append(
            f"gold.jsonl has {len(missing_lang_uids)} record(s) with missing lang label "
            f"(e.g. {', '.join(missing_lang_uids[:5])})."
        )
    if total > 0 and status_counts.get("unspecified", 0) == total:
        warnings.append(
            "extraction_status is unspecified for all gold records; degraded-capture slice analysis will be unavailable."
        )
    if dup_url_groups:
        sample_group = next(iter(dup_url_groups.values()))
        warnings.append(
            f"gold.jsonl contains {len(dup_url_groups)} duplicated canonical URL group(s) "
            f"({dup_url_excess} extra row(s), e.g. {', '.join(sample_group[:4])}); verify they stay in the same split."
        )

    stats.update(
        {
            "gold_sha256": gold_sha256,
            "total_items": total,
            "lang_counts": dict(sorted(lang_counts.items())),
            "extraction_status_counts": dict(sorted(status_counts.items())),
            "sentiment_counts": dict(sorted(sentiment_counts.items())),
            "duplicate_uid_count": len(dup_uids),
            "duplicate_url_group_count": len(dup_url_groups),
            "duplicate_url_count": dup_url_excess,
            "empty_text_count": len(empty_text_uids),
            "over_max_chars_count": len(over_cap_uids),
            "class_counts_overall": {c: int(cat_counts.get(c, 0)) for c in CATEGORIES},
        }
    )
    return gold_by_uid, cat_counts


def _check_splits(
    splits_obj: Mapping[str, Any],
    gold_by_uid: Mapping[str, Mapping[str, Any]],
    *,
    gold_sha256: str,
    min_split_items: int,
    blockers: List[str],
    warnings: List[str],
    stats: Dict[str, Any],
) -> Dict[str, List[str]]:
    splits_raw = splits_obj.get("splits")
    if not isinstance(splits_raw, dict):
        blockers.append("splits.json is missing a top-level 'splits' mapping.")
        stats["split_counts"] = {}
        stats["leakage_certificate_key"] = None
        stats["leakage_certificate_passed"] = False
        return {}

    parsed_splits: Dict[str, List[str]] = {}
    for split_name, raw_list in splits_raw.items():
        if not isinstance(raw_list, list):
            blockers.append(f"splits.json split {split_name!r} must be a list of doc_uid strings.")
            continue
        cleaned: List[str] = []
        bad_count = 0
        for entry in raw_list:
            if isinstance(entry, str) and entry.strip():
                cleaned.append(entry.strip())
            else:
                bad_count += 1
        if bad_count:
            blockers.append(f"splits.json split {split_name!r} contains {bad_count} invalid/empty doc_uid entry(ies).")
        dup_in_split = sorted(u for u, c in Counter(cleaned).items() if c > 1)
        if dup_in_split:
            blockers.append(
                f"splits.json split {split_name!r} contains duplicate doc_uid(s) "
                f"(e.g. {', '.join(dup_in_split[:5])})."
            )
        parsed_splits[str(split_name)] = cleaned

    for req_split in ("cal", "test"):
        if req_split not in parsed_splits:
            blockers.append(f"splits.json is missing required split {req_split!r}.")
        elif len(parsed_splits[req_split]) == 0:
            blockers.append(f"splits.json split {req_split!r} is empty.")
    if "train" in parsed_splits and len(parsed_splits["train"]) == 0:
        blockers.append("splits.json split 'train' is empty.")

    # Minimum per-split count checks for required evaluation splits (and dev if explicitly present).
    for sp_name, uids in sorted(parsed_splits.items()):
        if sp_name in ("cal", "test", "dev") and len(uids) < min_split_items:
            blockers.append(
                f"splits.json split {sp_name!r} has {len(uids)} item(s), below minimum {min_split_items}."
            )

    # Disjointness across all present splits (including optional dev/train).
    split_names = sorted(parsed_splits.keys())
    split_sets = {s: set(parsed_splits[s]) for s in split_names}
    for i in range(len(split_names)):
        for j in range(i + 1, len(split_names)):
            s1, s2 = split_names[i], split_names[j]
            overlap = sorted(split_sets[s1] & split_sets[s2])
            if overlap:
                blockers.append(
                    f"splits.json splits {s1!r} and {s2!r} overlap on {len(overlap)} doc_uid(s) "
                    f"(e.g. {', '.join(overlap[:5])})."
                )

    # Coverage vs gold.jsonl.
    all_split_uids: Set[str] = set().union(*split_sets.values()) if split_sets else set()
    unknown_uids = sorted(all_split_uids - set(gold_by_uid.keys()))
    if unknown_uids:
        blockers.append(
            f"splits.json references {len(unknown_uids)} doc_uid(s) absent from gold.jsonl "
            f"(e.g. {', '.join(unknown_uids[:5])})."
        )
    unassigned_uids = sorted(set(gold_by_uid.keys()) - all_split_uids)
    if unassigned_uids:
        warnings.append(
            f"{len(unassigned_uids)} gold.jsonl record(s) are not assigned to any split "
            f"(e.g. {', '.join(unassigned_uids[:5])})."
        )

    # gold_sha256 provenance verification (fail-closed when omitted or mismatched).
    declared_sha = splits_obj.get("gold_sha256")
    if declared_sha is None:
        blockers.append(
            "splits.json is missing 'gold_sha256' provenance digest matching gold.jsonl."
        )
    elif not isinstance(declared_sha, str) or declared_sha.strip().lower() != gold_sha256.lower():
        blockers.append(
            "splits.json gold_sha256 does not match the actual SHA-256 digest of gold.jsonl (stale splits)."
        )

    # Leakage certificate check: paper_annotation_tools emits `leakage_audit` (all_checks_passed),
    # while external callers may supply `leakage_certificate` (passed).
    cert_key: Optional[str] = None
    cert: Optional[Mapping[str, Any]] = None
    if isinstance(splits_obj.get("leakage_certificate"), dict):
        cert_key = "leakage_certificate"
        cert = splits_obj["leakage_certificate"]
    elif isinstance(splits_obj.get("leakage_audit"), dict):
        cert_key = "leakage_audit"
        cert = splits_obj["leakage_audit"]

    cert_passed = False
    domain_enforced = True
    if cert is None:
        blockers.append(
            "splits.json is missing a leakage certificate ('leakage_audit' or 'leakage_certificate')."
        )
    else:
        if cert_key == "leakage_audit":
            cert_passed = cert.get("all_checks_passed") is True
            if not cert_passed:
                blockers.append("splits.json leakage_audit.all_checks_passed is not true.")
        else:
            if "passed" in cert:
                cert_passed = cert.get("passed") is True
                if not cert_passed:
                    blockers.append("splits.json leakage_certificate.passed is not true.")
            elif "all_checks_passed" in cert:
                cert_passed = cert.get("all_checks_passed") is True
                if not cert_passed:
                    blockers.append("splits.json leakage_certificate.all_checks_passed is not true.")
            else:
                blockers.append("splits.json leakage_certificate is missing boolean 'passed' / 'all_checks_passed'.")

        if isinstance(cert.get("domain_enforced"), bool):
            domain_enforced = cert["domain_enforced"]

        strict_zero_keys = (
            "doc_uid_cross_split_overlap",
            "canonical_url_hash_cross_split_overlap",
            "content_hash_cross_split_overlap",
            "neardup_component_cross_split_overlap",
            "cross_split_groups",
        )
        for key in strict_zero_keys:
            if key in cert:
                val = cert[key]
                if isinstance(val, bool) or not isinstance(val, int) or val != 0:
                    blockers.append(f"splits.json {cert_key}.{key} must be 0, got {val!r}.")

        if "domain_group_cross_split_overlap" in cert:
            dval = cert["domain_group_cross_split_overlap"]
            if isinstance(dval, bool) or not isinstance(dval, int):
                blockers.append(f"splits.json {cert_key}.domain_group_cross_split_overlap must be an int, got {dval!r}.")
            elif dval != 0:
                if domain_enforced:
                    blockers.append(
                        f"splits.json {cert_key}.domain_group_cross_split_overlap={dval} with domain_enforced=true."
                    )
                else:
                    warnings.append(
                        f"splits.json {cert_key}.domain_group_cross_split_overlap={dval} (domain_enforced=false)."
                    )

        j_thr = splits_obj.get("jaccard_threshold", 0.70)
        j_thr_valid = _is_finite_real(j_thr) and 0.0 < float(j_thr) <= 1.0
        if not j_thr_valid:
            blockers.append(
                f"splits.json jaccard_threshold must be a finite number in (0.0, 1.0], got {j_thr!r}."
            )
        max_j = cert.get("max_cross_split_char5gram_jaccard")
        if max_j is not None and _is_finite_real(max_j) and j_thr_valid:
            if float(max_j) >= float(j_thr):
                blockers.append(
                    f"splits.json {cert_key}.max_cross_split_char5gram_jaccard={float(max_j):.4f} "
                    f">= threshold {float(j_thr):.4f}."
                )

    # Independent cross-split verification directly against gold.jsonl metadata.
    url_splits: Dict[str, Set[str]] = defaultdict(set)
    content_splits: Dict[str, Set[str]] = defaultdict(set)
    domain_splits: Dict[str, Set[str]] = defaultdict(set)
    for sp_name, uids in parsed_splits.items():
        for uid in uids:
            rec = gold_by_uid.get(uid)
            if rec is None:
                continue
            uk = _record_url_key(rec)
            if uk:
                url_splits[uk].add(sp_name)
            ck = _record_content_key(rec)
            if ck:
                content_splits[ck].add(sp_name)
            dk = _record_domain_key(rec)
            if dk:
                domain_splits[dk].add(sp_name)

    xs_url = sum(1 for s in url_splits.values() if len(s) > 1)
    xs_content = sum(1 for s in content_splits.values() if len(s) > 1)
    xs_domain = sum(1 for s in domain_splits.values() if len(s) > 1)
    if xs_url > 0:
        blockers.append(f"Verified {xs_url} canonical URL(s) crossing splits in gold.jsonl.")
    if xs_content > 0:
        blockers.append(f"Verified {xs_content} identical content hash(es) crossing splits in gold.jsonl.")
    if xs_domain > 0:
        if domain_enforced:
            blockers.append(f"Verified {xs_domain} registrable domain(s) crossing splits in gold.jsonl.")
        else:
            warnings.append(
                f"Verified {xs_domain} registrable domain(s) crossing splits in gold.jsonl (domain_enforced=false)."
            )

    stats.update(
        {
            "split_counts": {k: len(v) for k, v in sorted(parsed_splits.items())},
            "unassigned_gold_items": len(unassigned_uids),
            "leakage_certificate_key": cert_key,
            "leakage_certificate_passed": cert_passed,
            "domain_enforced": domain_enforced,
            "cross_split_duplicate_url_count": xs_url,
            "cross_split_content_overlap_count": xs_content,
            "cross_split_domain_overlap_count": xs_domain,
        }
    )
    return parsed_splits


def _check_iaa(
    iaa_obj: Mapping[str, Any],
    *,
    min_kappa: float,
    blockers: List[str],
    warnings: List[str],
    stats: Dict[str, Any],
) -> None:
    overlap_docs = iaa_obj.get("overlap_docs")
    if isinstance(overlap_docs, bool) or not isinstance(overlap_docs, int) or overlap_docs <= 0:
        blockers.append(f"iaa report has invalid or zero overlap_docs ({overlap_docs!r}).")

    pairwise_cat = (iaa_obj.get("pairwise") or {}).get("category") if isinstance(iaa_obj.get("pairwise"), dict) else None
    fleiss_cat = (iaa_obj.get("fleiss") or {}).get("category") if isinstance(iaa_obj.get("fleiss"), dict) else None

    observed_kappas: List[float] = []
    pairwise_out: Dict[str, Optional[float]] = {}
    saw_any_category_entry = False

    if isinstance(pairwise_cat, dict) and pairwise_cat:
        for pair_name in sorted(pairwise_cat.keys()):
            entry = pairwise_cat[pair_name]
            saw_any_category_entry = True
            k_val = entry.get("cohens_kappa") if isinstance(entry, dict) else None
            if k_val is None or not _is_finite_real(k_val):
                pairwise_out[pair_name] = None
                blockers.append(
                    f"iaa pairwise category Cohen's kappa for {pair_name!r} is degenerate/undefined ({k_val!r})."
                )
            else:
                kf = float(k_val)
                pairwise_out[pair_name] = kf
                if kf < -1.0 or kf > 1.0:
                    blockers.append(
                        f"iaa pairwise category Cohen's kappa for {pair_name!r} is outside [-1.0, 1.0] ({kf:.4f})."
                    )
                else:
                    observed_kappas.append(kf)
                    if kf < min_kappa:
                        blockers.append(
                            f"iaa pairwise category Cohen's kappa for {pair_name!r} is {kf:.4f}, "
                            f"below --min-kappa={min_kappa:.4f}."
                        )

    fleiss_out: Optional[float] = None
    if isinstance(fleiss_cat, dict):
        n_items = fleiss_cat.get("n_items", 0)
        k_val = fleiss_cat.get("fleiss_kappa")
        if k_val is not None or (isinstance(n_items, int) and not isinstance(n_items, bool) and n_items > 0):
            saw_any_category_entry = True
            if k_val is None or not _is_finite_real(k_val):
                blockers.append(
                    f"iaa category Fleiss' kappa is degenerate/undefined ({k_val!r})."
                )
            else:
                fleiss_out = float(k_val)
                if fleiss_out < -1.0 or fleiss_out > 1.0:
                    blockers.append(
                        f"iaa category Fleiss' kappa is outside [-1.0, 1.0] ({fleiss_out:.4f})."
                    )
                else:
                    observed_kappas.append(fleiss_out)
                    if fleiss_out < min_kappa:
                        blockers.append(
                            f"iaa category Fleiss' kappa is {fleiss_out:.4f}, below --min-kappa={min_kappa:.4f}."
                        )

    if not saw_any_category_entry:
        blockers.append("iaa report contains no category Cohen's kappa or Fleiss' kappa measurements.")

    # Secondary axes: block out-of-range kappa; warn if undefined or below min_kappa when items exist.
    for axis in ("extraction_status", "sentiment"):
        fl_ax = (iaa_obj.get("fleiss") or {}).get(axis) if isinstance(iaa_obj.get("fleiss"), dict) else None
        if isinstance(fl_ax, dict):
            n_ax = fl_ax.get("n_items", 0)
            k_ax = fl_ax.get("fleiss_kappa")
            if isinstance(n_ax, int) and not isinstance(n_ax, bool) and n_ax > 0:
                if k_ax is None or not _is_finite_real(k_ax):
                    warnings.append(
                        f"iaa secondary axis {axis!r} Fleiss' kappa is undefined ({k_ax!r}) over n={n_ax} items."
                    )
                elif float(k_ax) < -1.0 or float(k_ax) > 1.0:
                    blockers.append(
                        f"iaa secondary axis {axis!r} Fleiss' kappa is outside [-1.0, 1.0] ({float(k_ax):.4f})."
                    )
                elif float(k_ax) < min_kappa:
                    warnings.append(
                        f"iaa secondary axis {axis!r} Fleiss' kappa is {float(k_ax):.4f} (< {min_kappa:.4f})."
                    )

    stats.update(
        {
            "iaa_overlap_docs": overlap_docs if isinstance(overlap_docs, int) and not isinstance(overlap_docs, bool) else None,
            "iaa_fleiss_kappa": fleiss_out,
            "iaa_pairwise_cohens_kappa": pairwise_out,
            "iaa_min_kappa_observed": min(observed_kappas) if observed_kappas else None,
        }
    )


def _check_class_counts(
    overall_counts: Counter[str],
    parsed_splits: Mapping[str, Sequence[str]],
    gold_by_uid: Mapping[str, Mapping[str, Any]],
    *,
    min_class_count: int,
    blockers: List[str],
    stats: Dict[str, Any],
) -> None:
    minority_classes: List[Dict[str, Any]] = []
    for cat in CATEGORIES:
        cnt = int(overall_counts.get(cat, 0))
        if cnt < min_class_count:
            minority_classes.append(
                {"scope": "overall", "category": cat, "count": cnt, "required": min_class_count}
            )
            blockers.append(
                f"Overall minority class {cat!r} has count {cnt}, below --min-class-count={min_class_count}."
            )

    by_split_out: Dict[str, Dict[str, int]] = {}
    category_set = frozenset(CATEGORIES)
    for sp_name in sorted(parsed_splits.keys()):
        uids = parsed_splits[sp_name]
        sp_counts: Counter[str] = Counter()
        for uid in uids:
            rec = gold_by_uid.get(uid)
            if rec is None:
                continue
            cat = rec.get("category")
            if isinstance(cat, str) and cat in category_set:
                sp_counts[cat] += 1
        by_split_out[sp_name] = {c: int(sp_counts.get(c, 0)) for c in CATEGORIES}
        if not uids:
            continue
        for cat in CATEGORIES:
            cnt = int(sp_counts.get(cat, 0))
            if cnt < min_class_count:
                minority_classes.append(
                    {"scope": sp_name, "category": cat, "count": cnt, "required": min_class_count}
                )
                blockers.append(
                    f"Split {sp_name!r} minority class {cat!r} has count {cnt}, "
                    f"below --min-class-count={min_class_count}."
                )

    stats["class_counts_by_split"] = by_split_out
    stats["minority_classes"] = minority_classes


def evaluate_readiness(
    *,
    gold_path: Path,
    splits_path: Path,
    iaa_report_path: Path,
    min_kappa: float = DEFAULT_MIN_KAPPA,
    min_items: int = DEFAULT_MIN_ITEMS,
    min_class_count: int = DEFAULT_MIN_CLASS_COUNT,
    min_split_items: Optional[int] = None,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> Tuple[Dict[str, Any], int]:
    """Validate annotation readiness and return ``(report_dict, exit_code)``."""
    if not _is_finite_real(min_kappa) or float(min_kappa) <= 0.0 or float(min_kappa) > 1.0:
        raise _InputError(f"--min-kappa must be in (0, 1], got {min_kappa!r}")
    if isinstance(min_items, bool) or not isinstance(min_items, int) or min_items < 1:
        raise _InputError(f"--min-items must be an int >= 1, got {min_items!r}")
    if isinstance(min_class_count, bool) or not isinstance(min_class_count, int) or min_class_count < 1:
        raise _InputError(f"--min-class-count must be an int >= 1, got {min_class_count!r}")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise _InputError(f"--max-chars must be an int >= 1, got {max_chars!r}")

    eff_min_split = (
        min_split_items
        if min_split_items is not None
        else (max(10, min_class_count) if min_items >= 50 else max(1, min_class_count))
    )
    if isinstance(eff_min_split, bool) or not isinstance(eff_min_split, int) or eff_min_split < 1:
        raise _InputError(f"--min-split-items must be an int >= 1, got {eff_min_split!r}")

    gold_records = _read_jsonl_strict(gold_path, "gold")
    splits_obj = _read_json_object_strict(splits_path, "splits")
    iaa_obj = _read_json_object_strict(iaa_report_path, "iaa-report")
    gold_sha = _sha256_file(gold_path)

    blockers: List[str] = []
    warnings: List[str] = []
    stats: Dict[str, Any] = {}

    gold_by_uid, overall_counts = _check_gold(
        gold_records,
        gold_sha256=gold_sha,
        min_items=min_items,
        max_chars=max_chars,
        blockers=blockers,
        warnings=warnings,
        stats=stats,
    )
    parsed_splits = _check_splits(
        splits_obj,
        gold_by_uid,
        gold_sha256=gold_sha,
        min_split_items=eff_min_split,
        blockers=blockers,
        warnings=warnings,
        stats=stats,
    )
    _check_iaa(
        iaa_obj,
        min_kappa=float(min_kappa),
        blockers=blockers,
        warnings=warnings,
        stats=stats,
    )
    _check_class_counts(
        overall_counts,
        parsed_splits,
        gold_by_uid,
        min_class_count=min_class_count,
        blockers=blockers,
        stats=stats,
    )

    ready = len(blockers) == 0
    report: Dict[str, Any] = {
        "ready": ready,
        "gate": "annotation_readiness",
        "thresholds": {
            "min_kappa": float(min_kappa),
            "min_items": min_items,
            "min_class_count": min_class_count,
            "min_split_items": eff_min_split,
            "max_chars": max_chars,
        },
        "blockers": blockers,
        "warnings": warnings,
        "stats": stats,
    }
    return report, (0 if ready else 1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Pre-annotation Go/No-Go readiness gate for frozen gold, splits, and IAA report."
    )
    parser.add_argument("--gold", required=True, help="Path to frozen gold.jsonl")
    parser.add_argument("--splits", required=True, help="Path to zero-leakage splits.json")
    parser.add_argument("--iaa-report", required=True, help="Path to iaa_summary.json")
    parser.add_argument("--min-kappa", type=float, default=DEFAULT_MIN_KAPPA, help="Minimum required kappa (default: 0.75)")
    parser.add_argument("--min-items", type=int, default=DEFAULT_MIN_ITEMS, help="Minimum total gold items (default: 100)")
    parser.add_argument(
        "--min-class-count",
        type=int,
        default=DEFAULT_MIN_CLASS_COUNT,
        help="Minimum count per canonical class overall and in each non-empty split (default: 5)",
    )
    parser.add_argument(
        "--min-split-items",
        type=int,
        default=None,
        help="Optional explicit minimum count per cal/test/dev split (default: 10 when min_items>=50 else min_class_count)",
    )
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="Maximum allowed text length (default: 1000)")
    parser.add_argument("--out", default="", help="Optional path to save JSON readiness report")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report, code = evaluate_readiness(
            gold_path=Path(args.gold),
            splits_path=Path(args.splits),
            iaa_report_path=Path(args.iaa_report),
            min_kappa=args.min_kappa,
            min_items=args.min_items,
            min_class_count=args.min_class_count,
            min_split_items=args.min_split_items,
            max_chars=args.max_chars,
        )
    except _InputError as exc:
        report = {
            "ready": False,
            "gate": "annotation_readiness",
            "blockers": [str(exc)],
            "warnings": [],
            "stats": {},
        }
        code = 2

    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8", newline="\n")
    sys.stdout.write(payload)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
