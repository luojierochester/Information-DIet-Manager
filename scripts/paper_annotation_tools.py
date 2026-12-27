"""Blind Annotation, IAA Adjudication, Gold Freezing & Zero-Leakage Group-Split CLI.

Strictly stdlib-only, UTF-8 safe, and never touches personal SQLite databases.
Statistical kappa computations are imported from ``scripts.paper_stats`` (no duplicated math).

Subcommands:
  - ``export-blind``: strip leaked metadata, assign opaque ``doc_uid``, write shuffled
    per-annotator blind JSONLs with stratified overlap + separate ``id_map.json``.
  - ``iaa``: compute pairwise Cohen's kappa and multi-rater Fleiss' kappa via
    ``scripts.paper_stats``, print overall + per-class disagreement confusion matrix,
    and write annotator-blind ``adjudicate.jsonl``.
  - ``merge-gold``: validate canonical 7 categories, apply adjudicated resolutions,
    and freeze immutable ``gold.jsonl`` with SHA-256 dataset hash & summary sidecar.
  - ``group-split``: group by registrable domain + canonical URL hash + content hash +
    char-5gram Jaccard >= 0.70 connected components, run greedy stratified (or
    temporal_group) assignment, and emit a machine-verifiable leakage audit certificate.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import random
import re
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CATEGORIES: Tuple[str, ...] = (
    "Entertainment",
    "Learning",
    "News",
    "Other",
    "Shopping",
    "Social",
    "Tools",
)
CATEGORY_SET: frozenset[str] = frozenset(CATEGORIES)
CATEGORY_LOOKUP: Dict[str, str] = {c.lower(): c for c in CATEGORIES}

EXTRACTION_STATUSES: Tuple[str, ...] = (
    "ok",
    "boilerplate",
    "js_shell",
    "paywall",
    "truncated",
)
EXTRACTION_STATUS_SET: frozenset[str] = frozenset(EXTRACTION_STATUSES)

SENTIMENTS: Tuple[str, ...] = (
    "Positive",
    "Neutral",
    "Negative",
    "Mixed",
    "Unknown",
)
SENTIMENT_SET: frozenset[str] = frozenset(SENTIMENTS)
SENTIMENT_LOOKUP: Dict[str, str] = {s.lower(): s for s in SENTIMENTS}

# Fields that could leak rule/model/human-curation priors during blind annotation.
STRIPPED_FIELDS: frozenset[str] = frozenset(
    {
        "channel",
        "rule_cat",
        "onnx_pred",
        "curation",
        "nutrition",
        "label",
        "label_provenance",
        "digestion_override",
        "pred",
        "prediction",
        "predicted_category",
        "model_pred",
        "native_label",
        "mapped_7_label",
        "metadata",
        "score",
        "confidence",
        "probs",
        "logits",
        "prior",
    }
)
HIDE_URL_FIELDS: frozenset[str] = frozenset({"url", "domain_group"})
BLIND_ALLOWED_FIELDS: frozenset[str] = frozenset({"title", "text", "lang", "ts"})

_TRACKING_QUERY_KEYS: frozenset[str] = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "spm",
        "ref",
        "ref_src",
        "mc_cid",
        "mc_eid",
    }
)

_MULTIPART_TLDS: frozenset[str] = frozenset(
    {
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "net.uk",
        "com.cn",
        "org.cn",
        "edu.cn",
        "gov.cn",
        "net.cn",
        "com.hk",
        "edu.hk",
        "gov.hk",
        "com.tw",
        "org.tw",
        "edu.tw",
        "co.jp",
        "ne.jp",
        "or.jp",
        "ac.jp",
        "go.jp",
        "com.au",
        "org.au",
        "edu.au",
        "gov.au",
        "co.kr",
        "or.kr",
        "co.nz",
        "com.br",
        "com.sg",
    }
)

_WS_RE = re.compile(r"\s+")
_NON_WORD_SPACE_RE = re.compile(r"[\W_]+", re.UNICODE)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as fh:
        for line_no, raw in enumerate(fh, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            obj = json.loads(stripped)
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            records.append(obj)
    return records


def write_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
            count += 1
    return count


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def normalize_category(value: Any, *, field_name: str = "category") -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid {field_name}: {value!r}; expected one of {CATEGORIES}")
    canon = CATEGORY_LOOKUP.get(value.strip().lower())
    if canon is None:
        raise ValueError(f"Invalid {field_name}: {value!r}; expected one of {CATEGORIES}")
    return canon


def normalize_optional_status(value: Any) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    val = str(value).strip().lower()
    if val not in EXTRACTION_STATUS_SET:
        raise ValueError(f"Invalid extraction_status: {value!r}; expected one of {EXTRACTION_STATUSES}")
    return val


def normalize_optional_sentiment(value: Any) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    canon = SENTIMENT_LOOKUP.get(str(value).strip().lower())
    if canon is None:
        raise ValueError(f"Invalid sentiment: {value!r}; expected one of {SENTIMENTS}")
    return canon


def extract_registrable_domain(url_or_host: Optional[str]) -> str:
    """Normalize a URL or hostname to its registrable domain (eTLD+1 fallback heuristic)."""
    if not url_or_host or not isinstance(url_or_host, str):
        return ""
    raw = url_or_host.strip()
    if not raw:
        return ""
    host = raw
    if "://" in raw:
        try:
            host = urlsplit(raw).hostname or ""
        except Exception:
            return ""
    elif "/" in raw:
        host = raw.split("/", 1)[0]
    host = host.strip().lower().rstrip(".")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host:
        return ""
    try:
        ip = ipaddress.ip_address(host)
        return str(ip)
    except ValueError:
        pass
    if host.startswith("www."):
        host = host[4:]
    labels = [lbl for lbl in host.split(".") if lbl]
    if len(labels) <= 2:
        return ".".join(labels)
    last_two = ".".join(labels[-2:])
    if last_two in _MULTIPART_TLDS and len(labels) >= 3:
        return ".".join(labels[-3:])
    return last_two


def canonicalize_url(url: Optional[str]) -> str:
    if not url or not isinstance(url, str):
        return ""
    raw = url.strip()
    if not raw:
        return ""
    try:
        u = urlsplit(raw)
        port = u.port
    except Exception:
        return raw.lower()
    scheme = (u.scheme or "https").lower()
    host = (u.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    path = u.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    kept_q = [
        (k.lower(), v)
        for k, v in parse_qsl(u.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_QUERY_KEYS and not k.lower().startswith("utm_")
    ]
    kept_q.sort()
    query = urlencode(kept_q)
    return urlunsplit((scheme, netloc, path, query, ""))


def compute_canonical_url_hash(rec: Dict[str, Any]) -> str:
    existing = rec.get("canonical_url_hash") or rec.get("url_hash")
    if isinstance(existing, str) and existing.strip():
        return existing.strip().lower()
    canon = canonicalize_url(rec.get("url"))
    return _sha256_text(canon) if canon else ""


def normalize_content_text(rec: Dict[str, Any]) -> str:
    title = str(rec.get("title") or "").strip()
    text = str(rec.get("text") or rec.get("input") or "").strip()
    if title and text and text != title:
        combined = f"{title} {text}"
    else:
        combined = text or title
    return _WS_RE.sub(" ", combined).strip().lower()


def compute_content_hash(rec: Dict[str, Any]) -> str:
    existing = rec.get("content_hash")
    if isinstance(existing, str) and existing.strip():
        return existing.strip().lower()
    norm = normalize_content_text(rec)
    return _sha256_text(norm) if norm else ""


def _resolve_domain_group(rec: Dict[str, Any]) -> str:
    explicit = rec.get("domain_group")
    if isinstance(explicit, str) and explicit.strip():
        return extract_registrable_domain(explicit.strip())
    return extract_registrable_domain(rec.get("url"))


def _make_doc_uid(seed: int, index: int, rec: Dict[str, Any], used: Set[str]) -> str:
    material = "|".join(
        [
            str(seed),
            str(index),
            compute_canonical_url_hash(rec),
            compute_content_hash(rec),
            str(rec.get("title") or ""),
        ]
    )
    digest = _sha256_text(material)
    for width in (12, 16, 20, 24, 32):
        candidate = f"d_{digest[:width]}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    suffix = 0
    while True:
        candidate = f"d_{digest[:12]}_{suffix}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        suffix += 1


def _stratify_key(rec: Dict[str, Any]) -> str:
    # Used strictly internally for balanced overlap selection; never emitted into blind shards.
    cat_hint = str(rec.get("rule_cat") or rec.get("channel") or rec.get("label") or "unknown").strip().lower()
    lang_hint = str(rec.get("lang") or "unknown").strip().lower()
    return f"{cat_hint}|{lang_hint}"


def _pick_stratified_overlap(
    indices: Sequence[int],
    records: Sequence[Dict[str, Any]],
    overlap: int,
    rng: random.Random,
) -> List[int]:
    if overlap <= 0 or not indices:
        return []
    if overlap >= len(indices):
        chosen = list(indices)
        rng.shuffle(chosen)
        return chosen
    buckets: Dict[str, List[int]] = defaultdict(list)
    for idx in indices:
        buckets[_stratify_key(records[idx])].append(idx)
    for key in sorted(buckets):
        rng.shuffle(buckets[key])

    total = len(indices)
    alloc: Dict[str, int] = {}
    remainders: List[Tuple[float, str]] = []
    for key in sorted(buckets):
        exact = overlap * (len(buckets[key]) / total)
        take = min(len(buckets[key]), int(math.floor(exact)))
        alloc[key] = take
        remainders.append((exact - take, key))
    assigned = sum(alloc.values())
    remainders.sort(key=lambda kv: (-kv[0], kv[1]))
    while assigned < overlap:
        progressed = False
        for _rem, key in remainders:
            if assigned >= overlap:
                break
            if alloc[key] < len(buckets[key]):
                alloc[key] += 1
                assigned += 1
                progressed = True
        if not progressed:
            break

    chosen = []
    for key in sorted(buckets):
        chosen.extend(buckets[key][: alloc[key]])
    rng.shuffle(chosen)
    return chosen


def cmd_export_blind(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    out_dir = Path(args.out_dir)
    annotators = [a.strip() for a in str(args.annotators).split(",") if a.strip()]
    if not annotators:
        raise ValueError("--annotators must specify at least one annotator id")
    if len(set(annotators)) != len(annotators):
        raise ValueError("--annotators contains duplicate ids")

    records = read_jsonl(input_path)
    if not records:
        raise ValueError(f"No records found in {input_path}")

    rng = random.Random(args.seed)
    used_uids: Set[str] = set()
    doc_uids: List[str] = []
    id_map: Dict[str, Dict[str, Any]] = {}
    blind_records: Dict[str, Dict[str, Any]] = {}

    for idx, rec in enumerate(records):
        uid = _make_doc_uid(args.seed, idx, rec, used_uids)
        doc_uids.append(uid)
        domain_group = _resolve_domain_group(rec)
        url_hash = compute_canonical_url_hash(rec)
        content_hash = compute_content_hash(rec)

        title = rec.get("title")
        text = rec.get("text") if rec.get("text") is not None else rec.get("input")
        is_title_only = bool(rec.get("is_title_only")) if "is_title_only" in rec else (
            not str(text or "").strip() or str(text or "").strip() == str(title or "").strip()
        )

        # Separate private mapping table (contains original metadata for merge-gold/group-split).
        id_map[uid] = {
            "source_index": idx,
            "item_id": rec.get("item_id"),
            "url": rec.get("url"),
            "domain_group": domain_group,
            "canonical_url_hash": url_hash,
            "url_hash": url_hash,
            "content_hash": content_hash,
            "ts": rec.get("ts"),
            "lang": rec.get("lang"),
            "title": title,
            "text": text,
            "is_title_only": is_title_only,
            "active_dwell_ms": rec.get("active_dwell_ms"),
            "max_scroll_pct": rec.get("max_scroll_pct"),
            "source": rec.get("source"),
        }

        allowed_fields = BLIND_ALLOWED_FIELDS if args.hide_url else (BLIND_ALLOWED_FIELDS | HIDE_URL_FIELDS)
        blind: Dict[str, Any] = {"doc_uid": uid}
        for k in sorted(allowed_fields):
            if k in rec:
                blind[k] = rec[k]
        # Always include canonical empty annotation slots for annotator ergonomics.
        blind["category"] = ""
        blind["extraction_status"] = ""
        blind["sentiment"] = ""
        blind["notes"] = ""
        blind_records[uid] = blind

    all_indices = list(range(len(records)))
    overlap_n = max(0, min(len(records), int(args.overlap)))
    overlap_indices = _pick_stratified_overlap(all_indices, records, overlap_n, rng)
    overlap_set = set(overlap_indices)
    unique_indices = [i for i in all_indices if i not in overlap_set]
    rng.shuffle(unique_indices)

    assigned: Dict[str, List[str]] = {a: [] for a in annotators}
    ways = min(len(annotators), max(1, int(args.overlap_ways)))

    # Balanced pair/k-tuple rotation so overlap workload is spread evenly across annotators.
    if len(annotators) == 1:
        for idx in overlap_indices:
            assigned[annotators[0]].append(doc_uids[idx])
    else:
        for pos, idx in enumerate(overlap_indices):
            uid = doc_uids[idx]
            start = pos % len(annotators)
            for offset in range(ways):
                ann = annotators[(start + offset) % len(annotators)]
                assigned[ann].append(uid)

    for pos, idx in enumerate(unique_indices):
        ann = annotators[pos % len(annotators)]
        assigned[ann].append(doc_uids[idx])

    out_dir.mkdir(parents=True, exist_ok=True)
    shard_hashes: Dict[str, str] = {}
    shard_counts: Dict[str, int] = {}
    for ann in annotators:
        ann_rng = random.Random(f"{args.seed}:{ann}")
        uids = list(assigned[ann])
        ann_rng.shuffle(uids)
        shard_path = out_dir / f"{ann}.jsonl"
        write_jsonl(shard_path, [blind_records[uid] for uid in uids])
        shard_hashes[shard_path.name] = sha256_file(shard_path)
        shard_counts[ann] = len(uids)

    id_map_path = out_dir / "id_map.json"
    write_json(
        id_map_path,
        {
            "seed": args.seed,
            "hide_url": bool(args.hide_url),
            "total_items": len(records),
            "overlap_items": len(overlap_indices),
            "overlap_ways": ways,
            "annotators": annotators,
            "records": id_map,
        },
    )

    manifest = {
        "seed": args.seed,
        "hide_url": bool(args.hide_url),
        "input_sha256": sha256_file(input_path),
        "total_items": len(records),
        "overlap_items": len(overlap_indices),
        "overlap_ways": ways,
        "annotators": annotators,
        "shard_counts": shard_counts,
        "shard_sha256": shard_hashes,
        "allowed_fields": sorted(BLIND_ALLOWED_FIELDS if args.hide_url else (BLIND_ALLOWED_FIELDS | HIDE_URL_FIELDS)),
        "stripped_fields": sorted(STRIPPED_FIELDS),
        "warning": "KEEP id_map.json PRIVATE — do not share with annotators or commit raw URLs.",
    }
    write_json(out_dir / "export_manifest.json", manifest)
    print(
        f"Exported {len(records)} blind records ({len(overlap_indices)} overlap x{ways} ways) "
        f"to {out_dir} across {len(annotators)} annotators."
    )
    return 0


def _import_paper_stats() -> Any:
    try:
        from scripts import paper_stats  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "scripts.paper_stats is required for IAA kappa computation (owned by Dept 1). "
            "Ensure Dept 1's module is present before running `iaa`."
        ) from exc
    return paper_stats


def _compute_cohens_kappa(ps: Any, y1: Sequence[str], y2: Sequence[str]) -> Dict[str, Any]:
    return dict(ps.cohens_kappa(list(y1), list(y2)))


def _compute_fleiss_kappa(ps: Any, matrix: Sequence[Sequence[int]]) -> Dict[str, Any]:
    return dict(ps.fleiss_kappa([list(row) for row in matrix]))


def _extract_label(rec: Dict[str, Any], field: str) -> Optional[str]:
    val = rec.get(field)
    if val is None or (isinstance(val, str) and not val.strip()):
        return None
    if field == "category":
        return normalize_category(val)
    if field == "extraction_status":
        return normalize_optional_status(val)
    if field == "sentiment":
        return normalize_optional_sentiment(val)
    return str(val).strip()


def cmd_iaa(args: argparse.Namespace) -> int:
    input_paths = [Path(p) for p in args.inputs]
    if len(input_paths) < 2:
        raise ValueError("`iaa` requires at least 2 annotator JSONL files")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ps = _import_paper_stats()

    by_annotator: Dict[str, Dict[str, Dict[str, Any]]] = {}
    all_uids: Set[str] = set()
    for p in input_paths:
        ann = p.stem
        if ann in by_annotator:
            raise ValueError(f"Duplicate annotator file stem: {ann!r}")
        rows = read_jsonl(p)
        mapping: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            uid = str(row.get("doc_uid") or "").strip()
            if not uid:
                raise ValueError(f"{p}: record missing doc_uid")
            if uid in mapping:
                raise ValueError(f"{p}: duplicate doc_uid {uid!r}")
            mapping[uid] = row
            all_uids.add(uid)
        by_annotator[ann] = mapping

    annotators = sorted(by_annotator.keys())
    field_specs = (
        ("category", CATEGORIES),
        ("extraction_status", EXTRACTION_STATUSES),
        ("sentiment", SENTIMENTS),
    )

    pairwise: Dict[str, Dict[str, Any]] = {}
    fleiss_results: Dict[str, Dict[str, Any]] = {}
    confusion_matrix: Dict[str, Dict[str, int]] = {
        c: {c2: 0 for c2 in CATEGORIES} for c in CATEGORIES
    }
    disagree_per_class: Dict[str, int] = {c: 0 for c in CATEGORIES}

    for field, labels in field_specs:
        pair_scores: Dict[str, Dict[str, Any]] = {}
        for i in range(len(annotators)):
            for j in range(i + 1, len(annotators)):
                a1, a2 = annotators[i], annotators[j]
                y1: List[str] = []
                y2: List[str] = []
                for uid in sorted(all_uids):
                    r1 = by_annotator[a1].get(uid)
                    r2 = by_annotator[a2].get(uid)
                    if r1 is None or r2 is None:
                        continue
                    l1 = _extract_label(r1, field)
                    l2 = _extract_label(r2, field)
                    if l1 is None or l2 is None:
                        continue
                    y1.append(l1)
                    y2.append(l2)
                    if field == "category":
                        confusion_matrix[l1][l2] += 1
                        if l1 != l2:
                            disagree_per_class[l1] += 1
                            disagree_per_class[l2] += 1
                if y1:
                    k_res = _compute_cohens_kappa(ps, y1, y2)
                    k_val = k_res.get("kappa")
                    agree_rate = float(k_res.get("p_o", sum(1 for u, v in zip(y1, y2) if u == v) / len(y1)))
                    pair_scores[f"{a1}__vs__{a2}"] = {
                        "n_items": len(y1),
                        "agreement_rate": round(agree_rate, 4),
                        "p_e": round(float(k_res["p_e"]), 4) if k_res.get("p_e") is not None else None,
                        "cohens_kappa": round(float(k_val), 4) if k_val is not None else None,
                    }
        pairwise[field] = pair_scores

        # Build Fleiss matrix over items sharing the exact maximum multi-rater count (>= 2).
        rater_counts: Dict[str, List[str]] = {}
        for uid in sorted(all_uids):
            vals: List[str] = []
            for ann in annotators:
                rec = by_annotator[ann].get(uid)
                if rec is None:
                    continue
                lbl = _extract_label(rec, field)
                if lbl is not None:
                    vals.append(lbl)
            if len(vals) >= 2:
                rater_counts[uid] = vals

        if rater_counts:
            count_freq = Counter(len(v) for v in rater_counts.values())
            # Select the modal rater count (>= 2); break ties by highest rater count.
            modal_raters = max(count_freq.items(), key=lambda kv: (kv[1], kv[0]))[0]
            exact_items = [vals for vals in rater_counts.values() if len(vals) == modal_raters]
            label_idx = {lbl: idx for idx, lbl in enumerate(labels)}
            matrix: List[List[int]] = []
            for vals in exact_items:
                row_counts = [0] * len(labels)
                for val in vals:
                    row_counts[label_idx[val]] += 1
                matrix.append(row_counts)
            fk_res = _compute_fleiss_kappa(ps, matrix)
            fk_val = fk_res.get("kappa")
            fleiss_results[field] = {
                "n_items": len(exact_items),
                "n_raters": modal_raters,
                "n_items_excluded_other_rater_count": len(rater_counts) - len(exact_items),
                "p_o": round(float(fk_res["p_o"]), 4) if fk_res.get("p_o") is not None else None,
                "p_e": round(float(fk_res["p_e"]), 4) if fk_res.get("p_e") is not None else None,
                "fleiss_kappa": round(float(fk_val), 4) if fk_val is not None else None,
            }
        else:
            fleiss_results[field] = {"n_items": 0, "n_raters": 0, "fleiss_kappa": None}

    # Build annotator-blind adjudicate.jsonl (zero annotator IDs emitted!).
    adjudicate_rows: List[Dict[str, Any]] = []
    overlap_total = 0
    for uid in sorted(all_uids):
        records_for_uid = [by_annotator[ann][uid] for ann in annotators if uid in by_annotator[ann]]
        if len(records_for_uid) < 2:
            continue
        overlap_total += 1
        disagreement_fields: List[str] = []
        candidate_counts: Dict[str, Dict[str, int]] = {}
        for field, _labels in field_specs:
            vals = [v for r in records_for_uid if (v := _extract_label(r, field)) is not None]
            if len(vals) >= 2 and len(set(vals)) > 1:
                disagreement_fields.append(field)
                candidate_counts[field] = dict(sorted(Counter(vals).items()))
        if disagreement_fields:
            row_out: Dict[str, Any] = {
                "doc_uid": uid,
                "n_annotations": len(records_for_uid),
                "disagreement_fields": disagreement_fields,
                "candidate_counts": candidate_counts,
                "category": "",
                "extraction_status": "",
                "sentiment": "",
                "adjudication_note": "",
            }
            # Include only non-identifying content fields if available.
            sample = records_for_uid[0]
            for opt_key in ("title", "text", "url", "lang"):
                if opt_key in sample:
                    row_out[opt_key] = sample[opt_key]
            adjudicate_rows.append(row_out)

    adj_path = out_dir / "adjudicate.jsonl"
    write_jsonl(adj_path, adjudicate_rows)

    summary = {
        "annotators": annotators,
        "total_unique_docs": len(all_uids),
        "overlap_docs": overlap_total,
        "adjudicate_docs": len(adjudicate_rows),
        "pilot_gate_threshold": 0.75,
        "pairwise": pairwise,
        "fleiss": fleiss_results,
        "category_confusion_matrix": confusion_matrix,
        "category_disagreement_counts": disagree_per_class,
        "adjudicate_path": str(adj_path),
    }
    write_json(out_dir / "iaa_summary.json", summary)

    cat_fk = fleiss_results["category"]["fleiss_kappa"]
    print(f"=== IAA Report ({len(annotators)} annotators, {overlap_total} overlap items, {len(adjudicate_rows)} disagreements) ===")
    print(f"Category Fleiss' kappa (n={fleiss_results['category']['n_items']}, k={fleiss_results['category']['n_raters']}): {cat_fk}")
    for pair_key, stats in pairwise["category"].items():
        k_str = f"{stats['cohens_kappa']:.4f}" if stats["cohens_kappa"] is not None else "undefined (p_e=1)"
        print(
            f"  - {pair_key}: Cohen's kappa={k_str} "
            f"(agree={stats['agreement_rate']:.4f}, n={stats['n_items']})"
        )
    print("\nCategory Disagreement Counts (pairwise appearances in mismatches):")
    for cat in CATEGORIES:
        print(f"  - {cat:14s}: {disagree_per_class[cat]}")
    print(f"\nWrote annotator-blind adjudication file: {adj_path}")
    return 0


def _parse_base_paths(values: Sequence[str]) -> List[Path]:
    paths: List[Path] = []
    for raw in values:
        for part in str(raw).split(","):
            part = part.strip()
            if part:
                paths.append(Path(part))
    return paths


def _resolve_optional_from_base(
    base_list: Sequence[Dict[str, Any]],
    uid: str,
    field: str,
    normalizer: Any,
) -> Optional[str]:
    vals = [v for r in base_list if (v := normalizer(r.get(field))) is not None]
    if len(set(vals)) > 1:
        raise ValueError(
            f"Unresolved {field} disagreement for {uid}: {sorted(set(vals))}. Supply resolution in --adjudicated."
        )
    return vals[0] if vals else None


def cmd_merge_gold(args: argparse.Namespace) -> int:
    out_path = Path(args.out)
    if out_path.exists() and not args.force:
        raise FileExistsError(
            f"Refusing to overwrite immutable gold dataset {out_path}. Pass --force only when rebuilding intentionally."
        )
    base_paths = _parse_base_paths(args.base)
    if not base_paths:
        raise ValueError("--base must provide at least one JSONL file")

    id_map_records: Dict[str, Dict[str, Any]] = {}
    if args.id_map:
        raw_map = json.loads(Path(args.id_map).read_text(encoding="utf-8-sig"))
        id_map_records = dict(raw_map.get("records") or raw_map)

    annotations_by_uid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for bp in base_paths:
        seen_in_file: Set[str] = set()
        for row in read_jsonl(bp):
            uid = str(row.get("doc_uid") or "").strip()
            if not uid:
                raise ValueError(f"{bp}: missing doc_uid")
            if uid in seen_in_file:
                raise ValueError(f"{bp}: duplicate doc_uid {uid!r} within base file")
            seen_in_file.add(uid)
            annotations_by_uid[uid].append(row)

    adjudicated_by_uid: Dict[str, Dict[str, Any]] = {}
    if args.adjudicated:
        adj_path = Path(args.adjudicated)
        if not adj_path.is_file():
            raise FileNotFoundError(f"Adjudicated file not found: {adj_path}")
        for row in read_jsonl(adj_path):
            uid = str(row.get("doc_uid") or "").strip()
            if not uid:
                raise ValueError(f"{adj_path}: missing doc_uid")
            if uid in adjudicated_by_uid:
                raise ValueError(f"{adj_path}: duplicate doc_uid {uid!r} in adjudicated file")
            adjudicated_by_uid[uid] = row
        unknown_adj = sorted(set(adjudicated_by_uid.keys()) - set(annotations_by_uid.keys()))
        if unknown_adj:
            raise ValueError(
                f"{adj_path}: unknown doc_uid(s) not present in --base: {', '.join(unknown_adj[:5])}"
            )

    gold_rows: List[Dict[str, Any]] = []
    cat_counts: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    sent_counts: Counter[str] = Counter()
    adjudicated_count = 0

    for uid in sorted(annotations_by_uid.keys()):
        base_list = annotations_by_uid[uid]
        adj = adjudicated_by_uid.get(uid)
        meta = dict(id_map_records.get(uid) or {})

        if adj is not None:
            cat = normalize_category(adj.get("category"), field_name=f"adjudicated category ({uid})")
            status = normalize_optional_status(adj.get("extraction_status"))
            if status is None:
                status = _resolve_optional_from_base(
                    base_list, uid, "extraction_status", normalize_optional_status
                )
            sent = normalize_optional_sentiment(adj.get("sentiment"))
            if sent is None:
                sent = _resolve_optional_from_base(
                    base_list, uid, "sentiment", normalize_optional_sentiment
                )
            was_adj = True
            adjudicated_count += 1
        else:
            cats = [normalize_category(r.get("category"), field_name=f"category ({uid})") for r in base_list]
            if len(set(cats)) > 1:
                raise ValueError(
                    f"Unresolved category disagreement for {uid}: {sorted(set(cats))}. Supply resolution in --adjudicated."
                )
            cat = cats[0]

            status = _resolve_optional_from_base(
                base_list, uid, "extraction_status", normalize_optional_status
            )
            sent = _resolve_optional_from_base(
                base_list, uid, "sentiment", normalize_optional_sentiment
            )
            was_adj = False

        sample = base_list[0]
        rec: Dict[str, Any] = {
            "doc_uid": uid,
            "category": cat,
            "extraction_status": status,
            "sentiment": sent,
            "adjudicated": was_adj,
            "n_annotations": len(base_list),
            "title": meta.get("title") if meta.get("title") is not None else sample.get("title"),
            "text": meta.get("text") if meta.get("text") is not None else sample.get("text"),
            "url": meta.get("url") if meta.get("url") is not None else sample.get("url"),
            "domain_group": meta.get("domain_group") or _resolve_domain_group(sample),
            "canonical_url_hash": meta.get("canonical_url_hash") or compute_canonical_url_hash(sample),
            "content_hash": meta.get("content_hash") or compute_content_hash(sample),
            "ts": meta.get("ts") if meta.get("ts") is not None else sample.get("ts"),
            "lang": meta.get("lang") if meta.get("lang") is not None else sample.get("lang"),
            "is_title_only": meta.get("is_title_only"),
            "active_dwell_ms": meta.get("active_dwell_ms"),
            "max_scroll_pct": meta.get("max_scroll_pct"),
            "item_id": meta.get("item_id"),
            "source": meta.get("source"),
        }
        gold_rows.append(rec)
        cat_counts[cat] += 1
        lang_counts[str(rec.get("lang") or "unknown")] += 1
        status_counts[str(status or "unspecified")] += 1
        sent_counts[str(sent or "unspecified")] += 1

    write_jsonl(out_path, gold_rows)
    gold_sha = sha256_file(out_path)
    summary_path = out_path.with_name(out_path.name + ".summary.json")
    summary = {
        "frozen": True,
        "gold_path": str(out_path),
        "gold_sha256": gold_sha,
        "total_items": len(gold_rows),
        "adjudicated_items": adjudicated_count,
        "category_counts": dict(sorted(cat_counts.items())),
        "lang_counts": dict(sorted(lang_counts.items())),
        "extraction_status_counts": dict(sorted(status_counts.items())),
        "sentiment_counts": dict(sorted(sent_counts.items())),
        "canonical_categories": list(CATEGORIES),
    }
    write_json(summary_path, summary)
    print(f"Froze {len(gold_rows)} gold records ({adjudicated_count} adjudicated) -> {out_path} [sha256={gold_sha[:16]}...]")
    return 0


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def _char_5grams(text: str) -> Set[str]:
    cleaned = _NON_WORD_SPACE_RE.sub("", (text or "").lower())
    if len(cleaned) < 5:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 5] for i in range(len(cleaned) - 4)}


def _build_neardup_pairs(
    shingles: Sequence[Set[str]], threshold: float = 0.70
) -> List[Tuple[int, int, float]]:
    """Exact char-5gram Jaccard >= threshold pairs via inverted index pruning."""
    posting: Dict[str, List[int]] = defaultdict(list)
    for idx, s in enumerate(shingles):
        for g in s:
            posting[g].append(idx)

    seen_counts: Dict[Tuple[int, int], int] = defaultdict(int)
    for idxs in posting.values():
        if len(idxs) < 2:
            continue
        for a_pos in range(len(idxs)):
            i = idxs[a_pos]
            for b_pos in range(a_pos + 1, len(idxs)):
                j = idxs[b_pos]
                key = (i, j) if i < j else (j, i)
                seen_counts[key] += 1

    pairs: List[Tuple[int, int, float]] = []
    for (i, j), inter in seen_counts.items():
        union = len(shingles[i]) + len(shingles[j]) - inter
        if union <= 0:
            continue
        sim = inter / union
        if sim >= threshold:
            pairs.append((i, j, sim))
    return pairs


def _parse_ratios(raw: str) -> Tuple[float, float, float]:
    parts = [float(p.strip()) for p in str(raw).split(",") if p.strip()]
    if len(parts) != 3 or any(x <= 0.0 for x in parts):
        raise ValueError(f"--ratios must be 3 positive comma-separated floats, got {raw!r}")
    total = sum(parts)
    return (parts[0] / total, parts[1] / total, parts[2] / total)


def _greedy_stratified_assign(
    groups: Sequence[List[int]],
    records: Sequence[Dict[str, Any]],
    ratios: Tuple[float, float, float],
    seed: int,
) -> Dict[str, List[int]]:
    split_names = ("train", "cal", "test")
    n_total = len(records)
    cat_totals = Counter(str(r.get("category") or "Other") for r in records)
    lang_totals = Counter(str(r.get("lang") or "unknown") for r in records)

    target_size = [n_total * r for r in ratios]
    target_cat = [{c: cnt * r for c, cnt in cat_totals.items()} for r in ratios]
    target_lang = [{l: cnt * r for l, cnt in lang_totals.items()} for r in ratios]

    cur_size = [0.0, 0.0, 0.0]
    cur_cat: List[Counter[str]] = [Counter(), Counter(), Counter()]
    cur_lang: List[Counter[str]] = [Counter(), Counter(), Counter()]

    ordered_groups = sorted(
        groups,
        key=lambda g: (
            -len(g),
            _sha256_text(f"{seed}:{','.join(sorted(str(records[i]['doc_uid']) for i in g))}"),
        ),
    )

    assigned: Dict[str, List[int]] = {name: [] for name in split_names}
    for grp in ordered_groups:
        g_size = len(grp)
        g_cats = Counter(str(records[i].get("category") or "Other") for i in grp)
        g_langs = Counter(str(records[i].get("lang") or "unknown") for i in grp)

        best_split = 0
        best_score = float("inf")
        for s_idx in range(3):
            # Incremental normalized squared error delta across size, category, and lang.
            size_before = ((cur_size[s_idx] - target_size[s_idx]) / max(1.0, target_size[s_idx])) ** 2
            size_after = ((cur_size[s_idx] + g_size - target_size[s_idx]) / max(1.0, target_size[s_idx])) ** 2
            delta = 2.0 * (size_after - size_before)

            for c, cnt in g_cats.items():
                tc = max(1.0, target_cat[s_idx][c])
                delta += ((cur_cat[s_idx][c] + cnt - target_cat[s_idx][c]) / tc) ** 2 - (
                    (cur_cat[s_idx][c] - target_cat[s_idx][c]) / tc
                ) ** 2
            for l, cnt in g_langs.items():
                tl = max(1.0, target_lang[s_idx][l])
                delta += 0.5 * (
                    ((cur_lang[s_idx][l] + cnt - target_lang[s_idx][l]) / tl) ** 2
                    - ((cur_lang[s_idx][l] - target_lang[s_idx][l]) / tl) ** 2
                )
            if delta < best_score:
                best_score = delta
                best_split = s_idx

        assigned[split_names[best_split]].extend(grp)
        cur_size[best_split] += g_size
        cur_cat[best_split].update(g_cats)
        cur_lang[best_split].update(g_langs)

    return assigned


def _parse_record_ts(value: Any, doc_uid: str) -> int | float:
    """Parse a required numeric or ISO-8601 timestamp (epoch ms for ISO-8601 strings)."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"temporal_group mode requires valid timestamp 'ts' for doc_uid={doc_uid!r}, got {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"temporal_group mode requires finite timestamp 'ts' for doc_uid={doc_uid!r}, got {value!r}")
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError(f"temporal_group mode requires non-empty timestamp 'ts' for doc_uid={doc_uid!r}")
        try:
            iso = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
            dt = datetime.fromisoformat(iso)
        except ValueError as exc:
            raise ValueError(
                f"temporal_group mode could not parse timestamp 'ts' for doc_uid={doc_uid!r}: {value!r}"
            ) from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(round(dt.timestamp() * 1000.0))
    raise ValueError(f"temporal_group mode requires numeric or ISO-8601 'ts' for doc_uid={doc_uid!r}, got {value!r}")


def _temporal_group_assign(
    groups: Sequence[List[int]],
    records: Sequence[Dict[str, Any]],
    ratios: Tuple[float, float, float],
    seed: int,
) -> Dict[str, List[int]]:
    n_total = len(records)
    parsed_ts = [
        _parse_record_ts(rec.get("ts"), str(rec.get("doc_uid") or f"<row_{i}>"))
        for i, rec in enumerate(records)
    ]
    ordered = sorted(
        groups,
        key=lambda g: (
            min(parsed_ts[i] for i in g),
            max(parsed_ts[i] for i in g),
            _sha256_text(f"{seed}:{','.join(sorted(str(records[i]['doc_uid']) for i in g))}"),
        ),
    )
    cut1 = n_total * ratios[0]
    cut2 = n_total * (ratios[0] + ratios[1])
    assigned: Dict[str, List[int]] = {"train": [], "cal": [], "test": []}
    running = 0
    for grp in ordered:
        mid = running + len(grp) / 2.0
        if mid <= cut1:
            assigned["train"].extend(grp)
        elif mid <= cut2:
            assigned["cal"].extend(grp)
        else:
            assigned["test"].extend(grp)
        running += len(grp)
    return assigned


def _pairwise_cross_split_overlap(sets_by_split: Dict[str, Set[str]]) -> int:
    names = ("train", "cal", "test")
    overlaps: Set[str] = set()
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            overlaps.update(sets_by_split[names[i]] & sets_by_split[names[j]])
    return len(overlaps)


def _validate_jaccard_threshold(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"--jaccard-threshold must be a finite number in (0.0, 1.0], got {value!r}")
    out = float(value)
    if not math.isfinite(out) or out <= 0.0 or out > 1.0:
        raise ValueError(f"--jaccard-threshold must be in (0.0, 1.0], got {value!r}")
    return out


def build_group_splits(
    records: Sequence[Dict[str, Any]],
    *,
    ratios: Tuple[float, float, float] = (0.5, 0.2, 0.3),
    mode: str = "domain",
    seed: int = 42,
    jaccard_threshold: float = 0.70,
) -> Dict[str, Any]:
    if mode not in ("domain", "neardup", "temporal_group"):
        raise ValueError(f"Unsupported mode {mode!r}; expected domain|neardup|temporal_group")
    jaccard_threshold = _validate_jaccard_threshold(jaccard_threshold)
    if not records:
        raise ValueError("Cannot split empty gold dataset")

    n = len(records)
    uf_neardup = _UnionFind(n)
    uf_group = _UnionFind(n)

    domains = [_resolve_domain_group(r) for r in records]
    url_hashes = [compute_canonical_url_hash(r) for r in records]
    content_hashes = [compute_content_hash(r) for r in records]
    shingles = [_char_5grams(normalize_content_text(r)) for r in records]

    neardup_pairs = _build_neardup_pairs(shingles, threshold=jaccard_threshold)

    # Always merge identical canonical URL hashes, content hashes, and char-5gram near-dups.
    by_url: Dict[str, int] = {}
    by_content: Dict[str, int] = {}
    by_domain: Dict[str, int] = {}
    for i in range(n):
        uh = url_hashes[i]
        if uh:
            if uh in by_url:
                uf_neardup.union(i, by_url[uh])
                uf_group.union(i, by_url[uh])
            else:
                by_url[uh] = i
        ch = content_hashes[i]
        if ch:
            if ch in by_content:
                uf_neardup.union(i, by_content[ch])
                uf_group.union(i, by_content[ch])
            else:
                by_content[ch] = i
        if mode in ("domain", "temporal_group") and domains[i]:
            dom = domains[i]
            if dom in by_domain:
                uf_group.union(i, by_domain[dom])
            else:
                by_domain[dom] = i

    for i, j, _sim in neardup_pairs:
        uf_neardup.union(i, j)
        uf_group.union(i, j)

    neardup_comp_id = [f"nd_{uf_neardup.find(i)}" for i in range(n)]
    groups_map: Dict[int, List[int]] = defaultdict(list)
    for i in range(n):
        groups_map[uf_group.find(i)].append(i)
    groups = list(groups_map.values())

    if mode == "temporal_group":
        assigned_idx = _temporal_group_assign(groups, records, ratios, seed)
    else:
        assigned_idx = _greedy_stratified_assign(groups, records, ratios, seed)

    split_uids: Dict[str, List[str]] = {
        name: sorted(str(records[i]["doc_uid"]) for i in assigned_idx[name])
        for name in ("train", "cal", "test")
    }

    # Machine-verifiable leakage audit certificate.
    doc_uid_sets = {s: set(split_uids[s]) for s in ("train", "cal", "test")}
    url_sets = {
        s: {url_hashes[i] for i in assigned_idx[s] if url_hashes[i]}
        for s in ("train", "cal", "test")
    }
    content_sets = {
        s: {content_hashes[i] for i in assigned_idx[s] if content_hashes[i]}
        for s in ("train", "cal", "test")
    }
    nd_sets = {
        s: {neardup_comp_id[i] for i in assigned_idx[s]}
        for s in ("train", "cal", "test")
    }
    dom_sets = {
        s: {domains[i] for i in assigned_idx[s] if domains[i]}
        for s in ("train", "cal", "test")
    }

    doc_overlap = _pairwise_cross_split_overlap(doc_uid_sets)
    url_overlap = _pairwise_cross_split_overlap(url_sets)
    content_overlap = _pairwise_cross_split_overlap(content_sets)
    nd_overlap = _pairwise_cross_split_overlap(nd_sets)
    dom_overlap = _pairwise_cross_split_overlap(dom_sets)

    # Compute exact max cross-split char-5gram Jaccard for provenance (bounded cleanly).
    split_of_idx: Dict[int, str] = {}
    for s_name, idxs in assigned_idx.items():
        for i in idxs:
            split_of_idx[i] = s_name
    max_cross_j = 0.0
    if n <= 2500:
        for i in range(n):
            si = shingles[i]
            if not si:
                continue
            sp_i = split_of_idx[i]
            for j in range(i + 1, n):
                if split_of_idx[j] == sp_i:
                    continue
                sj = shingles[j]
                if not sj:
                    continue
                inter = len(si & sj)
                if inter == 0:
                    continue
                union = len(si) + len(sj) - inter
                sim = inter / union
                if sim > max_cross_j:
                    max_cross_j = sim

    domain_enforced = mode in ("domain", "temporal_group")
    all_passed = (
        doc_overlap == 0
        and url_overlap == 0
        and content_overlap == 0
        and nd_overlap == 0
        and (dom_overlap == 0 if domain_enforced else True)
    )
    if not all_passed:
        raise RuntimeError(
            f"Leakage audit failed (doc={doc_overlap}, url={url_overlap}, content={content_overlap}, "
            f"neardup={nd_overlap}, domain={dom_overlap}, domain_enforced={domain_enforced})"
        )

    if ratios[1] > 0 and not assigned_idx["cal"]:
        raise ValueError(
            "Group split produced an empty 'cal' split; adjust ratios, seed, or domain grouping."
        )
    if ratios[2] > 0 and not assigned_idx["test"]:
        raise ValueError(
            "Group split produced an empty 'test' split; adjust ratios, seed, or domain grouping."
        )

    split_balance = {}
    for s_name in ("train", "cal", "test"):
        idxs = assigned_idx[s_name]
        split_balance[s_name] = {
            "count": len(idxs),
            "category_counts": dict(sorted(Counter(str(records[i].get("category") or "Other") for i in idxs).items())),
            "lang_counts": dict(sorted(Counter(str(records[i].get("lang") or "unknown") for i in idxs).items())),
        }

    leakage_audit: Dict[str, Any] = {
        "all_checks_passed": all_passed,
        "domain_enforced": domain_enforced,
        "doc_uid_cross_split_overlap": doc_overlap,
        "canonical_url_hash_cross_split_overlap": url_overlap,
        "content_hash_cross_split_overlap": content_overlap,
        "neardup_component_cross_split_overlap": nd_overlap,
        "domain_group_cross_split_overlap": dom_overlap,
        "max_cross_split_char5gram_jaccard": round(max_cross_j, 4) if n <= 2500 else None,
    }
    if mode == "temporal_group":
        parsed_ts = [
            _parse_record_ts(rec.get("ts"), str(rec.get("doc_uid") or f"<row_{i}>"))
            for i, rec in enumerate(records)
        ]
        max_train_ts = max((parsed_ts[i] for i in assigned_idx["train"]), default=None)
        min_cal_ts = min((parsed_ts[i] for i in assigned_idx["cal"]), default=None)
        max_cal_ts = max((parsed_ts[i] for i in assigned_idx["cal"]), default=None)
        min_test_ts = min((parsed_ts[i] for i in assigned_idx["test"]), default=None)
        overlap_train_test = (
            max_train_ts is not None and min_test_ts is not None and max_train_ts > min_test_ts
        )
        overlap_train_cal = (
            max_train_ts is not None and min_cal_ts is not None and max_train_ts > min_cal_ts
        )
        overlap_cal_test = (
            max_cal_ts is not None and min_test_ts is not None and max_cal_ts > min_test_ts
        )
        leakage_audit.update(
            {
                "max_train_ts": max_train_ts,
                "min_cal_ts": min_cal_ts,
                "max_cal_ts": max_cal_ts,
                "min_test_ts": min_test_ts,
                "temporal_overlap_train_cal": overlap_train_cal,
                "temporal_overlap_cal_test": overlap_cal_test,
                "temporal_overlap_train_test": overlap_train_test,
            }
        )

    return {
        "mode": mode,
        "seed": seed,
        "ratios": {"train": round(ratios[0], 6), "cal": round(ratios[1], 6), "test": round(ratios[2], 6)},
        "jaccard_threshold": jaccard_threshold,
        "total_items": n,
        "total_groups": len(groups),
        "neardup_edges": len(neardup_pairs),
        "splits": split_uids,
        "balance": split_balance,
        "leakage_audit": leakage_audit,
    }


def cmd_group_split(args: argparse.Namespace) -> int:
    gold_path = Path(args.gold)
    out_path = Path(args.out)
    jaccard_threshold = _validate_jaccard_threshold(args.jaccard_threshold)
    records = read_jsonl(gold_path)
    ratios = _parse_ratios(args.ratios)
    payload = build_group_splits(
        records,
        ratios=ratios,
        mode=args.mode,
        seed=args.seed,
        jaccard_threshold=jaccard_threshold,
    )
    payload["gold_sha256"] = sha256_file(gold_path)
    write_json(out_path, payload)
    audit = payload["leakage_audit"]
    print(
        f"Group-split ({args.mode}, seed={args.seed}): "
        f"train={len(payload['splits']['train'])}, cal={len(payload['splits']['cal'])}, "
        f"test={len(payload['splits']['test'])} across {payload['total_groups']} atomic groups | "
        f"leakage_audit=PASS (url={audit['canonical_url_hash_cross_split_overlap']}, "
        f"content={audit['content_hash_cross_split_overlap']}, neardup={audit['neardup_component_cross_split_overlap']}, "
        f"domain={audit['domain_group_cross_split_overlap']})"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Information Diet Manager — Blind Annotation, IAA, Gold Freeze & Zero-Leakage Split CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export-blind", help="Export shuffled blind annotation shards + private id_map.json")
    p_exp.add_argument("--input", required=True, help="Input JSONL file")
    p_exp.add_argument("--seed", type=int, default=42)
    p_exp.add_argument("--out-dir", required=True)
    p_exp.add_argument("--hide-url", action="store_true", help="Strip url and domain_group from blind shards (recommended for true blind annotation)")
    p_exp.add_argument("--overlap", type=int, default=350, help="Stratified overlap item count")
    p_exp.add_argument("--overlap-ways", type=int, default=2, help="Annotators per overlap item (default: 2)")
    p_exp.add_argument("--annotators", default="a,b,c,d", help="Comma-separated annotator IDs")
    p_exp.set_defaults(func=cmd_export_blind)

    p_iaa = sub.add_parser("iaa", help="Compute Cohen's/Fleiss' kappa, confusion matrix, and blind adjudicate.jsonl")
    p_iaa.add_argument("--inputs", nargs="+", required=True, help="Annotator JSONL files")
    p_iaa.add_argument("--out-dir", required=True)
    p_iaa.set_defaults(func=cmd_iaa)

    p_merge = sub.add_parser("merge-gold", help="Validate and freeze immutable gold.jsonl + SHA-256 sidecar")
    p_merge.add_argument("--base", nargs="+", required=True, help="Base annotator JSONL files (comma or space separated)")
    p_merge.add_argument("--adjudicated", default="", help="Resolved adjudicate JSONL file")
    p_merge.add_argument("--id-map", default="", help="Optional private id_map.json to re-attach metadata for splitting")
    p_merge.add_argument("--out", required=True, help="Output gold.jsonl path")
    p_merge.add_argument("--force", action="store_true", help="Allow overwriting existing frozen gold.jsonl")
    p_merge.set_defaults(func=cmd_merge_gold)

    p_split = sub.add_parser("group-split", help="Zero-leakage grouped splits + leakage audit certificate")
    p_split.add_argument("--gold", required=True, help="Frozen gold.jsonl path")
    p_split.add_argument("--ratios", default="0.5,0.2,0.3", help="train,cal,test ratios")
    p_split.add_argument("--mode", choices=("domain", "neardup", "temporal_group"), default="domain")
    p_split.add_argument("--seed", type=int, default=42)
    p_split.add_argument("--jaccard-threshold", type=float, default=0.70)
    p_split.add_argument("--out", required=True, help="Output splits.json path")
    p_split.set_defaults(func=cmd_group_split)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
