"""Statistical hypothesis testing, bootstrap CIs, and inter-annotator agreement.

Pure Python float64 stdlib implementation (no scipy required). Strictly rejects
bool-as-number, NaN, Inf, ragged matrices, and empty inputs, and returns ``None``
for degenerate agreement denominators (``p_e == 1.0``) rather than inventing
``0.0`` or ``NaN``.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import random
import statistics
from typing import Any, Callable, Dict, List, Optional, Tuple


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


def _require_float_list(values: Any, name: str) -> List[float]:
    if not _is_seq(values):
        raise ValueError(f"{name} must be a sequence, got {type(values).__name__}")
    if len(values) == 0:
        raise ValueError(f"{name} must be non-empty")
    return [_require_real(values[i], f"{name}[{i}]") for i in range(len(values))]


def _require_bool_list(values: Any, name: str) -> List[bool]:
    if not _is_seq(values):
        raise ValueError(f"{name} must be a sequence of bools, got {type(values).__name__}")
    if len(values) == 0:
        raise ValueError(f"{name} must be non-empty")
    out: List[bool] = []
    for i in range(len(values)):
        raw = values[i]
        if hasattr(raw, "item"):
            raw = raw.item()
        if not isinstance(raw, bool):
            raise ValueError(f"{name}[{i}] must be a bool, got {type(raw).__name__}")
        out.append(raw)
    return out


def _require_int(value: Any, name: str, *, min_value: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < min_value:
        raise ValueError(f"{name} must be an int >= {min_value} (not bool), got {value!r}")
    return value


def _percentile_linear(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def paired_bootstrap_ci(
    metric_fn: Callable[[Sequence[Any]], float],
    y_a: Sequence[Any],
    y_b: Optional[Sequence[Any]] = None,
    *,
    n_resamples: int = 10_000,
    alpha: float = 0.05,
    seed: int = 42,
) -> Dict[str, Any]:
    """Compute deterministic percentile bootstrap CI (and paired delta p-value).

    When ``y_b`` is ``None``, bootstraps ``metric_fn(y_a)``. When ``y_b`` is given,
    resamples shared indices across ``(y_a, y_b)`` and estimates ``metric_fn(y_a) - metric_fn(y_b)``
    with a Phipson-Smyth two-sided p-value against zero.
    """
    if not callable(metric_fn):
        raise ValueError("metric_fn must be callable")
    if not _is_seq(y_a) or len(y_a) == 0:
        raise ValueError("y_a must be a non-empty sequence")
    n = len(y_a)
    list_a = [y_a[i] for i in range(n)]

    list_b: Optional[List[Any]] = None
    if y_b is not None:
        if not _is_seq(y_b) or len(y_b) != n:
            raise ValueError("y_b must be a sequence with the same length as y_a")
        list_b = [y_b[i] for i in range(n)]

    r = _require_int(n_resamples, "n_resamples", min_value=1)
    alpha_f = _require_real(alpha, "alpha")
    if alpha_f <= 0.0 or alpha_f >= 1.0:
        raise ValueError(f"alpha must be strictly in (0, 1), got {alpha_f}")
    seed_i = _require_int(seed, "seed", min_value=0)

    rng = random.Random(seed_i)
    population = list(range(n))

    if list_b is None:
        estimate = _require_real(metric_fn(list_a), "metric_fn(y_a)")
        samples: List[float] = []
        for _ in range(r):
            idxs = rng.choices(population, k=n)
            sample_a = [list_a[i] for i in idxs]
            samples.append(_require_real(metric_fn(sample_a), "metric_fn(sample_a)"))
        samples.sort()
        return {
            "estimate": estimate,
            "ci_low": _percentile_linear(samples, alpha_f / 2.0),
            "ci_high": _percentile_linear(samples, 1.0 - alpha_f / 2.0),
            "alpha": alpha_f,
            "n_resamples": r,
            "std_error": statistics.pstdev(samples) if r > 1 else 0.0,
            "seed": seed_i,
        }

    est_a = _require_real(metric_fn(list_a), "metric_fn(y_a)")
    est_b = _require_real(metric_fn(list_b), "metric_fn(y_b)")
    delta = est_a - est_b

    deltas: List[float] = []
    count_le_zero = 0
    count_ge_zero = 0
    for _ in range(r):
        idxs = rng.choices(population, k=n)
        sample_a = [list_a[i] for i in idxs]
        sample_b = [list_b[i] for i in idxs]
        d = _require_real(metric_fn(sample_a), "metric_fn(sample_a)") - _require_real(
            metric_fn(sample_b), "metric_fn(sample_b)"
        )
        deltas.append(d)
        if d <= 0.0:
            count_le_zero += 1
        if d >= 0.0:
            count_ge_zero += 1

    deltas.sort()
    p_two = min(1.0, 2.0 * min((count_le_zero + 1) / (r + 1), (count_ge_zero + 1) / (r + 1)))
    return {
        "estimate_a": est_a,
        "estimate_b": est_b,
        "delta": delta,
        "ci_low": _percentile_linear(deltas, alpha_f / 2.0),
        "ci_high": _percentile_linear(deltas, 1.0 - alpha_f / 2.0),
        "p_value": p_two,
        "alpha": alpha_f,
        "n_resamples": r,
        "std_error": statistics.pstdev(deltas) if r > 1 else 0.0,
        "seed": seed_i,
    }


def _log_binom_half(n: int, k: int) -> float:
    return (
        math.lgamma(n + 1)
        - math.lgamma(k + 1)
        - math.lgamma(n - k + 1)
        - n * math.log(2.0)
    )


def mcnemar_test(correct_a: Any, correct_b: Any) -> Dict[str, Any]:
    """Run exact two-sided McNemar test via log-space binomial probabilities.

    Also reports Edwards continuity-corrected chi-square and discordant odds ratio
    (``math.inf`` if ``a_only > 0`` and ``b_only == 0``; ``None`` if both are ``0``).
    """
    a = _require_bool_list(correct_a, "correct_a")
    b = _require_bool_list(correct_b, "correct_b")
    if len(a) != len(b):
        raise ValueError(f"correct_a length ({len(a)}) != correct_b length ({len(b)})")

    both_correct = 0
    a_only = 0
    b_only = 0
    both_wrong = 0
    for ca, cb in zip(a, b):
        if ca and cb:
            both_correct += 1
        elif ca and not cb:
            a_only += 1
        elif not ca and cb:
            b_only += 1
        else:
            both_wrong += 1

    n_disc = a_only + b_only
    if n_disc == 0:
        p_exact = 1.0
        chi2_cc = 0.0
        odds_ratio: Optional[float] = None
    else:
        k_min = min(a_only, b_only)
        log_probs = [_log_binom_half(n_disc, k) for k in range(k_min + 1)]
        max_lp = max(log_probs)
        tail_prob = math.exp(max_lp) * math.fsum(math.exp(lp - max_lp) for lp in log_probs)
        p_exact = min(1.0, 2.0 * tail_prob)
        diff = abs(a_only - b_only)
        chi2_cc = ((diff - 1.0) ** 2) / n_disc if diff > 0 else 0.0
        odds_ratio = (a_only / b_only) if b_only > 0 else math.inf

    return {
        "a_only": a_only,
        "b_only": b_only,
        "both_correct": both_correct,
        "both_wrong": both_wrong,
        "n_discordant": n_disc,
        "p_value_exact": p_exact,
        "chi2_cc": chi2_cc,
        "odds_ratio": odds_ratio,
    }


def paired_permutation_test(
    scores_a: Any,
    scores_b: Any,
    *,
    n_perm: int = 10_000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Paired two-sided sign-flip permutation test.

    Uses exact enumeration over all ``2^n`` sign assignments when ``n <= 16``, and
    Monte Carlo sign flips with Phipson-Smyth correction ``(k + 1) / (R + 1)`` otherwise.
    """
    a = _require_float_list(scores_a, "scores_a")
    b = _require_float_list(scores_b, "scores_b")
    if len(a) != len(b):
        raise ValueError(f"scores_a length ({len(a)}) != scores_b length ({len(b)})")
    r = _require_int(n_perm, "n_perm", min_value=1)
    seed_i = _require_int(seed, "seed", min_value=0)

    n = len(a)
    diffs = [xa - xb for xa, xb in zip(a, b)]
    obs_sum = math.fsum(diffs)
    obs_mean = obs_sum / n
    abs_obs_sum = abs(obs_sum)
    tol = 1e-12 * max(1.0, abs_obs_sum)

    if abs_obs_sum == 0.0 and all(d == 0.0 for d in diffs):
        return {
            "observed_diff": 0.0,
            "p_value": 1.0,
            "exact": True,
            "n_permutations": 1,
            "n_samples": n,
            "seed": seed_i,
        }

    if n <= 16:
        abs_diffs = [abs(d) for d in diffs if d != 0.0]
        m = len(abs_diffs)
        # Iterate subset sums directly (exact equivalent of flipping all 2^m signs).
        total_abs = math.fsum(abs_diffs)
        target = abs_obs_sum - tol
        # Half-sums represent s = total_abs - 2 * subset_sum; count |s| >= target.
        extreme = 0
        total_flips = 1 << m
        # Build subset sums in two halves via meet-in-the-middle? For m<=16, 2^16 list is trivial (<5ms).
        subset_sums = [0.0]
        for val in abs_diffs:
            subset_sums.extend([s + val for s in subset_sums])
        for s in subset_sums:
            if abs(total_abs - 2.0 * s) >= target:
                extreme += 1
        return {
            "observed_diff": obs_mean,
            "p_value": min(1.0, extreme / total_flips),
            "exact": True,
            "n_permutations": total_flips,
            "n_samples": n,
            "seed": seed_i,
        }

    rng = random.Random(seed_i)
    abs_nz = [abs(d) for d in diffs if d != 0.0]
    extreme = 0
    target = abs_obs_sum - tol
    for _ in range(r):
        # Random sign flip for each non-zero difference.
        s = math.fsum(val if rng.getrandbits(1) else -val for val in abs_nz)
        if abs(s) >= target:
            extreme += 1
    p_val = min(1.0, (extreme + 1) / (r + 1))
    return {
        "observed_diff": obs_mean,
        "p_value": p_val,
        "exact": False,
        "n_permutations": r,
        "n_samples": n,
        "seed": seed_i,
    }


def cohens_kappa(
    labels_a: Any,
    labels_b: Any,
    weights: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute unweighted, linear-, or quadratic-weighted Cohen's kappa.

    Returns ``kappa=None`` when chance agreement ``p_e == 1.0`` (never ``0.0`` or ``NaN``).
    """
    if weights not in (None, "linear", "quadratic"):
        raise ValueError(f"weights must be None, 'linear', or 'quadratic'; got {weights!r}")
    if not _is_seq(labels_a) or not _is_seq(labels_b):
        raise ValueError("labels_a and labels_b must be sequences")
    n = len(labels_a)
    if n == 0 or n != len(labels_b):
        raise ValueError("labels_a and labels_b must be non-empty and equal length")
    a = [labels_a[i] for i in range(n)]
    b = [labels_b[i] for i in range(n)]

    categories = sorted(set(a) | set(b), key=lambda x: (type(x).__name__, str(x)))
    k = len(categories)
    cat2idx = {c: i for i, c in enumerate(categories)}
    cm = [[0] * k for _ in range(k)]
    row_totals = [0] * k
    col_totals = [0] * k
    for la, lb in zip(a, b):
        i, j = cat2idx[la], cat2idx[lb]
        cm[i][j] += 1
        row_totals[i] += 1
        col_totals[j] += 1

    if weights is None:
        p_o = math.fsum(cm[i][i] for i in range(k)) / n
        p_e = math.fsum(row_totals[i] * col_totals[i] for i in range(k)) / (n * n)
    else:
        if k == 1:
            p_o = 1.0
            p_e = 1.0
        else:
            dis_o = 0.0
            dis_e = 0.0
            scale = float(k - 1)
            for i in range(k):
                for j in range(k):
                    dist = abs(i - j) / scale
                    w = dist if weights == "linear" else dist * dist
                    dis_o += w * (cm[i][j] / n)
                    dis_e += w * ((row_totals[i] / n) * (col_totals[j] / n))
            p_o = 1.0 - dis_o
            p_e = 1.0 - dis_e

    if abs(1.0 - p_e) <= 1e-15:
        kappa: Optional[float] = None
    else:
        kappa = (p_o - p_e) / (1.0 - p_e)

    return {
        "kappa": kappa,
        "p_o": p_o,
        "p_e": p_e,
        "categories": categories,
        "confusion_matrix": cm,
        "weights": weights,
        "n_samples": n,
    }


def fleiss_kappa(ratings_matrix: Any) -> Dict[str, Any]:
    """Compute Fleiss' kappa from an ``N x K`` matrix of non-negative integer rater counts.

    Returns ``kappa=None`` when chance agreement ``p_e == 1.0`` (never ``0.0`` or ``NaN``).
    """
    if not _is_seq(ratings_matrix) or len(ratings_matrix) == 0:
        raise ValueError("ratings_matrix must be a non-empty 2D sequence")
    n_subjects = len(ratings_matrix)
    matrix: List[List[int]] = []
    n_categories: Optional[int] = None
    n_raters: Optional[int] = None

    for i in range(n_subjects):
        raw_row = ratings_matrix[i]
        if not _is_seq(raw_row) or len(raw_row) == 0:
            raise ValueError(f"ratings_matrix[{i}] must be a non-empty sequence")
        row: List[int] = []
        for j in range(len(raw_row)):
            val = raw_row[j]
            if hasattr(val, "item") and not isinstance(val, bool):
                val = val.item()
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise ValueError(
                    f"ratings_matrix[{i}][{j}] must be a non-negative int (not bool), got {val!r}"
                )
            row.append(val)
        if n_categories is None:
            n_categories = len(row)
        elif len(row) != n_categories:
            raise ValueError("ratings_matrix rows must all have the same number of categories")
        row_sum = sum(row)
        if row_sum < 2:
            raise ValueError(f"ratings_matrix[{i}] must have at least 2 raters, got {row_sum}")
        if n_raters is None:
            n_raters = row_sum
        elif row_sum != n_raters:
            raise ValueError(
                f"ratings_matrix must have equal rater counts per subject: row {i} has {row_sum} != {n_raters}"
            )
        matrix.append(row)

    assert n_categories is not None and n_raters is not None
    total_ratings = n_subjects * n_raters
    p_j = [
        math.fsum(matrix[i][j] for i in range(n_subjects)) / total_ratings
        for j in range(n_categories)
    ]
    p_i = [
        (math.fsum(cnt * cnt for cnt in row) - n_raters) / (n_raters * (n_raters - 1))
        for row in matrix
    ]
    p_bar = math.fsum(p_i) / n_subjects
    p_e = math.fsum(p * p for p in p_j)

    if abs(1.0 - p_e) <= 1e-15:
        kappa: Optional[float] = None
    else:
        kappa = (p_bar - p_e) / (1.0 - p_e)

    return {
        "kappa": kappa,
        "p_o": p_bar,
        "p_e": p_e,
        "n_subjects": n_subjects,
        "n_raters": n_raters,
        "n_categories": n_categories,
        "category_proportions": p_j,
    }


def holm_bonferroni(p_values: Any) -> List[float]:
    """Apply Holm-Bonferroni step-down family-wise error correction."""
    raw = _require_float_list(p_values, "p_values")
    m = len(raw)
    for i, p in enumerate(raw):
        if p < 0.0 or p > 1.0:
            raise ValueError(f"p_values[{i}] must be in [0.0, 1.0], got {p}")

    order = sorted(range(m), key=lambda idx: (raw[idx], idx))
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, idx in enumerate(order):
        scaled = (m - rank) * raw[idx]
        if scaled > running_max:
            running_max = scaled
        adjusted[idx] = min(1.0, running_max)
    return adjusted


__all__ = [
    "cohens_kappa",
    "fleiss_kappa",
    "holm_bonferroni",
    "mcnemar_test",
    "paired_bootstrap_ci",
    "paired_permutation_test",
]
