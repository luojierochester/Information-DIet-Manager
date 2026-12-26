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
import warnings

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
    doc_char_len: Optional[int] = None,
    lang: Optional[str] = None,
) -> float:
    """Compute a bounded nutritional reading-depth prior delta in ``[-1.0, 1.0]``.

    Missing-data semantics: if ``active_dwell_ms`` or ``max_scroll_pct`` is ``None``
    (unmeasured), returns exact neutral ``0.0`` without imputing zeros.

    Experimental length normalization: when ``doc_char_len`` is provided, expected
    reading time is scaled by an experimental reading-speed heuristic (CJK: ~400
    chars/min; Latin/default: ~1200 chars/min), clamped to ``[15s, 600s]``.

    Temporal anti-leakage: pass only telemetry recorded strictly before query time.
    """
    if revisit_count is not None:
        if isinstance(revisit_count, bool) or not isinstance(revisit_count, int) or revisit_count < 0:
            raise ValueError(f"revisit_count must be a non-negative int (not bool) or None, got {revisit_count!r}")
    if doc_char_len is not None:
        if isinstance(doc_char_len, bool) or not isinstance(doc_char_len, int) or doc_char_len < 1:
            raise ValueError(f"doc_char_len must be an int >= 1 (not bool) or None, got {doc_char_len!r}")
    if lang is not None:
        _require_clean_str(lang, "lang")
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

    if doc_char_len is None:
        expected_sec = 240.0
    else:
        lang_norm = (lang or "").strip().lower()
        is_cjk = lang_norm.startswith(("zh", "ja", "ko", "cjk"))
        chars_per_sec = (400.0 / 60.0) if is_cjk else (1200.0 / 60.0)
        expected_sec = max(15.0, min(600.0, doc_char_len / chars_per_sec))

    dwell_sec = dwell_ms / 1000.0
    dwell_c = 2.0 * min(1.0, math.log1p(dwell_sec) / math.log1p(expected_sec)) - 1.0
    scroll_c = 2.0 * (scroll_pct / 100.0) - 1.0
    revisits = 0 if revisit_count is None else revisit_count
    revisit_bonus = min(0.25, 0.10 * math.log1p(revisits))

    score = 0.6 * dwell_c + 0.4 * scroll_c + revisit_bonus
    return max(-1.0, min(1.0, score))


def compute_temporal_decay_prior(
    item_ts_ms: Optional[float],
    query_ts_ms: float,
    *,
    half_life_days: float = 30.0,
) -> float:
    """Compute exponential recency decay prior in ``[0.0, 1.0]``.

    Missing-data semantics: returns ``0.0`` if ``item_ts_ms`` is ``None``.
    Temporal anti-leakage: raises ``ValueError`` if ``item_ts_ms > query_ts_ms``.
    """
    q_ts = _require_real(query_ts_ms, "query_ts_ms")
    hl_days = _require_real(half_life_days, "half_life_days")
    if hl_days <= 0.0:
        raise ValueError(f"half_life_days must be > 0, got {hl_days}")
    if item_ts_ms is None:
        return 0.0
    i_ts = _require_real(item_ts_ms, "item_ts_ms")
    if i_ts > q_ts:
        raise ValueError(
            f"Temporal leakage rejected: item_ts_ms ({i_ts}) > query_ts_ms ({q_ts})"
        )
    age_days = (q_ts - i_ts) / 86_400_000.0
    exponent = -math.log(2.0) * (age_days / hl_days)
    if exponent < -745.0:
        return 0.0
    return min(1.0, max(0.0, math.exp(exponent)))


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
    recency_priors: Optional[Mapping[Any, float]] = None,
    alpha: float = 0.0,
    beta: float = 0.0,
    gamma: float = 0.0,
    mode: str = "multiplicative",
) -> List[Tuple[Any, float]]:
    """Fuse ranked lists with weighted Reciprocal Rank Fusion and optional priors.

    Temporal anti-leakage: ``depth_priors``, ``curation_priors``, and ``recency_priors``
    MUST be derived exclusively from interactions prior to query issuance. Scores are
    clamped to non-negative values in both ``"multiplicative"`` and ``"additive"`` modes.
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
    gamma_val = _require_real(gamma, "gamma")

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
    if recency_priors is not None and not isinstance(recency_priors, Mapping):
        raise ValueError("recency_priors must be a mapping or None")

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
        rp = _require_real(recency_priors[doc_id], f"recency_priors[{doc_id!r}]") if (recency_priors is not None and doc_id in recency_priors) else 0.0
        prior_term = alpha_val * dp + beta_val * cp + gamma_val * rp
        if mode == "multiplicative":
            score = base_score * max(0.0, 1.0 + prior_term)
        else:
            score = max(0.0, base_score + prior_term)
        fused.append((doc_id, score))

    fused.sort(key=lambda item: (-item[1], str(item[0])))
    return fused


def compute_linear_fusion(
    score_maps: Sequence[Mapping[Any, float]],
    weights: Sequence[float],
    norm: str = "minmax",
    *,
    comb_mode: str = "sum",
) -> List[Tuple[Any, float]]:
    """Score-based linear fusion (CombSUM/CombMNZ: Fox & Shaw 1994; convex combinations: Bruch et al., ACM TOIS 2024).

    Normalizes each retriever's observed scores independently using ``"minmax"``,
    ``"zscore"``, or ``"l2"`` normalization, then combines across retrievers via
    ``comb_mode="sum"`` (weighted sum) or ``comb_mode="mnz"`` (weighted sum times
    the count of retrievers returning the document). Constant-score lists
    (zero range, zero standard deviation, or zero L2 norm) normalize every entry
    in that list to ``0.0``. ``comb_mode="mnz"`` rejects ``norm="zscore"`` because
    multiplying negative z-scores by ``n_hits`` would penalize multi-retriever hits.
    """
    if not _is_seq(score_maps) or len(score_maps) == 0:
        raise ValueError("score_maps must be a non-empty sequence of mappings")
    if not _is_seq(weights) or len(weights) != len(score_maps):
        raise ValueError("weights must be a sequence matching score_maps length")
    if norm not in ("minmax", "zscore", "l2"):
        raise ValueError(f"norm must be 'minmax', 'zscore', or 'l2'; got {norm!r}")
    if comb_mode not in ("sum", "mnz"):
        raise ValueError(f"comb_mode must be 'sum' or 'mnz'; got {comb_mode!r}")
    if comb_mode == "mnz" and norm == "zscore":
        raise ValueError("comb_mode='mnz' requires non-negative normalization ('minmax' or 'l2'), not 'zscore'")

    w_vals: List[float] = []
    for i in range(len(weights)):
        w = _require_real(weights[i], f"weights[{i}]")
        if w < 0.0:
            raise ValueError(f"weights[{i}] must be >= 0, got {w}")
        w_vals.append(w)

    norm_maps: List[Dict[Any, float]] = []
    all_docs: Set[Any] = set()
    for i, smap in enumerate(score_maps):
        if not isinstance(smap, Mapping):
            raise ValueError(f"score_maps[{i}] must be a mapping")
        cleaned: Dict[Any, float] = {
            doc_id: _require_real(raw_score, f"score_maps[{i}][{doc_id!r}]")
            for doc_id, raw_score in smap.items()
        }
        all_docs.update(cleaned.keys())
        if not cleaned:
            norm_maps.append({})
            continue
        vals = list(cleaned.values())
        if norm == "minmax":
            lo = min(vals)
            hi = max(vals)
            span = hi - lo
            norm_maps.append(
                {d: ((s - lo) / span if span > 0.0 else 0.0) for d, s in cleaned.items()}
            )
        elif norm == "zscore":
            mean = math.fsum(vals) / len(vals)
            var = math.fsum((s - mean) * (s - mean) for s in vals) / len(vals)
            std = math.sqrt(var)
            norm_maps.append(
                {d: ((s - mean) / std if std > 0.0 else 0.0) for d, s in cleaned.items()}
            )
        else:
            l2_norm = math.sqrt(math.fsum(s * s for s in vals))
            nmap = {d: (s / l2_norm if l2_norm > 0.0 else 0.0) for d, s in cleaned.items()}
            if comb_mode == "mnz" and any(v < 0.0 for v in nmap.values()):
                raise ValueError(
                    f"comb_mode='mnz' with norm='l2' requires non-negative normalized scores; "
                    f"score_maps[{i}] produced a negative normalized score"
                )
            norm_maps.append(nmap)

    fused: List[Tuple[Any, float]] = []
    for doc_id in all_docs:
        weighted_sum = 0.0
        n_hits = 0
        for nmap, w in zip(norm_maps, w_vals):
            if doc_id in nmap:
                weighted_sum += w * nmap[doc_id]
                n_hits += 1
        score = weighted_sum * n_hits if comb_mode == "mnz" else weighted_sum
        fused.append((doc_id, score))

    fused.sort(key=lambda item: (-item[1], str(item[0])))
    return fused


def _require_optional_finite_or_drop(value: Any, name: str) -> Optional[float]:
    if value is None:
        return None
    if hasattr(value, "item") and not isinstance(value, bool):
        value = value.item()
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (not bool) or None, got {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out):
        return None
    return out


def normalize_tmm(
    score_map: Mapping[Any, Optional[float]],
    theoretical_min: float,
    *,
    theoretical_max: Optional[float] = None,
) -> Dict[Any, float]:
    """Normalize scores using Theoretical Minimum-Maximum scaling (Bruch et al., ACM TOIS 2024).

    Computes ``phi_TMM(s) = (s - m_t) / (M(q) - m_t)``, where ``m_t = theoretical_min``
    is the scoring function's theoretical lower bound (e.g. ``0.0`` for BM25, ``-1.0``
    for cosine similarity) and ``M(q)`` is the observed running maximum across finite
    scored documents (or ``theoretical_max`` if explicitly supplied).

    Strict drop semantics (never invents zeros):
    - ``None`` and non-finite (``NaN``, ``+Inf``, ``-Inf``) scores are dropped.
    - Returns ``{}`` when ``score_map`` is empty, has no finite entries, or has a
      non-positive denominator ``M(q) - m_t <= 0`` (e.g. all scores equal ``m_t``).
    - Constant scores strictly above ``m_t`` have ``M(q) - m_t > 0`` and cleanly
      normalize to ``1.0`` (unlike running min-max).
    - Raises ``ValueError`` if any finite score falls strictly below ``m_t`` or
      strictly above an explicit ``theoretical_max``.
    """
    if not isinstance(score_map, Mapping):
        raise ValueError("score_map must be a mapping")
    t_min = _require_real(theoretical_min, "theoretical_min")
    t_max: Optional[float] = None
    if theoretical_max is not None:
        t_max = _require_real(theoretical_max, "theoretical_max")
        if t_max < t_min:
            raise ValueError(
                f"theoretical_max ({t_max}) must be >= theoretical_min ({t_min})"
            )

    cleaned: Dict[Any, float] = {}
    for doc_id, raw_score in score_map.items():
        val = _require_optional_finite_or_drop(raw_score, f"score_map[{doc_id!r}]")
        if val is None:
            continue
        if val < t_min:
            raise ValueError(
                f"score_map[{doc_id!r}]={val} is below theoretical_min ({t_min})"
            )
        if t_max is not None and val > t_max:
            raise ValueError(
                f"score_map[{doc_id!r}]={val} exceeds theoretical_max ({t_max})"
            )
        cleaned[doc_id] = val

    if not cleaned:
        return {}

    hi = max(cleaned.values()) if t_max is None else t_max
    denom = hi - t_min
    if denom <= 0.0:
        return {}
    return {doc_id: (val - t_min) / denom for doc_id, val in cleaned.items()}


def fuse_cc_tmm(
    score_maps: Sequence[Mapping[Any, Optional[float]]],
    weights: Sequence[float],
    theoretical_mins: Sequence[float],
    *,
    theoretical_maxs: Optional[Sequence[Optional[float]]] = None,
    missing_policy: str = "zero",
) -> List[Tuple[Any, float]]:
    """Convex Combination (CC) fusion with TMM normalization (Bruch et al., ACM TOIS 2024).

    Applies ``normalize_tmm`` to each retriever's score map, drops any retriever whose
    normalized map is empty (empty input, all ``None``/non-finite, or ``M(q) <= m_t``),
    and normalizes the remaining non-negative weights to sum to ``1.0``. Returns ``[]``
    if no valid retriever with positive weight remains (never invents zero scores).

    For documents present in at least one valid retriever but absent from another valid
    retriever:
    - ``missing_policy="zero"`` (default): treats unretrieved score as the theoretical
      infimum ``m_t`` (normalized ``0.0``), matching Bruch et al. (2024) top-k union
      fusion and ``compute_linear_fusion``.
    - ``missing_policy="renormalize"``: drops absent retrievers from that document's
      convex weight denominator so no floor value is imputed.
    """
    if not _is_seq(score_maps) or len(score_maps) == 0:
        raise ValueError("score_maps must be a non-empty sequence of mappings")
    n_lists = len(score_maps)
    if not _is_seq(weights) or len(weights) != n_lists:
        raise ValueError("weights must be a sequence matching score_maps length")
    if not _is_seq(theoretical_mins) or len(theoretical_mins) != n_lists:
        raise ValueError("theoretical_mins must be a sequence matching score_maps length")
    if theoretical_maxs is not None and (
        not _is_seq(theoretical_maxs) or len(theoretical_maxs) != n_lists
    ):
        raise ValueError("theoretical_maxs must be None or match score_maps length")
    if missing_policy not in ("zero", "renormalize"):
        raise ValueError(
            f"missing_policy must be 'zero' or 'renormalize', got {missing_policy!r}"
        )

    active: List[Tuple[Dict[Any, float], float]] = []
    all_docs: Set[Any] = set()
    for i in range(n_lists):
        w = _require_real(weights[i], f"weights[{i}]")
        if w < 0.0:
            raise ValueError(f"weights[{i}] must be >= 0, got {w}")
        t_min = _require_real(theoretical_mins[i], f"theoretical_mins[{i}]")
        t_max = None if theoretical_maxs is None else theoretical_maxs[i]
        norm_map = normalize_tmm(score_maps[i], t_min, theoretical_max=t_max)
        if not norm_map or w == 0.0:
            continue
        active.append((norm_map, w))
        all_docs.update(norm_map.keys())

    if not active:
        return []

    total_w = math.fsum(w for _, w in active)
    if total_w <= 0.0:
        return []

    fused: List[Tuple[Any, float]] = []
    for doc_id in all_docs:
        w_sum = 0.0
        obs_w = 0.0
        for norm_map, w in active:
            if doc_id in norm_map:
                w_sum += w * norm_map[doc_id]
                obs_w += w
        if obs_w <= 0.0:
            continue
        denom = total_w if missing_policy == "zero" else obs_w
        fused.append((doc_id, w_sum / denom))

    fused.sort(key=lambda item: (-item[1], str(item[0])))
    return fused


def fusion_tax_pct(
    best_single: Optional[float],
    fused: Optional[float],
) -> Optional[float]:
    """Compute relative Fusion Tax percentage ``(best_single - fused) / best_single * 100``.

    Signed interpretation (aligned with Chauhan & Agarwal, 2026 diagnostic framing):
    - ``> 0.0``: fusion *degraded* relative to ``best_single`` (positive tax / loss %).
    - ``== 0.0``: fusion tied ``best_single`` (zero tax).
    - ``< 0.0``: fusion *improved* over ``best_single`` (negative tax / net gain %).

    Returns ``None`` when either input is ``None``, non-finite (``NaN``/``Inf``), or
    when ``best_single <= 0.0`` (never fabricates a zero or divides by zero).
    """
    best_val = _require_optional_finite_or_drop(best_single, "best_single")
    fused_val = _require_optional_finite_or_drop(fused, "fused")
    if best_val is None or fused_val is None or best_val <= 0.0:
        return None
    return ((best_val - fused_val) / best_val) * 100.0


def hurt_query_rate(
    per_query_fused: Mapping[Any, Optional[float]] | Sequence[Optional[float]],
    per_query_single_lists: (
        Mapping[Any, Mapping[Any, Optional[float]]]
        | Sequence[Mapping[Any, Optional[float]]]
        | Mapping[Any, Sequence[Optional[float]]]
        | Sequence[Sequence[Optional[float]]]
    ),
    *,
    tie_tol: float = 1e-12,
) -> Dict[str, Any]:
    """Compute per-query win/tie/loss ("hurt-query") diagnostics vs. best single retriever.

    Aligned with Chauhan & Agarwal (2026, ``arXiv:2610.30612``) per-query fusion
    diagnostics. For each query ``q`` with a valid finite fused score and at least
    one valid finite single-retriever score:

    - ``best_single(q) = max(valid single scores for q)``
    - ``delta(q) = fused(q) - best_single(q)`` (positive = fusion improved over best
      single; negative = fusion degraded; note the opposite sign from
      :func:`fusion_tax_pct`, where positive values denote a loss/tax)
    - ``hurt`` if ``fused(q) < best_single(q) - tie_tol``
    - ``helped`` if ``fused(q) > best_single(q) + tie_tol``
    - ``tied`` otherwise

    Supports either:
    - Mapping mode: ``per_query_fused`` is ``{qid: score}`` and
      ``per_query_single_lists`` is a non-empty mapping or sequence of ``{qid: score}``
      maps aligned by query ID (evaluated over the union of query IDs so queries
      absent from ``per_query_fused`` or all single maps are counted in ``n_skipped``).
    - Sequence mode: ``per_query_fused`` is a sequence of scores and
      ``per_query_single_lists`` is a non-empty mapping or sequence of equal-length
      score sequences.

    Missing-data semantics: queries missing a valid finite fused score or all valid
    finite single-retriever scores (``None``, ``NaN``, ``+Inf``, ``-Inf``) are skipped
    and counted in ``n_skipped`` without imputing zeros. If ``n_valid == 0``, rates
    and ``mean_delta`` are ``None``.
    """
    tol = _require_real(tie_tol, "tie_tol")
    if tol < 0.0:
        raise ValueError(f"tie_tol must be >= 0, got {tol}")

    if isinstance(per_query_single_lists, Mapping):
        if not per_query_single_lists:
            raise ValueError("per_query_single_lists must be non-empty")
        single_items: List[Tuple[str, Any]] = [
            (repr(name), val) for name, val in per_query_single_lists.items()
        ]
    elif _is_seq(per_query_single_lists):
        if len(per_query_single_lists) == 0:
            raise ValueError("per_query_single_lists must be non-empty")
        single_items = [
            (str(idx), per_query_single_lists[idx])
            for idx in range(len(per_query_single_lists))
        ]
    else:
        raise ValueError("per_query_single_lists must be a non-empty mapping or sequence")

    hurt_count = 0
    helped_count = 0
    tied_count = 0
    n_skipped = 0
    deltas: List[float] = []

    if isinstance(per_query_fused, Mapping):
        single_maps: List[Tuple[str, Mapping[Any, Optional[float]]]] = []
        ordered_qids: List[Any] = list(per_query_fused.keys())
        seen_qids: Set[Any] = set(ordered_qids)
        for label, s_obj in single_items:
            if not isinstance(s_obj, Mapping):
                raise ValueError(
                    f"per_query_single_lists[{label}] must be a mapping when per_query_fused is a mapping"
                )
            single_maps.append((label, s_obj))
            for qid in s_obj.keys():
                if qid not in seen_qids:
                    seen_qids.add(qid)
                    ordered_qids.append(qid)

        for qid in ordered_qids:
            f_val = (
                _require_optional_finite_or_drop(
                    per_query_fused[qid], f"per_query_fused[{qid!r}]"
                )
                if qid in per_query_fused
                else None
            )
            single_vals: List[float] = []
            for label, s_map in single_maps:
                if qid not in s_map:
                    continue
                sv = _require_optional_finite_or_drop(
                    s_map[qid], f"per_query_single_lists[{label}][{qid!r}]"
                )
                if sv is not None:
                    single_vals.append(sv)
            if f_val is None or not single_vals:
                n_skipped += 1
                continue
            best_s = max(single_vals)
            delta = f_val - best_s
            deltas.append(delta)
            if f_val < best_s - tol:
                hurt_count += 1
            elif f_val > best_s + tol:
                helped_count += 1
            else:
                tied_count += 1
    elif _is_seq(per_query_fused):
        n_q = len(per_query_fused)
        single_seqs: List[Tuple[str, Sequence[Optional[float]]]] = []
        for label, s_obj in single_items:
            if not _is_seq(s_obj):
                raise ValueError(
                    f"per_query_single_lists[{label}] must be a sequence when per_query_fused is a sequence"
                )
            if len(s_obj) != n_q:
                raise ValueError(
                    f"per_query_single_lists[{label}] length ({len(s_obj)}) must match per_query_fused length ({n_q})"
                )
            single_seqs.append((label, s_obj))

        for idx in range(n_q):
            f_val = _require_optional_finite_or_drop(
                per_query_fused[idx], f"per_query_fused[{idx}]"
            )
            single_vals = []
            for label, s_seq in single_seqs:
                sv = _require_optional_finite_or_drop(
                    s_seq[idx], f"per_query_single_lists[{label}][{idx}]"
                )
                if sv is not None:
                    single_vals.append(sv)
            if f_val is None or not single_vals:
                n_skipped += 1
                continue
            best_s = max(single_vals)
            delta = f_val - best_s
            deltas.append(delta)
            if f_val < best_s - tol:
                hurt_count += 1
            elif f_val > best_s + tol:
                helped_count += 1
            else:
                tied_count += 1
    else:
        raise ValueError("per_query_fused must be a mapping or sequence")

    n_valid = len(deltas)
    if n_valid == 0:
        return {
            "hurt_rate": None,
            "helped_rate": None,
            "tied_rate": None,
            "n_valid": 0,
            "n_skipped": n_skipped,
            "hurt_count": 0,
            "helped_count": 0,
            "tied_count": 0,
            "mean_delta": None,
        }

    return {
        "hurt_rate": hurt_count / n_valid,
        "helped_rate": helped_count / n_valid,
        "tied_rate": tied_count / n_valid,
        "n_valid": n_valid,
        "n_skipped": n_skipped,
        "hurt_count": hurt_count,
        "helped_count": helped_count,
        "tied_count": tied_count,
        "mean_delta": math.fsum(deltas) / n_valid,
    }


def ablate_rrf_grid(
    dev_queries: Mapping[Any, Sequence[Sequence[Any]]],
    dev_relevances: Mapping[Any, Collection[Any]],
    test_queries: Mapping[Any, Sequence[Sequence[Any]]],
    test_relevances: Mapping[Any, Collection[Any]],
    *,
    weights: Sequence[float],
    dev_depth_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    dev_curation_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    dev_recency_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    test_depth_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    test_curation_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    test_recency_priors: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    k_grid: Sequence[float] = (60.0,),
    alpha_grid: Sequence[float] = (0.0, 0.25, 0.5, 1.0),
    beta_grid: Sequence[float] = (0.0, 0.25, 0.5, 1.0),
    gamma_grid: Sequence[float] = (0.0, 0.25, 0.5),
    mode: str = "multiplicative",
    metric_k: int = 10,
    selection_metric: str = "ndcg",
    dev_graded_relevances: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    test_graded_relevances: Optional[Mapping[Any, Mapping[Any, float]]] = None,
    eval_ks: Sequence[int] = (1, 5, 10),
) -> Dict[str, Any]:
    """Tune weighted-RRF hyperparameters on dev, lock best config, evaluate on test.

    Also computes a leave-one-prior-out ablation table on the locked test split
    (``full``, ``no_depth``, ``no_curation``, ``no_recency``, ``base_rrf``).
    """
    if selection_metric not in ("ndcg", "mrr", "map", "recall", "hit"):
        raise ValueError(
            f"selection_metric must be one of ndcg/mrr/map/recall/hit, got {selection_metric!r}"
        )
    mk = _require_pos_int(metric_k, "metric_k")
    if not isinstance(dev_queries, Mapping) or not isinstance(test_queries, Mapping):
        raise ValueError("dev_queries and test_queries must be mappings of qid -> ranked_lists")
    if not dev_relevances or not test_relevances:
        raise ValueError("dev_relevances and test_relevances must be non-empty")
    ks_all = sorted({_require_pos_int(x, "eval_ks[]") for x in eval_ks} | {mk})
    k_vals = [_require_real(x, "k_grid[]") for x in k_grid]
    a_vals = [_require_real(x, "alpha_grid[]") for x in alpha_grid]
    b_vals = [_require_real(x, "beta_grid[]") for x in beta_grid]
    g_vals = [_require_real(x, "gamma_grid[]") for x in gamma_grid]
    if not k_vals or not a_vals or not b_vals or not g_vals:
        raise ValueError("All hyperparameter grids must be non-empty")

    metric_key = f"{selection_metric}@{mk}"

    def _run_split(
        queries: Mapping[Any, Sequence[Sequence[Any]]],
        relevances: Mapping[Any, Collection[Any]],
        d_priors: Optional[Mapping[Any, Mapping[Any, float]]],
        c_priors: Optional[Mapping[Any, Mapping[Any, float]]],
        r_priors: Optional[Mapping[Any, Mapping[Any, float]]],
        graded: Optional[Mapping[Any, Mapping[Any, float]]],
        k_param: float,
        alpha_param: float,
        beta_param: float,
        gamma_param: float,
    ) -> Dict[str, Any]:
        runs: Dict[Any, List[Any]] = {}
        for qid in relevances:
            if qid not in queries:
                raise ValueError(f"Query {qid!r} missing from query ranked lists")
            fused = compute_weighted_rrf(
                queries[qid],
                weights,
                k=k_param,
                depth_priors=(d_priors.get(qid) if d_priors is not None else None),
                curation_priors=(c_priors.get(qid) if c_priors is not None else None),
                recency_priors=(r_priors.get(qid) if r_priors is not None else None),
                alpha=alpha_param,
                beta=beta_param,
                gamma=gamma_param,
                mode=mode,
            )
            runs[qid] = [doc_id for doc_id, _ in fused]
        return evaluate_retrieval_run(runs, relevances, ks=ks_all, graded_relevances=graded)

    dev_sweep: List[Dict[str, Any]] = []
    best_entry: Optional[Dict[str, Any]] = None
    best_score = -math.inf

    for k_p in k_vals:
        for a_p in a_vals:
            for b_p in b_vals:
                for g_p in g_vals:
                    ev = _run_split(
                        dev_queries,
                        dev_relevances,
                        dev_depth_priors,
                        dev_curation_priors,
                        dev_recency_priors,
                        dev_graded_relevances,
                        k_p,
                        a_p,
                        b_p,
                        g_p,
                    )
                    score = ev["by_k"][mk][metric_key]
                    entry = {
                        "k": k_p,
                        "alpha": a_p,
                        "beta": b_p,
                        "gamma": g_p,
                        "dev_score": score,
                        "dev_eval": ev,
                    }
                    dev_sweep.append(entry)
                    if score is not None and score > best_score:
                        best_score = score
                        best_entry = entry

    if best_entry is None:
        raise ValueError(f"Selection metric {metric_key!r} returned None for all grid entries")

    bk = best_entry["k"]
    ba = best_entry["alpha"]
    bb = best_entry["beta"]
    bg = best_entry["gamma"]

    ablation_configs = {
        "full": (ba, bb, bg),
        "no_depth": (0.0, bb, bg),
        "no_curation": (ba, 0.0, bg),
        "no_recency": (ba, bb, 0.0),
        "base_rrf": (0.0, 0.0, 0.0),
    }
    leave_one_prior_out: Dict[str, Dict[str, Any]] = {}
    for name, (a_p, b_p, g_p) in ablation_configs.items():
        leave_one_prior_out[name] = {
            "k": bk,
            "alpha": a_p,
            "beta": b_p,
            "gamma": g_p,
            "eval": _run_split(
                test_queries,
                test_relevances,
                test_depth_priors,
                test_curation_priors,
                test_recency_priors,
                test_graded_relevances,
                bk,
                a_p,
                b_p,
                g_p,
            ),
        }

    return {
        "best_params": {"k": bk, "alpha": ba, "beta": bb, "gamma": bg, "mode": mode},
        "selection_metric": metric_key,
        "metric_k": mk,
        "best_dev_score": best_score,
        "dev_sweep": dev_sweep,
        "test_eval": leave_one_prior_out["full"]["eval"],
        "leave_one_prior_out": leave_one_prior_out,
    }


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
        if g >= 1024.0:
            raise ValueError(
                f"graded_relevance[{doc_id!r}]={g} overflows float64 exponential gain 2^g (must be < 1024.0)"
            )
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

    missing_graded_qids: List[Any] = []
    if graded_relevances is not None:
        missing_graded_qids = sorted((qid for qid in relevances if qid not in graded_relevances), key=str)
        if missing_graded_qids:
            warnings.warn(
                f"{len(missing_graded_qids)} query(ies) missing from graded_relevances; "
                f"falling back to binary relevance for NDCG: {missing_graded_qids[:5]!r}",
                UserWarning,
                stacklevel=2,
            )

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

    out: Dict[str, Any] = {
        "n_queries": len(relevances),
        "ks": cutoff_list,
        "by_k": metrics_by_k,
    }
    if graded_relevances is not None and missing_graded_qids:
        out["graded_fallback_queries"] = missing_graded_qids
    return out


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
    "ablate_rrf_grid",
    "ap_at_k",
    "compute_curation_prior",
    "compute_linear_fusion",
    "compute_reading_depth_prior",
    "compute_temporal_decay_prior",
    "compute_weighted_rrf",
    "evaluate_retrieval_run",
    "fuse_cc_tmm",
    "fusion_tax_pct",
    "hit_at_k",
    "hurt_query_rate",
    "map_at_k",
    "mrr_at_k",
    "ndcg_at_k",
    "normalize_tmm",
    "true_recall_at_k",
    "validate_zero_overlap",
]
