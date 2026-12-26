"""Retrieval fusion priors, exact IR evaluation metrics, and zero-overlap auditing.

Pure Python float64 stdlib implementation.

Temporal Anti-Leakage Note:
    When evaluating retrieval with ``compute_reading_depth_prior`` or
    ``compute_curation_prior`` inside ``compute_weighted_rrf``, every behavioral
    signal (dwell, scroll, revisits, stars, digestion overrides) MUST come from
    events recorded strictly BEFORE the query timestamp. Never feed post-query
    clicks or future curations into a retrieval ranking evaluation.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import unicodedata
from urllib.parse import unquote_plus

VALID_DIGESTION_OVERRIDES = frozenset({"deep", "dismissed"})
VALID_RRF_MODES = ("multiplicative", "additive")

_ASCII_ALNUM_RE = re.compile(r"[a-z0-9]{2,}")
_ASCII_ALPHA_SEG_RE = re.compile(r"[a-z]{2,}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+")


def _is_seq(value: Any) -> bool:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        return False
    return isinstance(value, Sequence) or (hasattr(value, "__len__") and hasattr(value, "__getitem__"))


def _require_real(value: Any, name: str) -> float:
    if hasattr(value, "item") and not isinstance(value, bool):
        value = value.item()
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite real number (not bool), got {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return out


def _require_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def _require_pos_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an int >= 1 (not bool), got {value!r}")
    return value


def _require_clean_str(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a str, got {type(value).__name__}")
    for idx, ch in enumerate(value):
        cp = ord(ch)
        if cp == 0:
            raise ValueError(f"{name} contains a null byte at index {idx}")
        if 0xD800 <= cp <= 0xDFFF:
            raise ValueError(f"{name} contains a lone UTF-16 surrogate at index {idx}")
    return value


def compute_reading_depth_prior(
    active_dwell_ms: Optional[float],
    max_scroll_pct: Optional[float],
    revisit_count: Optional[int] = 0,
) -> float:
    """Compute a bounded nutritional reading-depth prior delta in ``[-1.0, 1.0]``.

    Missing-data semantics: if ``active_dwell_ms`` or ``max_scroll_pct`` is ``None``
    (unmeasured), returns exact neutral ``0.0`` without imputing zeros.

    Temporal anti-leakage: pass only telemetry recorded strictly before query time.
    """
    if revisit_count is not None:
        if isinstance(revisit_count, bool) or not isinstance(revisit_count, int) or revisit_count < 0:
            raise ValueError(f"revisit_count must be a non-negative int (not bool) or None, got {revisit_count!r}")
    if active_dwell_ms is None or max_scroll_pct is None:
        # Validate the non-None sibling so corrupt values are still caught.
        if active_dwell_ms is not None:
            d = _require_real(active_dwell_ms, "active_dwell_ms")
            if d < 0.0:
                raise ValueError(f"active_dwell_ms must be >= 0, got {d}")
        if max_scroll_pct is not None:
            s = _require_real(max_scroll_pct, "max_scroll_pct")
            if s < 0.0 or s > 100.0:
                raise ValueError(f"max_scroll_pct must be in [0, 100], got {s}")
        return 0.0

    dwell_ms = _require_real(active_dwell_ms, "active_dwell_ms")
    scroll_pct = _require_real(max_scroll_pct, "max_scroll_pct")
    if dwell_ms < 0.0:
        raise ValueError(f"active_dwell_ms must be >= 0, got {dwell_ms}")
    if scroll_pct < 0.0 or scroll_pct > 100.0:
        raise ValueError(f"max_scroll_pct must be in [0, 100], got {scroll_pct}")

    dwell_sec = dwell_ms / 1000.0
    dwell_c = 2.0 * min(1.0, math.log1p(dwell_sec) / math.log1p(240.0)) - 1.0
    scroll_c = 2.0 * (scroll_pct / 100.0) - 1.0
    revisits = 0 if revisit_count is None else revisit_count
    revisit_bonus = min(0.25, 0.10 * math.log1p(revisits))

    score = 0.6 * dwell_c + 0.4 * scroll_c + revisit_bonus
    return max(-1.0, min(1.0, score))


def compute_curation_prior(
    starred: bool = False,
    digestion_override: Optional[str] = None,
) -> float:
    """Compute human curation prior: ``+1.0`` starred/deep, ``-1.0`` dismissed, else ``0.0``.

    Temporal anti-leakage: use only curation states recorded strictly before query time.
    """
    is_starred = _require_bool(starred, "starred")
    if digestion_override is not None:
        if not isinstance(digestion_override, str) or digestion_override not in VALID_DIGESTION_OVERRIDES:
            raise ValueError(
                f"digestion_override must be None or one of {sorted(VALID_DIGESTION_OVERRIDES)}, "
                f"got {digestion_override!r}"
            )
    if digestion_override == "dismissed":
        return -1.0
    if is_starred or digestion_override == "deep":
        return 1.0
    return 0.0


def compute_weighted_rrf(
    ranked_lists: Sequence[Sequence[Any]],
    weights: Sequence[float],
    *,
    k: float = 60.0,
    depth_priors: Optional[Mapping[Any, float]] = None,
    curation_priors: Optional[Mapping[Any, float]] = None,
    alpha: float = 0.0,
    beta: float = 0.0,
    mode: str = "multiplicative",
) -> List[Tuple[Any, float]]:
    """Fuse ranked lists with weighted Reciprocal Rank Fusion and optional priors.

    Temporal anti-leakage: ``depth_priors`` and ``curation_priors`` MUST be derived
    exclusively from interactions prior to query issuance. Scores are clamped to
    non-negative values in both ``"multiplicative"`` and ``"additive"`` modes.
    """
    if not _is_seq(ranked_lists) or len(ranked_lists) == 0:
        raise ValueError("ranked_lists must be a non-empty sequence of ranked lists")
    if not _is_seq(weights) or len(weights) != len(ranked_lists):
        raise ValueError("weights must be a sequence matching ranked_lists length")
    if mode not in VALID_RRF_MODES:
        raise ValueError(f"mode must be one of {VALID_RRF_MODES}, got {mode!r}")

    k_val = _require_real(k, "k")
    if k_val <= 0.0:
        raise ValueError(f"k must be > 0, got {k_val}")
    alpha_val = _require_real(alpha, "alpha")
    beta_val = _require_real(beta, "beta")

    w_vals: List[float] = []
    for i in range(len(weights)):
        w = _require_real(weights[i], f"weights[{i}]")
        if w < 0.0:
            raise ValueError(f"weights[{i}] must be >= 0, got {w}")
        w_vals.append(w)

    if depth_priors is not None and not isinstance(depth_priors, Mapping):
        raise ValueError("depth_priors must be a mapping or None")
    if curation_priors is not None and not isinstance(curation_priors, Mapping):
        raise ValueError("curation_priors must be a mapping or None")

    rrf_scores: Dict[Any, float] = {}
    for list_idx, (rlist, w) in enumerate(zip(ranked_lists, w_vals)):
        if not _is_seq(rlist):
            raise ValueError(f"ranked_lists[{list_idx}] must be a sequence")
        seen: Set[Any] = set()
        for rank_0 in range(len(rlist)):
            doc_id = rlist[rank_0]
            if doc_id in seen:
                raise ValueError(f"Duplicate doc_id {doc_id!r} in ranked_lists[{list_idx}]")
            seen.add(doc_id)
            rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + w / (k_val + rank_0 + 1)

    fused: List[Tuple[Any, float]] = []
    for doc_id, base_score in rrf_scores.items():
        dp = _require_real(depth_priors[doc_id], f"depth_priors[{doc_id!r}]") if (depth_priors is not None and doc_id in depth_priors) else 0.0
        cp = _require_real(curation_priors[doc_id], f"curation_priors[{doc_id!r}]") if (curation_priors is not None and doc_id in curation_priors) else 0.0
        if mode == "multiplicative":
            score = base_score * max(0.0, 1.0 + alpha_val * dp + beta_val * cp)
        else:
            score = max(0.0, base_score + alpha_val * dp + beta_val * cp)
        fused.append((doc_id, score))

    fused.sort(key=lambda item: (-item[1], str(item[0])))
    return fused


def _validate_retrieved(retrieved: Sequence[Any], k: int) -> List[Any]:
    _require_pos_int(k, "k")
    if not _is_seq(retrieved):
        raise ValueError("retrieved must be a sequence of doc IDs")
    out: List[Any] = []
    seen: Set[Any] = set()
    for i in range(len(retrieved)):
        doc_id = retrieved[i]
        if doc_id in seen:
            raise ValueError(f"Duplicate doc_id {doc_id!r} in retrieved list")
        seen.add(doc_id)
        out.append(doc_id)
    return out


def _validate_relevant_set(relevant: Collection[Any]) -> Set[Any]:
    if isinstance(relevant, (str, bytes, bytearray, Mapping)):
        raise ValueError("relevant must be a collection of doc IDs (not str/bytes/mapping)")
    return set(relevant)


def true_recall_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> Optional[float]:
    """Return ``|retrieved[:k] & relevant| / |relevant|`` (``None`` if no relevant docs)."""
    docs = _validate_retrieved(retrieved, k)
    rel = _validate_relevant_set(relevant)
    if not rel:
        return None
    hits = sum(1 for d in docs[:k] if d in rel)
    return hits / len(rel)


def hit_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> Optional[float]:
    """Return ``1.0`` if any relevant doc appears in top-``k``, else ``0.0`` (``None`` if empty relevant)."""
    docs = _validate_retrieved(retrieved, k)
    rel = _validate_relevant_set(relevant)
    if not rel:
        return None
    return 1.0 if any(d in rel for d in docs[:k]) else 0.0


def mrr_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> Optional[float]:
    """Return reciprocal rank of the first relevant doc within top-``k`` (``None`` if empty relevant)."""
    docs = _validate_retrieved(retrieved, k)
    rel = _validate_relevant_set(relevant)
    if not rel:
        return None
    for rank_0, doc_id in enumerate(docs[:k]):
        if doc_id in rel:
            return 1.0 / (rank_0 + 1)
    return 0.0


def ndcg_at_k(
    retrieved: Sequence[Any],
    graded_relevance: Mapping[Any, float],
    k: int,
) -> Optional[float]:
    """Compute graded NDCG@k using exponential gain ``(2^rel - 1) / log2(rank + 1)``.

    Returns ``None`` when ``IDCG@k == 0.0`` (no positive-relevance documents).
    """
    docs = _validate_retrieved(retrieved, k)
    if not isinstance(graded_relevance, Mapping):
        raise ValueError("graded_relevance must be a mapping of doc_id -> grade")
    grades: Dict[Any, float] = {}
    for doc_id, raw_grade in graded_relevance.items():
        g = _require_real(raw_grade, f"graded_relevance[{doc_id!r}]")
        if g < 0.0:
            raise ValueError(f"graded_relevance[{doc_id!r}] must be >= 0, got {g}")
        grades[doc_id] = g

    ideal_grades = sorted(grades.values(), reverse=True)[:k]
    idcg = math.fsum(((2.0 ** g) - 1.0) / math.log2(i + 2) for i, g in enumerate(ideal_grades) if g > 0.0)
    if idcg <= 0.0:
        return None
    dcg = math.fsum(
        ((2.0 ** grades[d]) - 1.0) / math.log2(i + 2)
        for i, d in enumerate(docs[:k])
        if d in grades and grades[d] > 0.0
    )
    return dcg / idcg


def ap_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> Optional[float]:
    """Compute Average Precision@k normalized by ``min(|relevant|, k)``.

    Returns ``None`` if ``relevant`` is empty.
    """
    docs = _validate_retrieved(retrieved, k)
    rel = _validate_relevant_set(relevant)
    if not rel:
        return None
    hits = 0
    prec_sum = 0.0
    for rank_0, doc_id in enumerate(docs[:k]):
        if doc_id in rel:
            hits += 1
            prec_sum += hits / (rank_0 + 1)
    return prec_sum / min(len(rel), k)


def map_at_k(
    runs: Mapping[Any, Sequence[Any]],
    relevances: Mapping[Any, Collection[Any]],
    k: int,
) -> Optional[float]:
    """Compute Mean Average Precision@k across queries with non-empty relevant sets."""
    _require_pos_int(k, "k")
    if not isinstance(runs, Mapping) or not isinstance(relevances, Mapping):
        raise ValueError("runs and relevances must be mappings")
    vals: List[float] = []
    for qid, rel in relevances.items():
        if qid not in runs:
            raise ValueError(f"Query {qid!r} missing from runs")
        score = ap_at_k(runs[qid], rel, k)
        if score is not None:
            vals.append(score)
    if not vals:
        return None
    return math.fsum(vals) / len(vals)


def evaluate_retrieval_run(
    runs: Mapping[Any, Sequence[Any]],
    relevances: Mapping[Any, Collection[Any]],
    *,
    ks: Sequence[int] = (1, 5, 10),
    graded_relevances: Optional[Mapping[Any, Mapping[Any, float]]] = None,
) -> Dict[str, Any]:
    """Evaluate a multi-query retrieval run across cutoffs ``ks`` without fabricating gaps."""
    if not isinstance(runs, Mapping) or not isinstance(relevances, Mapping):
        raise ValueError("runs and relevances must be mappings")
    if not relevances:
        raise ValueError("relevances must be non-empty")
    if not _is_seq(ks) or len(ks) == 0:
        raise ValueError("ks must be a non-empty sequence of positive ints")
    cutoff_list = sorted({_require_pos_int(k, "ks[]") for k in ks})

    for qid in relevances:
        if qid not in runs:
            raise ValueError(f"Query {qid!r} missing from runs")

    metrics_by_k: Dict[int, Dict[str, Any]] = {}
    for k in cutoff_list:
        recalls: List[float] = []
        hits: List[float] = []
        mrrs: List[float] = []
        aps: List[float] = []
        ndcgs: List[float] = []
        for qid, rel in relevances.items():
            ret = runs[qid]
            r = true_recall_at_k(ret, rel, k)
            h = hit_at_k(ret, rel, k)
            m = mrr_at_k(ret, rel, k)
            a = ap_at_k(ret, rel, k)
            if r is not None:
                recalls.append(r)
            if h is not None:
                hits.append(h)
            if m is not None:
                mrrs.append(m)
            if a is not None:
                aps.append(a)
            if graded_relevances is not None and qid in graded_relevances:
                n_val = ndcg_at_k(ret, graded_relevances[qid], k)
            else:
                rel_set = _validate_relevant_set(rel)
                n_val = ndcg_at_k(ret, {d: 1.0 for d in rel_set}, k)
            if n_val is not None:
                ndcgs.append(n_val)

        metrics_by_k[k] = {
            f"recall@{k}": (math.fsum(recalls) / len(recalls)) if recalls else None,
            f"hit@{k}": (math.fsum(hits) / len(hits)) if hits else None,
            f"mrr@{k}": (math.fsum(mrrs) / len(mrrs)) if mrrs else None,
            f"map@{k}": (math.fsum(aps) / len(aps)) if aps else None,
            f"ndcg@{k}": (math.fsum(ndcgs) / len(ndcgs)) if ndcgs else None,
            "n_queries_evaluated": len(recalls),
            "n_queries_ndcg": len(ndcgs),
        }

    return {
        "n_queries": len(relevances),
        "ks": cutoff_list,
        "by_k": metrics_by_k,
    }


def _decode_url_iteratively(raw_url: str, max_passes: int = 3) -> str:
    cur = raw_url
    for _ in range(max_passes):
        nxt = unquote_plus(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _extract_overlap_features(text: str) -> Dict[str, Set[str]]:
    norm = unicodedata.normalize("NFKC", text).lower()
    ascii_alnum = set(_ASCII_ALNUM_RE.findall(norm))
    ascii_alpha_segs = set(_ASCII_ALPHA_SEG_RE.findall(norm))
    ascii_tokens = ascii_alnum | ascii_alpha_segs

    cjk_uni: Set[str] = set()
    cjk_bi: Set[str] = set()
    cjk_tri: Set[str] = set()
    for match in _CJK_RUN_RE.finditer(norm):
        run = match.group(0)
        for ch in run:
            cjk_uni.add(ch)
        for i in range(len(run) - 1):
            cjk_bi.add(run[i : i + 2])
        for i in range(len(run) - 2):
            cjk_tri.add(run[i : i + 3])

    return {
        "norm": {norm},
        "ascii_tokens": ascii_tokens,
        "cjk_unigrams": cjk_uni,
        "cjk_bigrams": cjk_bi,
        "cjk_trigrams": cjk_tri,
    }


def validate_zero_overlap(query: str, doc: Mapping[str, Any]) -> Dict[str, Any]:
    """Audit a ``(query, doc)`` pair for zero lexical overlap across title, text, and URL.

    URL-decodes ``doc["url"]`` iteratively (up to 3 passes) and applies NFKC + lowercase
    normalization. Detects:
    - ASCII tokens of length >= 2 (including alpha segments split out of compounds like
      ``66coffee01`` and ``Bauhaus_Architecture``).
    - Substring leaks for query ASCII tokens of length >= 4 inside any field.
    - CJK unigrams, bigrams, and trigrams.
    """
    q_clean = _require_clean_str(query, "query")
    if not isinstance(doc, Mapping):
        raise ValueError(f"doc must be a mapping, got {type(doc).__name__}")

    title_raw = doc.get("title")
    text_raw = doc.get("text")
    url_raw = doc.get("url")
    title = "" if title_raw is None else _require_clean_str(title_raw, "doc.title")
    text = "" if text_raw is None else _require_clean_str(text_raw, "doc.text")
    url = "" if url_raw is None else _require_clean_str(url_raw, "doc.url")
    decoded_url = _decode_url_iteratively(url)

    q_feat = _extract_overlap_features(q_clean)
    q_tokens = q_feat["ascii_tokens"]
    q_sub_candidates = sorted(tok for tok in q_tokens if len(tok) >= 4)

    field_texts = {
        "title": title,
        "text": text,
        "url": decoded_url,
    }
    overlaps: Dict[str, Dict[str, List[str]]] = {}
    has_overlap = False
    for fname, ftext in field_texts.items():
        f_feat = _extract_overlap_features(ftext)
        f_norm = next(iter(f_feat["norm"]))
        tok_hits = sorted(q_tokens & f_feat["ascii_tokens"])
        sub_hits = sorted(tok for tok in q_sub_candidates if tok in f_norm and tok not in tok_hits)
        uni_hits = sorted(q_feat["cjk_unigrams"] & f_feat["cjk_unigrams"])
        bi_hits = sorted(q_feat["cjk_bigrams"] & f_feat["cjk_bigrams"])
        tri_hits = sorted(q_feat["cjk_trigrams"] & f_feat["cjk_trigrams"])
        if tok_hits or sub_hits or uni_hits or bi_hits or tri_hits:
            has_overlap = True
        overlaps[fname] = {
            "ascii_tokens": tok_hits,
            "ascii_substrings": sub_hits,
            "cjk_unigrams": uni_hits,
            "cjk_bigrams": bi_hits,
            "cjk_trigrams": tri_hits,
        }

    return {
        "is_clean": not has_overlap,
        "has_overlap": has_overlap,
        "decoded_url": decoded_url,
        "overlaps": overlaps,
    }


__all__ = [
    "VALID_DIGESTION_OVERRIDES",
    "VALID_RRF_MODES",
    "ap_at_k",
    "compute_curation_prior",
    "compute_reading_depth_prior",
    "compute_weighted_rrf",
    "evaluate_retrieval_run",
    "hit_at_k",
    "map_at_k",
    "mrr_at_k",
    "ndcg_at_k",
    "true_recall_at_k",
    "validate_zero_overlap",
]
