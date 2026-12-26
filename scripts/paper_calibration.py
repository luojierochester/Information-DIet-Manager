"""Calibration, selective classification, budget-matched routing, and Pareto analysis.

Pure Python float64 stdlib implementation (accepts standard sequences as well
as numpy arrays seamlessly without requiring numpy or scipy).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import math
from pathlib import Path
import random
import statistics
import sys
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.hyh.adaptive_routing import (  # noqa: E402
    CANONICAL_LABEL2ID,
    CANONICAL_LABELS,
    RoutingCalibrationConfig,
    VALID_UNCERTAINTY_METHODS,
    softmax_temperature,
    uncertainty_score,
)

_BETA_MIN = 0.05
_BETA_MAX = 20.0
_GOLDEN_RATIO = (math.sqrt(5.0) - 1.0) / 2.0


class TemperatureScalingResult(NamedTuple):
    temperature: float
    val_nll_before: float
    val_nll_after: float
    converged: bool
    iterations: int


def _is_seq(value: Any) -> bool:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        return False
    return isinstance(value, Sequence) or hasattr(value, "__len__") and hasattr(value, "__getitem__")


def _to_float_list(values: Any, name: str) -> List[float]:
    if not _is_seq(values):
        raise ValueError(f"{name} must be a sequence, got {type(values).__name__}")
    out: List[float] = []
    for i in range(len(values)):
        raw = values[i]
        if hasattr(raw, "item") and not isinstance(raw, bool):
            raw = raw.item()
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{name}[{i}] must be a real number (not bool), got {type(raw).__name__}")
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError(f"{name}[{i}] must be finite, got {raw!r}")
        out.append(val)
    if not out:
        raise ValueError(f"{name} must be non-empty")
    return out


def _to_matrix(rows: Any, name: str) -> List[List[float]]:
    if not _is_seq(rows):
        raise ValueError(f"{name} must be a 2D sequence, got {type(rows).__name__}")
    if len(rows) == 0:
        raise ValueError(f"{name} must be non-empty")
    matrix: List[List[float]] = []
    width: Optional[int] = None
    for i in range(len(rows)):
        row = _to_float_list(rows[i], f"{name}[{i}]")
        if width is None:
            width = len(row)
        elif len(row) != width:
            raise ValueError(f"{name} must be rectangular: row {i} has length {len(row)} != {width}")
        matrix.append(row)
    return matrix


def _to_prob_matrix(probs: Any, name: str = "probs") -> List[List[float]]:
    matrix = _to_matrix(probs, name)
    for i, row in enumerate(matrix):
        for j, p in enumerate(row):
            if p < 0.0 or p > 1.0:
                raise ValueError(f"{name}[{i}][{j}] must be in [0.0, 1.0], got {p}")
        total = math.fsum(row)
        if abs(total - 1.0) > 1e-5:
            raise ValueError(f"{name}[{i}] must sum to 1.0 within 1e-5, got {total}")
    return matrix


def _to_class_indices(labels: Any, n_classes: int, name: str = "labels") -> List[int]:
    if not _is_seq(labels):
        raise ValueError(f"{name} must be a sequence, got {type(labels).__name__}")
    if len(labels) == 0:
        raise ValueError(f"{name} must be non-empty")
    out: List[int] = []
    for i in range(len(labels)):
        raw = labels[i]
        if hasattr(raw, "item") and not isinstance(raw, bool):
            raw = raw.item()
        if isinstance(raw, str):
            if raw not in CANONICAL_LABEL2ID:
                raise ValueError(f"{name}[{i}] unknown canonical label: {raw!r}")
            idx = CANONICAL_LABEL2ID[raw]
        elif not isinstance(raw, bool) and isinstance(raw, int):
            idx = raw
        else:
            raise ValueError(f"{name}[{i}] must be an int class index or canonical label str, got {raw!r}")
        if idx < 0 or idx >= n_classes:
            raise ValueError(f"{name}[{i}]={idx} out of range [0, {n_classes - 1}]")
        out.append(idx)
    return out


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


def _require_pos_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite real number, got {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out) or out <= 0.0:
        raise ValueError(f"{name} must be > 0 and finite, got {value!r}")
    return out


def _require_nonneg_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a non-negative finite real number, got {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out) or out < 0.0:
        raise ValueError(f"{name} must be >= 0 and finite, got {value!r}")
    return out


def _require_int(value: Any, name: str, *, min_value: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < min_value:
        raise ValueError(f"{name} must be an int >= {min_value} (not bool), got {value!r}")
    return value


def _nll_grad_hess_beta(
    logits: Sequence[Sequence[float]],
    labels: Sequence[int],
    beta: float,
) -> Tuple[float, float, float]:
    n = len(logits)
    inv_n = 1.0 / n
    total_nll = 0.0
    total_grad = 0.0
    total_hess = 0.0
    for row, y in zip(logits, labels):
        m = max(row)
        shifted = [beta * (x - m) for x in row]
        exps = [0.0 if s < -745.0 else math.exp(s) for s in shifted]
        denom = math.fsum(exps)
        log_denom = math.log(denom)
        total_nll += log_denom - shifted[y]

        probs = [e / denom for e in exps]
        d_row = [x - m for x in row]
        mean_d = math.fsum(p * d for p, d in zip(probs, d_row))
        var_d = math.fsum(p * (d - mean_d) * (d - mean_d) for p, d in zip(probs, d_row))
        total_grad += mean_d - d_row[y]
        total_hess += var_d
    return total_nll * inv_n, total_grad * inv_n, total_hess * inv_n


def _golden_section_min(
    logits: Sequence[Sequence[float]],
    labels: Sequence[int],
    lo: float = _BETA_MIN,
    hi: float = _BETA_MAX,
    tol: float = 1e-9,
    max_evals: int = 200,
) -> Tuple[float, float, int, bool]:
    def _obj(b: float) -> float:
        return _nll_grad_hess_beta(logits, labels, b)[0]

    a, b = lo, hi
    c = b - _GOLDEN_RATIO * (b - a)
    d = a + _GOLDEN_RATIO * (b - a)
    fc = _obj(c)
    fd = _obj(d)
    evals = 2
    while (b - a) > tol and evals < max_evals:
        if fc <= fd:
            b, d, fd = d, c, fc
            c = b - _GOLDEN_RATIO * (b - a)
            fc = _obj(c)
        else:
            a, c, fc = c, d, fd
            d = a + _GOLDEN_RATIO * (b - a)
            fd = _obj(d)
        evals += 1

    best_beta = c if fc <= fd else d
    best_val = fc if fc <= fd else fd
    for endpoint in (lo, hi):
        val = _obj(endpoint)
        evals += 1
        if val < best_val:
            best_beta, best_val = endpoint, val
    return best_beta, best_val, evals, (b - a) <= tol


def fit_temperature_scaling(
    val_logits: Any,
    val_labels: Any,
    *,
    beta_min: float = _BETA_MIN,
    beta_max: float = _BETA_MAX,
    max_iter: int = 100,
    tol: float = 1e-10,
) -> TemperatureScalingResult:
    """Fit convex temperature scaling via inverse temperature ``beta = 1 / T``.

    Uses damped Newton-Raphson with Armijo backtracking on ``[beta_min, beta_max]``
    (default ``[0.05, 20.0]``), safeguarded by Golden-Section search if curvature
    flattens or Newton does not converge. Returns a ``TemperatureScalingResult``
    unpackable as ``(temperature, val_nll_before, val_nll_after, converged, iterations)``.
    """
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError("val_logits must have at least 2 classes for temperature scaling")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(logits) != len(labels):
        raise ValueError(f"val_logits length ({len(logits)}) != val_labels length ({len(labels)})")

    b_min = _require_pos_float(beta_min, "beta_min")
    b_max = _require_pos_float(beta_max, "beta_max")
    if b_min >= b_max:
        raise ValueError(f"beta_min ({b_min}) must be < beta_max ({b_max})")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    nll_before, _, _ = _nll_grad_hess_beta(logits, labels, 1.0)
    beta = min(max(1.0, b_min), b_max)
    converged = False
    iters = 0

    f_cur, g_cur, h_cur = _nll_grad_hess_beta(logits, labels, beta)
    for it in range(1, max_it + 1):
        iters = it
        at_lo = beta <= b_min + 1e-12 and g_cur >= 0.0
        at_hi = beta >= b_max - 1e-12 and g_cur <= 0.0
        if abs(g_cur) <= grad_tol or at_lo or at_hi:
            converged = True
            break

        if h_cur <= 1e-14 or not math.isfinite(h_cur):
            break

        direction = -g_cur / h_cur
        step = 1.0
        accepted = False
        while step >= 1e-8:
            cand = min(max(beta + step * direction, b_min), b_max)
            delta = cand - beta
            if abs(delta) <= 1e-14:
                break
            f_cand, g_cand, h_cand = _nll_grad_hess_beta(logits, labels, cand)
            if f_cand <= f_cur + 1e-4 * g_cur * delta:
                beta, f_cur, g_cur, h_cur = cand, f_cand, g_cand, h_cand
                accepted = True
                if abs(delta) <= grad_tol:
                    converged = True
                break
            step *= 0.5

        if converged:
            break
        if not accepted:
            break

    if not converged:
        gs_beta, gs_nll, gs_evals, gs_converged = _golden_section_min(logits, labels, lo=b_min, hi=b_max)
        iters += gs_evals
        if gs_nll < f_cur:
            beta, f_cur = gs_beta, gs_nll
        converged = gs_converged

    if f_cur > nll_before:
        beta = 1.0
        f_cur = nll_before

    return TemperatureScalingResult(
        temperature=1.0 / beta,
        val_nll_before=nll_before,
        val_nll_after=f_cur,
        converged=converged,
        iterations=iters,
    )


def fit_tier0_rule_priors(
    val_rule_hits: Sequence[Optional[str]],
    val_correct: Sequence[bool],
    *,
    alpha: float = 2.0,
    beta: float = 2.0,
) -> Dict[str, float]:
    """Fit Beta-smoothed empirical rule precision strictly on ``val_cal``."""
    if not _is_seq(val_rule_hits):
        raise ValueError("val_rule_hits must be a sequence")
    if len(val_rule_hits) == 0:
        raise ValueError("val_rule_hits must be non-empty")
    correct = _require_bool_list(val_correct, "val_correct")
    if len(val_rule_hits) != len(correct):
        raise ValueError(
            f"val_rule_hits length ({len(val_rule_hits)}) != val_correct length ({len(correct)})"
        )
    a = _require_pos_float(alpha, "alpha")
    b = _require_pos_float(beta, "beta")

    totals: Dict[str, int] = {}
    hits: Dict[str, int] = {}
    for i in range(len(val_rule_hits)):
        key = val_rule_hits[i]
        if key is None:
            continue
        if not isinstance(key, str):
            raise ValueError(f"val_rule_hits[{i}] must be a str or None, got {type(key).__name__}")
        cleaned = key.strip()
        if not cleaned:
            continue
        totals[cleaned] = totals.get(cleaned, 0) + 1
        if correct[i]:
            hits[cleaned] = hits.get(cleaned, 0) + 1

    return {
        rule: (hits.get(rule, 0) + a) / (count + a + b)
        for rule, count in sorted(totals.items())
    }


def nll(probs_or_logits: Any, labels: Any, *, from_logits: bool = False) -> float:
    """Compute mean negative log-likelihood from probabilities or raw logits."""
    if not isinstance(from_logits, bool):
        raise ValueError("from_logits must be a bool")
    if from_logits:
        logits = _to_matrix(probs_or_logits, "logits")
        idx_labels = _to_class_indices(labels, len(logits[0]), "labels")
        if len(logits) != len(idx_labels):
            raise ValueError("logits and labels lengths must match")
        return _nll_grad_hess_beta(logits, idx_labels, 1.0)[0]

    probs = _to_prob_matrix(probs_or_logits, "probs")
    idx_labels = _to_class_indices(labels, len(probs[0]), "labels")
    if len(probs) != len(idx_labels):
        raise ValueError("probs and labels lengths must match")
    eps = 1e-15
    total = math.fsum(-math.log(max(row[y], eps)) for row, y in zip(probs, idx_labels))
    return total / len(probs)


def brier_score(probs: Any, labels: Any) -> float:
    """Compute multiclass Brier score in ``[0.0, 2.0]``."""
    matrix = _to_prob_matrix(probs, "probs")
    idx_labels = _to_class_indices(labels, len(matrix[0]), "labels")
    if len(matrix) != len(idx_labels):
        raise ValueError("probs and labels lengths must match")
    total = 0.0
    for row, y in zip(matrix, idx_labels):
        for c, p in enumerate(row):
            target = 1.0 if c == y else 0.0
            diff = p - target
            total += diff * diff
    return total / len(matrix)


def _confidences_and_correct(probs: Any, labels: Any) -> Tuple[List[float], List[bool]]:
    matrix = _to_prob_matrix(probs, "probs")
    idx_labels = _to_class_indices(labels, len(matrix[0]), "labels")
    if len(matrix) != len(idx_labels):
        raise ValueError("probs and labels lengths must match")
    confs: List[float] = []
    correct: List[bool] = []
    for row, y in zip(matrix, idx_labels):
        pred = max(range(len(row)), key=lambda c: (row[c], -c))
        confs.append(row[pred])
        correct.append(pred == y)
    return confs, correct


def ece(probs: Any, labels: Any, n_bins: int = 15) -> float:
    """Compute equal-width Expected Calibration Error (ECE)."""
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    n = len(confs)
    bins: List[List[int]] = [[] for _ in range(m)]
    for idx, conf in enumerate(confs):
        if conf <= 0.0:
            b = 0
        elif conf >= 1.0:
            b = m - 1
        else:
            b = min(m - 1, int(math.ceil(conf * m)) - 1)
            if b < 0:
                b = 0
        bins[b].append(idx)

    err = 0.0
    for idxs in bins:
        if not idxs:
            continue
        acc_b = math.fsum(1.0 for i in idxs if correct[i]) / len(idxs)
        conf_b = math.fsum(confs[i] for i in idxs) / len(idxs)
        err += (len(idxs) / n) * abs(acc_b - conf_b)
    return err


def adaptive_ece(probs: Any, labels: Any, n_bins: int = 15) -> float:
    """Compute equal-mass (quantile) Adaptive ECE."""
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    n = len(confs)
    k_bins = min(m, n)
    order = sorted(range(n), key=lambda i: (confs[i], i))
    base, rem = divmod(n, k_bins)
    err = 0.0
    start = 0
    for b in range(k_bins):
        size = base + (1 if b < rem else 0)
        chunk = order[start : start + size]
        start += size
        acc_b = math.fsum(1.0 for i in chunk if correct[i]) / size
        conf_b = math.fsum(confs[i] for i in chunk) / size
        err += (size / n) * abs(acc_b - conf_b)
    return err


def mce(probs: Any, labels: Any, n_bins: int = 15) -> float:
    """Compute equal-width Maximum Calibration Error (MCE)."""
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    bins: List[List[int]] = [[] for _ in range(m)]
    for idx, conf in enumerate(confs):
        if conf <= 0.0:
            b = 0
        elif conf >= 1.0:
            b = m - 1
        else:
            b = min(m - 1, int(math.ceil(conf * m)) - 1)
            if b < 0:
                b = 0
        bins[b].append(idx)

    worst = 0.0
    for idxs in bins:
        if not idxs:
            continue
        acc_b = math.fsum(1.0 for i in idxs if correct[i]) / len(idxs)
        conf_b = math.fsum(confs[i] for i in idxs) / len(idxs)
        gap = abs(acc_b - conf_b)
        if gap > worst:
            worst = gap
    return worst


def accuracy(y_true: Any, y_pred: Any) -> float:
    """Compute exact classification accuracy."""
    if not _is_seq(y_true) or not _is_seq(y_pred):
        raise ValueError("y_true and y_pred must be sequences")
    n = len(y_true)
    if n == 0 or n != len(y_pred):
        raise ValueError("y_true and y_pred must be non-empty and equal length")
    matches = sum(1 for i in range(n) if y_true[i] == y_pred[i])
    return matches / n


def per_class_metrics(
    y_true: Any,
    y_pred: Any,
    labels: Optional[Sequence[Any]] = None,
) -> Dict[Any, Dict[str, Any]]:
    """Compute exact per-class precision, recall, F1, support, TP, FP, FN."""
    if not _is_seq(y_true) or not _is_seq(y_pred):
        raise ValueError("y_true and y_pred must be sequences")
    n = len(y_true)
    if n == 0 or n != len(y_pred):
        raise ValueError("y_true and y_pred must be non-empty and equal length")
    true_list = [y_true[i] for i in range(n)]
    pred_list = [y_pred[i] for i in range(n)]
    if labels is None:
        label_set = sorted(
            set(true_list) | set(pred_list),
            key=lambda x: (type(x).__name__, str(x)),
        )
    else:
        if not _is_seq(labels) or len(labels) == 0:
            raise ValueError("labels must be a non-empty sequence when provided")
        label_set = list(dict.fromkeys(labels[i] for i in range(len(labels))))

    out: Dict[Any, Dict[str, Any]] = {}
    for lbl in label_set:
        tp = sum(1 for t, p in zip(true_list, pred_list) if t == lbl and p == lbl)
        fp = sum(1 for t, p in zip(true_list, pred_list) if t != lbl and p == lbl)
        fn = sum(1 for t, p in zip(true_list, pred_list) if t == lbl and p != lbl)
        support = tp + fn
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2.0 * tp) / (2.0 * tp + fp + fn) if (2 * tp + fp + fn) > 0 else 0.0
        out[lbl] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
        }
    return out


def macro_f1(
    y_true: Any,
    y_pred: Any,
    labels: Optional[Sequence[Any]] = None,
) -> float:
    """Compute unweighted macro-averaged F1 across ``labels`` (or observed union)."""
    stats = per_class_metrics(y_true, y_pred, labels=labels)
    return math.fsum(m["f1"] for m in stats.values()) / len(stats)


def _exact_tie_aware_aurc(grouped_counts_errors: Sequence[Tuple[int, int]]) -> float:
    total_n = sum(cnt for cnt, _ in grouped_counts_errors)
    cum_n = 0
    cum_err = 0.0
    risk_sum = 0.0
    for cnt, errs in grouped_counts_errors:
        err_rate = errs / cnt
        for j in range(1, cnt + 1):
            n_now = cum_n + j
            expected_err = cum_err + j * err_rate
            risk_sum += expected_err / n_now
        cum_n += cnt
        cum_err += errs
    return risk_sum / total_n


def risk_coverage_curve(
    confidences: Any,
    correct: Any,
) -> Dict[str, Any]:
    """Compute tie-aware selective risk-coverage curve and exact permutation-invariant AURC.

    Samples with identical confidence values are grouped together so neither the
    curve points nor ``aurc`` depend on arbitrary input ordering. ``aurc`` equals
    the exact expectation over all uniform permutations within tied confidence groups
    (and matches Geifman & El-Yaniv's discrete AURC when confidences are distinct).
    """
    confs = _to_float_list(confidences, "confidences")
    corr = _require_bool_list(correct, "correct")
    if len(confs) != len(corr):
        raise ValueError(f"confidences length ({len(confs)}) != correct length ({len(corr)})")

    n = len(confs)
    groups: Dict[float, List[int]] = {}
    for c, ok in zip(confs, corr):
        entry = groups.get(c)
        if entry is None:
            groups[c] = [1, 0 if ok else 1]
        else:
            entry[0] += 1
            if not ok:
                entry[1] += 1

    points: List[Dict[str, Any]] = []
    grouped_pairs: List[Tuple[int, int]] = []
    cum_n = 0
    cum_err = 0
    for threshold in sorted(groups.keys(), reverse=True):
        cnt, errs = groups[threshold]
        grouped_pairs.append((cnt, errs))
        cum_n += cnt
        cum_err += errs
        points.append(
            {
                "threshold": threshold,
                "coverage": cum_n / n,
                "risk": cum_err / cum_n,
                "count": cum_n,
                "errors": cum_err,
            }
        )

    aurc = _exact_tie_aware_aurc(grouped_pairs)
    total_correct = sum(1 for ok in corr if ok)
    total_errors = n - total_correct
    oracle_groups: List[Tuple[int, int]] = []
    if total_correct > 0:
        oracle_groups.append((total_correct, 0))
    if total_errors > 0:
        oracle_groups.append((total_errors, total_errors))
    oracle_aurc = _exact_tie_aware_aurc(oracle_groups)

    return {
        "points": points,
        "thresholds": [p["threshold"] for p in points],
        "coverages": [p["coverage"] for p in points],
        "risks": [p["risk"] for p in points],
        "aurc": aurc,
        "oracle_aurc": oracle_aurc,
        "excess_aurc": aurc - oracle_aurc,
        "n_samples": n,
    }


def _resolve_latency_array(
    latency: float | Sequence[float],
    n: int,
    name: str,
) -> List[float]:
    if isinstance(latency, (int, float)) and not isinstance(latency, bool):
        val = _require_nonneg_float(latency, name)
        return [val] * n
    arr = _to_float_list(latency, name)
    if len(arr) != n:
        raise ValueError(f"{name} length ({len(arr)}) != n_samples ({n})")
    for i, v in enumerate(arr):
        if v < 0.0:
            raise ValueError(f"{name}[{i}] must be >= 0, got {v}")
    return arr


def _policy_summary(
    name: str,
    true_labels: Sequence[int],
    preds: Sequence[Optional[int]],
    tiers: Sequence[str],
    latencies: Sequence[float],
    label_ids: Sequence[int],
    budget_frac: float,
) -> Dict[str, Any]:
    n = len(true_labels)
    t0_cnt = sum(1 for t in tiers if t == "tier0")
    t1_cnt = sum(1 for t in tiers if t == "tier1")
    t2_cnt = sum(1 for t in tiers if t == "tier2")
    abs_cnt = sum(1 for p in preds if p is None)
    covered_idx = [i for i, p in enumerate(preds) if p is not None]
    overall_acc = sum(1 for t, p in zip(true_labels, preds) if p is not None and p == t) / n
    cond_acc = (
        sum(1 for i in covered_idx if preds[i] == true_labels[i]) / len(covered_idx)
        if covered_idx
        else None
    )
    # Use sentinel -1 for abstained predictions so macro_f1 counts them as misses truthfully.
    f1_preds = [p if p is not None else -1 for p in preds]
    mf1 = macro_f1(true_labels, f1_preds, labels=label_ids)
    return {
        "policy": name,
        "accuracy": overall_acc,
        "conditional_accuracy": cond_acc,
        "macro_f1": mf1,
        "t0_rate": t0_cnt / n,
        "t1_rate": t1_cnt / n,
        "t2_rate": t2_cnt / n,
        "abstain_rate": abs_cnt / n,
        "coverage": len(covered_idx) / n,
        "mean_latency_ms": math.fsum(latencies) / n,
        "n_samples": n,
        "budget_frac": budget_frac,
    }


def _extract_t0_info_for_eval(
    signal: Optional[Mapping[str, Any]],
    priors: Mapping[str, float],
    n_classes: int,
) -> Tuple[Optional[int], Optional[float], bool]:
    if signal is None:
        return None, None, False
    if not isinstance(signal, Mapping):
        raise ValueError("tier0_signals entries must be mappings or None")
    if signal.get("matched") is not None:
        if not isinstance(signal["matched"], bool):
            raise ValueError("tier0_signal.matched must be a bool")
        if not signal["matched"]:
            return None, None, False
    raw_conflict = signal.get("conflict", False)
    if not isinstance(raw_conflict, bool):
        raise ValueError("tier0_signal.conflict must be a bool")
    conflict = raw_conflict
    raw_lbl = signal.get("label")
    lbl_idx: Optional[int] = None
    if raw_lbl is not None:
        lbl_idx = _to_class_indices([raw_lbl], n_classes, "tier0_signal.label")[0]
    labels_field = signal.get("labels")
    if labels_field is not None:
        idxs = _to_class_indices(labels_field, n_classes, "tier0_signal.labels")
        if len(set(idxs)) > 1:
            conflict = True
    rule_key = None
    for k in ("rule_key", "rule_id", "domain"):
        v = signal.get(k)
        if isinstance(v, str) and v.strip():
            rule_key = v.strip()
            break
    prior: Optional[float] = None
    if rule_key is not None and rule_key in priors:
        prior = priors[rule_key]
    else:
        for pk in ("prior", "precision", "confidence"):
            if pk in signal and signal[pk] is not None:
                prior = _require_nonneg_float(signal[pk], f"tier0_signal.{pk}")
                if prior > 1.0:
                    raise ValueError(f"tier0_signal.{pk} must be in [0, 1], got {prior}")
                break
    return lbl_idx, prior, conflict


def evaluate_routing_policies(
    labels: Any,
    t1_logits: Any,
    t2_preds: Any,
    *,
    tier0_signals: Optional[Sequence[Optional[Mapping[str, Any]]]] = None,
    config: Optional[RoutingCalibrationConfig] = None,
    t2_budget_frac: float = 0.2,
    t0_latency_ms: float | Sequence[float] = 0.05,
    t1_latency_ms: float | Sequence[float] = 5.0,
    t2_latency_ms: float | Sequence[float] = 100.0,
    uncertainty_methods: Sequence[str] = VALID_UNCERTAINTY_METHODS,
    random_seeds: int = 200,
    base_seed: int = 42,
) -> Dict[str, Dict[str, Any]]:
    """Evaluate budget-matched routing policies on a held-out evaluation split.

    Policies reported: ``rule_only``, ``tier1_only``, ``tier2_only``, ``random``
    (mean and IQR over ``random_seeds`` draws), ``naive_confidence`` (raw T=1.0 MSP
    plus uncalibrated rule hard gate), ``calibrated_<method>`` for each method in
    ``uncertainty_methods``, ``calibrated_confidence`` (matching ``config.uncertainty_fn``),
    and budget-matched ``oracle``.
    """
    logits = _to_matrix(t1_logits, "t1_logits")
    n = len(logits)
    n_classes = len(logits[0])
    true_y = _to_class_indices(labels, n_classes, "labels")
    t2_y = _to_class_indices(t2_preds, n_classes, "t2_preds")
    if len(true_y) != n or len(t2_y) != n:
        raise ValueError("labels, t1_logits, and t2_preds must share the same length")
    if isinstance(t2_budget_frac, bool) or not isinstance(t2_budget_frac, (int, float)):
        raise ValueError("t2_budget_frac must be a finite float in [0.0, 1.0]")
    budget_f = float(t2_budget_frac)
    if not math.isfinite(budget_f) or budget_f < 0.0 or budget_f > 1.0:
        raise ValueError(f"t2_budget_frac must be in [0.0, 1.0], got {t2_budget_frac!r}")
    n_seeds = _require_int(random_seeds, "random_seeds", min_value=1)
    seed_base = _require_int(base_seed, "base_seed", min_value=0)
    methods = tuple(uncertainty_methods)
    if not methods:
        raise ValueError("uncertainty_methods must be non-empty")
    for m in methods:
        if m not in VALID_UNCERTAINTY_METHODS:
            raise ValueError(f"Unknown uncertainty method: {m!r}")

    cfg = config if config is not None else RoutingCalibrationConfig()
    lat0 = _resolve_latency_array(t0_latency_ms, n, "t0_latency_ms")
    lat1 = _resolve_latency_array(t1_latency_ms, n, "t1_latency_ms")
    lat2 = _resolve_latency_array(t2_latency_ms, n, "t2_latency_ms")

    if tier0_signals is None:
        t0_parsed: List[Tuple[Optional[int], Optional[float], bool]] = [(None, None, False)] * n
    else:
        if not _is_seq(tier0_signals) or len(tier0_signals) != n:
            raise ValueError("tier0_signals must be a sequence matching t1_logits length")
        t0_parsed = [
            _extract_t0_info_for_eval(tier0_signals[i], cfg.domain_rule_priors, n_classes)
            for i in range(n)
        ]

    raw_probs = [softmax_temperature(row, 1.0) for row in logits]
    cal_probs = [softmax_temperature(row, cfg.temperature_t1) for row in logits]
    t1_preds = [max(range(n_classes), key=lambda c: (row[c], -c)) for row in cal_probs]
    raw_msp = [uncertainty_score(p, "msp") for p in raw_probs]
    label_ids = sorted(set(true_y) | set(t1_preds) | set(t2_y) | {lbl for lbl, _, _ in t0_parsed if lbl is not None})
    budget_k = int(round(budget_f * n))

    results: Dict[str, Dict[str, Any]] = {}

    # 1. rule_only
    r_preds: List[Optional[int]] = []
    r_tiers: List[str] = []
    r_lats: List[float] = []
    for i, (lbl, _, conflict) in enumerate(t0_parsed):
        if lbl is not None and not (conflict and cfg.tier0_conflict_escalate):
            r_preds.append(lbl)
            r_tiers.append("tier0")
        else:
            r_preds.append(None)
            r_tiers.append("abstain")
        r_lats.append(lat0[i])
    results["rule_only"] = _policy_summary("rule_only", true_y, r_preds, r_tiers, r_lats, label_ids, 0.0)

    # 2. tier1_only
    results["tier1_only"] = _policy_summary(
        "tier1_only", true_y, list(t1_preds), ["tier1"] * n, lat1, label_ids, 0.0
    )

    # 3. tier2_only
    results["tier2_only"] = _policy_summary(
        "tier2_only", true_y, list(t2_y), ["tier2"] * n, lat2, label_ids, 1.0
    )

    # 4. random (multi-seed mean + IQR)
    rand_accs: List[float] = []
    rand_f1s: List[float] = []
    rand_lats: List[float] = []
    all_idx = list(range(n))
    for s in range(n_seeds):
        rng = random.Random(seed_base + s)
        esc = set(rng.sample(all_idx, budget_k)) if budget_k > 0 else set()
        preds_s = [t2_y[i] if i in esc else t1_preds[i] for i in range(n)]
        lats_s = [lat1[i] + lat2[i] if i in esc else lat1[i] for i in range(n)]
        rand_accs.append(sum(1 for t, p in zip(true_y, preds_s) if t == p) / n)
        rand_f1s.append(macro_f1(true_y, preds_s, labels=label_ids))
        rand_lats.append(math.fsum(lats_s) / n)

    def _iqr_stats(vals: List[float]) -> Dict[str, float]:
        s_vals = sorted(vals)
        if len(s_vals) == 1:
            q25 = med = q75 = s_vals[0]
        else:
            qs = statistics.quantiles(s_vals, n=4, method="inclusive")
            q25, med, q75 = qs[0], qs[1], qs[2]
        return {
            "mean": math.fsum(s_vals) / len(s_vals),
            "std": statistics.pstdev(s_vals) if len(s_vals) > 1 else 0.0,
            "q25": q25,
            "median": med,
            "q75": q75,
            "iqr": q75 - q25,
        }

    acc_stats = _iqr_stats(rand_accs)
    f1_stats = _iqr_stats(rand_f1s)
    lat_stats = _iqr_stats(rand_lats)
    results["random"] = {
        "policy": "random",
        "accuracy": acc_stats["mean"],
        "conditional_accuracy": acc_stats["mean"],
        "macro_f1": f1_stats["mean"],
        "t0_rate": 0.0,
        "t1_rate": (n - budget_k) / n,
        "t2_rate": budget_k / n,
        "abstain_rate": 0.0,
        "coverage": 1.0,
        "mean_latency_ms": lat_stats["mean"],
        "n_samples": n,
        "budget_frac": budget_k / n,
        "n_seeds": n_seeds,
        "accuracy_stats": acc_stats,
        "macro_f1_stats": f1_stats,
        "latency_stats": lat_stats,
    }

    # 5. naive_confidence (T=1.0 raw MSP + uncalibrated rule hard gate)
    naive_preds: List[int] = []
    naive_tiers: List[str] = []
    naive_lats: List[float] = []
    t1_candidates: List[int] = []
    for i, (lbl, _, conflict) in enumerate(t0_parsed):
        if lbl is not None and not conflict:
            naive_preds.append(lbl)
            naive_tiers.append("tier0")
            naive_lats.append(lat0[i])
        else:
            naive_preds.append(max(range(n_classes), key=lambda c: (raw_probs[i][c], -c)))
            naive_tiers.append("tier1")
            naive_lats.append(lat0[i] + lat1[i] if tier0_signals is not None else lat1[i])
            t1_candidates.append(i)
    n_esc = min(budget_k, len(t1_candidates))
    esc_naive = sorted(t1_candidates, key=lambda i: (raw_msp[i], i))[:n_esc]
    for i in esc_naive:
        naive_preds[i] = t2_y[i]
        naive_tiers[i] = "tier2"
        naive_lats[i] += lat2[i]
    results["naive_confidence"] = _policy_summary(
        "naive_confidence", true_y, naive_preds, naive_tiers, naive_lats, label_ids, budget_f
    )

    # 6. calibrated_confidence (for each uncertainty method)
    def _run_calibrated(method: str) -> Dict[str, Any]:
        cal_scores = [uncertainty_score(p, method) for p in cal_probs]
        preds_c: List[int] = []
        tiers_c: List[str] = []
        lats_c: List[float] = []
        cand_c: List[int] = []
        for i, (lbl, prior, conflict) in enumerate(t0_parsed):
            accept_t0 = (
                lbl is not None
                and not (conflict and cfg.tier0_conflict_escalate)
                and prior is not None
                and prior >= cfg.tau_rule_accept
            )
            if accept_t0:
                preds_c.append(lbl)
                tiers_c.append("tier0")
                lats_c.append(lat0[i])
            else:
                preds_c.append(t1_preds[i])
                tiers_c.append("tier1")
                lats_c.append(lat0[i] + lat1[i] if tier0_signals is not None else lat1[i])
                cand_c.append(i)
        esc_cnt = min(budget_k, len(cand_c))
        esc_idx = sorted(cand_c, key=lambda i: (cal_scores[i], i))[:esc_cnt]
        for i in esc_idx:
            preds_c[i] = t2_y[i]
            tiers_c[i] = "tier2"
            lats_c[i] += lat2[i]
        return _policy_summary(
            f"calibrated_{method}", true_y, preds_c, tiers_c, lats_c, label_ids, budget_f
        )

    for method in methods:
        results[f"calibrated_{method}"] = _run_calibrated(method)

    if f"calibrated_{cfg.uncertainty_fn}" in results:
        primary_cal = dict(results[f"calibrated_{cfg.uncertainty_fn}"])
        primary_cal["policy"] = "calibrated_confidence"
        results["calibrated_confidence"] = primary_cal
    else:
        primary_cal = _run_calibrated(cfg.uncertainty_fn)
        primary_cal["policy"] = "calibrated_confidence"
        results["calibrated_confidence"] = primary_cal

    # 7. oracle (tight budget-matched upper bound sharing the calibrated Tier-0 gate)
    oracle_preds: List[int] = []
    oracle_tiers: List[str] = []
    oracle_lats: List[float] = []
    fixable: List[int] = []
    for i, (lbl, prior, conflict) in enumerate(t0_parsed):
        accept_t0 = (
            lbl is not None
            and not (conflict and cfg.tier0_conflict_escalate)
            and prior is not None
            and prior >= cfg.tau_rule_accept
        )
        if accept_t0:
            oracle_preds.append(lbl)
            oracle_tiers.append("tier0")
            oracle_lats.append(lat0[i])
        else:
            oracle_preds.append(t1_preds[i])
            oracle_tiers.append("tier1")
            oracle_lats.append(lat0[i] + lat1[i] if tier0_signals is not None else lat1[i])
            if t1_preds[i] != true_y[i] and t2_y[i] == true_y[i]:
                fixable.append(i)
    for i in fixable[:budget_k]:
        oracle_preds[i] = t2_y[i]
        oracle_tiers[i] = "tier2"
        oracle_lats[i] += lat2[i]
    results["oracle"] = _policy_summary(
        "oracle", true_y, oracle_preds, oracle_tiers, oracle_lats, label_ids, budget_f
    )

    return results


def _validate_pareto_points(
    points: Sequence[Mapping[str, Any]],
    latency_key: str,
    quality_key: str,
) -> List[Tuple[float, float, Dict[str, Any]]]:
    if not _is_seq(points) or len(points) == 0:
        raise ValueError("points must be a non-empty sequence of mappings")
    parsed: List[Tuple[float, float, Dict[str, Any]]] = []
    for i in range(len(points)):
        pt = points[i]
        if not isinstance(pt, Mapping):
            raise ValueError(f"points[{i}] must be a mapping")
        if latency_key not in pt or quality_key not in pt:
            raise ValueError(f"points[{i}] missing required keys {latency_key!r} / {quality_key!r}")
        raw_lat = pt[latency_key]
        raw_qual = pt[quality_key]
        if isinstance(raw_lat, bool) or not isinstance(raw_lat, (int, float)):
            raise ValueError(f"points[{i}][{latency_key!r}] must be finite real (not bool)")
        if isinstance(raw_qual, bool) or not isinstance(raw_qual, (int, float)):
            raise ValueError(f"points[{i}][{quality_key!r}] must be finite real (not bool)")
        lat = float(raw_lat)
        qual = float(raw_qual)
        if not math.isfinite(lat) or not math.isfinite(qual):
            raise ValueError(f"points[{i}] latency/quality must be finite")
        parsed.append((lat, qual, dict(pt)))
    return parsed


def extract_pareto_frontier(
    points: Sequence[Mapping[str, Any]],
    latency_key: str = "mean_latency_ms",
    quality_key: str = "macro_f1",
) -> List[Dict[str, Any]]:
    """Extract non-dominated Pareto frontier minimizing latency and maximizing quality."""
    parsed = _validate_pareto_points(points, latency_key, quality_key)
    # Sort ascending by latency, descending by quality so equal-latency keeps best quality first.
    parsed.sort(key=lambda item: (item[0], -item[1]))
    frontier: List[Dict[str, Any]] = []
    best_quality = -math.inf
    for lat, qual, raw_pt in parsed:
        if qual > best_quality:
            frontier.append(raw_pt)
            best_quality = qual
    return frontier


def pareto_hypervolume_2d(
    points: Sequence[Mapping[str, Any]],
    ref_point: Tuple[float, float],
    latency_key: str = "mean_latency_ms",
    quality_key: str = "macro_f1",
) -> float:
    """Compute exact 2D hypervolume dominated by ``points`` against ``(ref_latency, ref_quality)``.

    Minimizes latency (valid points satisfy ``lat <= ref_latency``) and maximizes
    quality (valid points satisfy ``qual >= ref_quality``).
    """
    if not isinstance(ref_point, (tuple, list)) or len(ref_point) != 2:
        raise ValueError("ref_point must be a 2-tuple (ref_latency, ref_quality)")
    r0, r1 = ref_point
    if isinstance(r0, bool) or isinstance(r1, bool) or not isinstance(r0, (int, float)) or not isinstance(r1, (int, float)):
        raise ValueError("ref_point coordinates must be finite real numbers (not bool)")
    ref_lat, ref_qual = float(r0), float(r1)
    if not math.isfinite(ref_lat) or not math.isfinite(ref_qual):
        raise ValueError("ref_point coordinates must be finite")

    frontier = extract_pareto_frontier(points, latency_key=latency_key, quality_key=quality_key)
    eligible = [
        (float(p[latency_key]), float(p[quality_key]))
        for p in frontier
        if float(p[latency_key]) <= ref_lat and float(p[quality_key]) >= ref_qual
    ]
    if not eligible:
        return 0.0

    # Points are strictly increasing in both latency and quality.
    area = 0.0
    prev_qual = ref_qual
    for lat, qual in eligible:
        width = ref_lat - lat
        height = qual - prev_qual
        if width > 0.0 and height > 0.0:
            area += width * height
        prev_qual = max(prev_qual, qual)
    return area


def interpolate_at_budget(
    frontier_points: Sequence[Mapping[str, Any]],
    target_latency: float,
    latency_key: str = "mean_latency_ms",
    quality_key: str = "macro_f1",
) -> Optional[float]:
    """Piecewise-linear interpolation on the Pareto frontier without extrapolation.

    Returns ``None`` when ``target_latency`` falls outside the frontier's observed
    latency span.
    """
    if isinstance(target_latency, bool) or not isinstance(target_latency, (int, float)):
        raise ValueError("target_latency must be a finite real number (not bool)")
    target = float(target_latency)
    if not math.isfinite(target):
        raise ValueError("target_latency must be finite")

    frontier = extract_pareto_frontier(
        frontier_points, latency_key=latency_key, quality_key=quality_key
    )
    lats = [float(p[latency_key]) for p in frontier]
    quals = [float(p[quality_key]) for p in frontier]
    if target < lats[0] or target > lats[-1]:
        return None
    for lat, qual in zip(lats, quals):
        if target == lat:
            return qual
    for i in range(len(lats) - 1):
        l0, l1 = lats[i], lats[i + 1]
        if l0 <= target <= l1:
            q0, q1 = quals[i], quals[i + 1]
            frac = (target - l0) / (l1 - l0)
            return q0 + frac * (q1 - q0)
    return None


__all__ = [
    "TemperatureScalingResult",
    "adaptive_ece",
    "accuracy",
    "brier_score",
    "ece",
    "evaluate_routing_policies",
    "extract_pareto_frontier",
    "fit_temperature_scaling",
    "fit_tier0_rule_priors",
    "interpolate_at_budget",
    "macro_f1",
    "mce",
    "nll",
    "pareto_hypervolume_2d",
    "per_class_metrics",
    "risk_coverage_curve",
]
