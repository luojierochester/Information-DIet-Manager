"""Calibration, selective classification, budget-matched routing, and Pareto analysis.

Pure Python float64 stdlib implementation (accepts standard sequences as well
as numpy arrays seamlessly without requiring numpy or scipy).
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
import math
from pathlib import Path
import random
import statistics
import sys
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.paper_stats import clopper_pearson_upper  # noqa: E402
from src.hyh.adaptive_routing import (  # noqa: E402
    CANONICAL_LABEL2ID,
    CANONICAL_LABELS,
    RoutingCalibrationConfig,
    VALID_UNCERTAINTY_METHODS,
    energy_score,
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
                at_lo_now = beta <= b_min + 1e-12 and g_cur >= 0.0
                at_hi_now = beta >= b_max - 1e-12 and g_cur <= 0.0
                if abs(g_cur) <= grad_tol or at_lo_now or at_hi_now:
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

    if b_min <= 1.0 <= b_max and f_cur > nll_before:
        beta = 1.0
        f_cur = nll_before

    return TemperatureScalingResult(
        temperature=1.0 / beta,
        val_nll_before=nll_before,
        val_nll_after=f_cur,
        converged=converged,
        iterations=iters,
    )


def _to_extraction_status_list(
    statuses: Any,
    name: str = "extraction_statuses",
    *,
    allow_none: bool = False,
) -> List[Optional[str]]:
    if not _is_seq(statuses):
        raise ValueError(f"{name} must be a sequence, got {type(statuses).__name__}")
    if len(statuses) == 0:
        raise ValueError(f"{name} must be non-empty")
    out: List[Optional[str]] = []
    for i in range(len(statuses)):
        raw = statuses[i]
        if hasattr(raw, "item") and not isinstance(raw, (bool, str)):
            raw = raw.item()
        if raw is None:
            if allow_none:
                out.append(None)
                continue
            raise ValueError(f"{name}[{i}] must be a non-empty str, got None")
        if not isinstance(raw, str):
            raise ValueError(
                f"{name}[{i}] must be a str{' or None' if allow_none else ''}, got {type(raw).__name__}"
            )
        cleaned = str(raw).strip()
        if not cleaned:
            if allow_none:
                out.append(None)
                continue
            raise ValueError(f"{name}[{i}] must be a non-empty str, got blank string")
        out.append(cleaned)
    return out


def fit_extraction_conditioned_temperature_scaling(
    val_logits: Any,
    val_labels: Any,
    val_extraction_statuses: Any,
    *,
    shrinkage_n: float = 25.0,
    min_slice_n: int = 5,
    beta_min: float = _BETA_MIN,
    beta_max: float = _BETA_MAX,
    max_iter: int = 100,
    tol: float = 1e-10,
) -> Dict[str, Any]:
    """Fit Extraction-Conditioned Empirical-Bayes Temperature Scaling (EC-TS).

    Fits a global temperature ``T_global`` via ``fit_temperature_scaling``, then
    for each extraction status slice ``s`` (e.g. ``ok``, ``boilerplate``,
    ``js_shell``, ``paywall``, ``truncated``) with ``n_s >= min_slice_n``, fits a
    bounded slice-specific temperature ``T_s`` and applies log-space
    empirical-Bayes shrinkage toward ``T_global``::

        log(T_s_shrunk) = (n_s / (n_s + nu_0)) * log(T_s)
                        + (nu_0 / (n_s + nu_0)) * log(T_global)

    where ``nu_0 = shrinkage_n > 0``. Tiny slices (``n_s < min_slice_n``) cleanly
    fall back to ``T_global`` (``raw_temperature=None``, ``used_fallback=True``)
    without overfitting sparse ``paywall``/``js_shell`` counts. Returns a
    JSON-serializable dict with per-slice diagnostics and before/after NLL.
    """
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError(
            "val_logits must have at least 2 classes for extraction-conditioned temperature scaling"
        )
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    raw_statuses = _to_extraction_status_list(
        val_extraction_statuses, "val_extraction_statuses", allow_none=False
    )
    if len(logits) != len(labels) or len(logits) != len(raw_statuses):
        raise ValueError(
            f"val_logits ({len(logits)}), val_labels ({len(labels)}), and "
            f"val_extraction_statuses ({len(raw_statuses)}) must have equal length"
        )
    statuses: List[str] = [s for s in raw_statuses if s is not None]

    tau = _require_pos_float(shrinkage_n, "shrinkage_n")
    min_n = _require_int(min_slice_n, "min_slice_n", min_value=1)
    b_min = _require_pos_float(beta_min, "beta_min")
    b_max = _require_pos_float(beta_max, "beta_max")
    if b_min >= b_max:
        raise ValueError(f"beta_min ({b_min}) must be < beta_max ({b_max})")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    global_res = fit_temperature_scaling(
        logits,
        labels,
        beta_min=b_min,
        beta_max=b_max,
        max_iter=max_it,
        tol=grad_tol,
    )
    t_global = float(global_res.temperature)
    log_t_global = math.log(t_global)
    t_lo = 1.0 / b_max
    t_hi = 1.0 / b_min

    groups: Dict[str, List[int]] = {}
    for idx, status in enumerate(statuses):
        groups.setdefault(status, []).append(idx)

    slices: Dict[str, Dict[str, Any]] = {}
    slice_temperatures: Dict[str, float] = {}
    total_iters = int(global_res.iterations)
    all_converged = bool(global_res.converged)

    for status in sorted(groups.keys()):
        idxs = groups[status]
        n_s = len(idxs)
        sub_logits = [logits[i] for i in idxs]
        sub_labels = [labels[i] for i in idxs]
        slice_nll_before = _nll_grad_hess_beta(sub_logits, sub_labels, 1.0)[0]
        slice_nll_global = _nll_grad_hess_beta(sub_logits, sub_labels, 1.0 / t_global)[0]

        if n_s < min_n:
            t_shrunk = t_global
            slices[status] = {
                "n": n_s,
                "raw_temperature": None,
                "shrunk_temperature": t_shrunk,
                "shrinkage_weight": 0.0,
                "used_fallback": True,
                "val_nll_before": slice_nll_before,
                "val_nll_global_ts": slice_nll_global,
                "val_nll_after": slice_nll_global,
                "converged": True,
                "iterations": 0,
            }
            slice_temperatures[status] = t_shrunk
            continue

        slice_res = fit_temperature_scaling(
            sub_logits,
            sub_labels,
            beta_min=b_min,
            beta_max=b_max,
            max_iter=max_it,
            tol=grad_tol,
        )
        t_raw = float(slice_res.temperature)
        w_s = n_s / (n_s + tau)
        t_shrunk = math.exp(w_s * math.log(t_raw) + (1.0 - w_s) * log_t_global)
        t_shrunk = min(max(t_shrunk, t_lo), t_hi)
        slice_nll_after = _nll_grad_hess_beta(sub_logits, sub_labels, 1.0 / t_shrunk)[0]

        slices[status] = {
            "n": n_s,
            "raw_temperature": t_raw,
            "shrunk_temperature": t_shrunk,
            "shrinkage_weight": w_s,
            "used_fallback": False,
            "val_nll_before": slice_nll_before,
            "val_nll_global_ts": slice_nll_global,
            "val_nll_after": slice_nll_after,
            "converged": bool(slice_res.converged),
            "iterations": int(slice_res.iterations),
        }
        slice_temperatures[status] = t_shrunk
        total_iters += int(slice_res.iterations)
        all_converged = all_converged and bool(slice_res.converged)

    model: Dict[str, Any] = {
        "calibrator_type": "extraction_conditioned_temperature_scaling",
        "global_temperature": t_global,
        "shrinkage_n": tau,
        "min_slice_n": min_n,
        "beta_min": b_min,
        "beta_max": b_max,
        "n_classes": n_classes,
        "n_cal": len(logits),
        "slice_temperatures": slice_temperatures,
        "slices": slices,
        "val_nll_before": float(global_res.val_nll_before),
        "val_nll_global_ts": float(global_res.val_nll_after),
        "val_nll_after": 0.0,
        "converged": all_converged,
        "iterations": total_iters,
    }
    model["val_nll_after"] = float(
        math.fsum(info["n"] * info["val_nll_after"] for info in slices.values()) / len(logits)
    )
    return model


def apply_extraction_conditioned_temperature_scaling(
    calibrator: Mapping[str, Any],
    logits: Any,
    extraction_statuses: Any,
    *,
    return_temperatures: bool = False,
) -> List[List[float]] | Tuple[List[List[float]], List[float]]:
    """Apply fitted EC-TS calibrator with safe ``T_global`` fallback for unseen/missing slices."""
    if not isinstance(return_temperatures, bool):
        raise ValueError("return_temperatures must be a bool")
    if (
        not isinstance(calibrator, Mapping)
        or calibrator.get("calibrator_type") != "extraction_conditioned_temperature_scaling"
    ):
        raise ValueError(
            "calibrator must be a dict returned by fit_extraction_conditioned_temperature_scaling"
        )
    if "global_temperature" not in calibrator:
        raise ValueError("calibrator missing required key 'global_temperature'")
    t_global = _require_pos_float(calibrator["global_temperature"], "global_temperature")

    raw_slice_temps = calibrator.get("slice_temperatures", {})
    if not isinstance(raw_slice_temps, Mapping):
        raise ValueError("calibrator['slice_temperatures'] must be a mapping")
    slice_temps: Dict[str, float] = {}
    for key, val in raw_slice_temps.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"Invalid slice_temperatures key: {key!r}")
        slice_temps[key.strip()] = _require_pos_float(val, f"slice_temperatures[{key!r}]")

    matrix = _to_matrix(logits, "logits")
    expected_k = calibrator.get("n_classes")
    if expected_k is not None:
        exp_k = _require_int(expected_k, "n_classes", min_value=2)
        if len(matrix[0]) != exp_k:
            raise ValueError(
                f"extraction_conditioned_temperature_scaling dimension mismatch: expected {exp_k}, got {len(matrix[0])}"
            )
    statuses = _to_extraction_status_list(
        extraction_statuses, "extraction_statuses", allow_none=True
    )
    if len(matrix) != len(statuses):
        raise ValueError(
            f"logits length ({len(matrix)}) != extraction_statuses length ({len(statuses)})"
        )

    probs: List[List[float]] = []
    used_temps: List[float] = []
    for row, status in zip(matrix, statuses):
        t = slice_temps.get(status, t_global) if status is not None else t_global
        probs.append(list(softmax_temperature(row, t)))
        used_temps.append(t)

    if return_temperatures:
        return probs, used_temps
    return probs


def _safe_sigmoid(x: float) -> float:
    if x >= 0.0:
        if x > 709.0:
            return 1.0
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    if x < -709.0:
        return 0.0
    z = math.exp(x)
    return z / (1.0 + z)


def _safe_row_renorm(row: Sequence[float]) -> Tuple[List[float], bool]:
    """Renormalize non-negative row onto simplex; flag all-zero rows and return uniform."""
    k = len(row)
    if k == 0:
        raise ValueError("Cannot renormalize empty probability row")
    clipped: List[float] = []
    for idx, v in enumerate(row):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"row[{idx}] must be a finite real number (not bool), got {type(v).__name__}")
        fv = float(v)
        if not math.isfinite(fv):
            raise ValueError(f"row[{idx}] must be finite, got {v!r}")
        clipped.append(0.0 if fv < 0.0 else fv)
    total = math.fsum(clipped)
    if not math.isfinite(total):
        raise ValueError(f"Row sum is not finite: {total!r}")
    if total <= 0.0:
        return [1.0 / k] * k, True
    return [v / total for v in clipped], False


def _solve_linear_system(
    a_mat: Sequence[Sequence[float]],
    b_vec: Sequence[float],
) -> Optional[List[float]]:
    """Solve ``A x = b`` via Gaussian elimination with partial pivoting (pure stdlib)."""
    n = len(b_vec)
    aug = [[float(a_mat[i][j]) for j in range(n)] + [float(b_vec[i])] for i in range(n)]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        pivot_val = aug[pivot_row][col]
        if abs(pivot_val) < 1e-14 or not math.isfinite(pivot_val):
            return None
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        inv_pivot = 1.0 / aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] *= inv_pivot
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            if factor == 0.0:
                continue
            for j in range(col, n + 1):
                aug[r][j] -= factor * aug[col][j]
    sol = [aug[i][n] for i in range(n)]
    if not all(math.isfinite(v) for v in sol):
        return None
    return sol


def _vec_dot(u: Sequence[float], v: Sequence[float]) -> float:
    return math.fsum(a * b for a, b in zip(u, v))


def _vec_norm(u: Sequence[float]) -> float:
    return math.sqrt(math.fsum(a * a for a in u))


def _lbfgs_minimize(
    obj_and_grad: Callable[[Sequence[float]], Tuple[float, List[float]]],
    x0: Sequence[float],
    *,
    m: int = 7,
    max_iter: int = 200,
    gtol: float = 1e-7,
) -> Tuple[List[float], float, List[float], bool, int]:
    """Pure-stdlib L-BFGS optimizer with two-loop recursion and Armijo line search."""
    x = [float(v) for v in x0]
    d = len(x)
    f, g = obj_and_grad(x)
    s_hist: List[List[float]] = []
    y_hist: List[List[float]] = []
    rho_hist: List[float] = []
    converged = False
    iters = 0

    for it in range(1, max_iter + 1):
        iters = it
        g_inf = max(abs(v) for v in g) if g else 0.0
        if g_inf <= gtol:
            converged = True
            break

        # Two-loop recursion for H_k * g_k.
        q = list(g)
        hist_len = len(s_hist)
        alphas = [0.0] * hist_len
        for i in range(hist_len - 1, -1, -1):
            a_i = rho_hist[i] * _vec_dot(s_hist[i], q)
            alphas[i] = a_i
            y_i = y_hist[i]
            for j in range(d):
                q[j] -= a_i * y_i[j]

        if hist_len > 0:
            yy = _vec_dot(y_hist[-1], y_hist[-1])
            sy = _vec_dot(s_hist[-1], y_hist[-1])
            gamma_k = (sy / yy) if yy > 1e-18 else 1.0
        else:
            gamma_k = 1.0

        r_vec = [gamma_k * q[j] for j in range(d)]
        for i in range(hist_len):
            beta_i = rho_hist[i] * _vec_dot(y_hist[i], r_vec)
            s_i = s_hist[i]
            diff_ab = alphas[i] - beta_i
            for j in range(d):
                r_vec[j] += s_i[j] * diff_ab

        direction = [-v for v in r_vec]
        dir_deriv = _vec_dot(g, direction)
        if not math.isfinite(dir_deriv) or dir_deriv >= 0.0:
            # Non-descent direction: clear curvature history and use steepest descent.
            s_hist.clear()
            y_hist.clear()
            rho_hist.clear()
            direction = [-v for v in g]
            dir_deriv = _vec_dot(g, direction)
            if dir_deriv >= 0.0:
                break

        step = 1.0
        accepted = False
        x_new = x
        f_new = f
        g_new = g
        for _ in range(40):
            cand = [x[j] + step * direction[j] for j in range(d)]
            if all(math.isfinite(v) for v in cand):
                fc, gc = obj_and_grad(cand)
                if math.isfinite(fc) and all(math.isfinite(v) for v in gc):
                    if fc <= f + 1e-4 * step * dir_deriv:
                        x_new, f_new, g_new = cand, fc, gc
                        accepted = True
                        break
            step *= 0.5

        if not accepted:
            break

        s_k = [x_new[j] - x[j] for j in range(d)]
        y_k = [g_new[j] - g[j] for j in range(d)]
        x, f, g = x_new, f_new, g_new

        sy = _vec_dot(s_k, y_k)
        s_norm = _vec_norm(s_k)
        y_norm = _vec_norm(y_k)
        if s_norm <= 1e-14:
            converged = (max(abs(v) for v in g) <= gtol) if g else True
            break
        if sy > 1e-12 * s_norm * y_norm:
            if len(s_hist) == m:
                s_hist.pop(0)
                y_hist.pop(0)
                rho_hist.pop(0)
            s_hist.append(s_k)
            y_hist.append(y_k)
            rho_hist.append(1.0 / sy)

    if not converged and max(abs(v) for v in g) <= gtol:
        converged = True
    return x, f, g, converged, iters


def _vector_scaling_obj_grad_hess(
    params: Sequence[float],
    logits: Sequence[Sequence[float]],
    labels: Sequence[int],
    n_classes: int,
    l2_reg: float,
    *,
    need_hess: bool = False,
) -> Tuple[float, List[float], Optional[List[List[float]]]]:
    k = n_classes
    scales = params[:k]
    biases = params[k:]
    n = len(logits)
    inv_n = 1.0 / n
    dim = 2 * k

    total_nll = 0.0
    grad = [0.0] * dim
    hess: Optional[List[List[float]]] = (
        [[0.0] * dim for _ in range(dim)] if need_hess else None
    )

    for row, y in zip(logits, labels):
        u = [scales[j] * row[j] + biases[j] for j in range(k)]
        probs = softmax_temperature(u, 1.0)
        p_y = probs[y]
        total_nll += -math.log(max(p_y, 1e-15))
        for j in range(k):
            r_j = probs[j] - (1.0 if j == y else 0.0)
            grad[j] += r_j * row[j]
            grad[k + j] += r_j
        if hess is not None:
            for j in range(k):
                p_j = probs[j]
                z_j = row[j]
                for c in range(j, k):
                    cov = p_j * ((1.0 if j == c else 0.0) - probs[c])
                    z_c = row[c]
                    h_aa = cov * z_j * z_c
                    h_ab = cov * z_j
                    h_ba = cov * z_c
                    hess[j][c] += h_aa
                    hess[j][k + c] += h_ab
                    hess[k + j][k + c] += cov
                    if c != j:
                        hess[c][j] += h_aa
                        hess[c][k + j] += h_ba
                        hess[k + c][k + j] += cov
            for j in range(k):
                for c in range(k):
                    # Ensure cross block [k+j][c] matches symmetric entry [c][k+j].
                    hess[k + j][c] = hess[c][k + j]

    reg = 0.0
    for j in range(k):
        da = scales[j] - 1.0
        bj = biases[j]
        reg += 0.5 * l2_reg * (da * da + bj * bj)
        grad[j] = grad[j] * inv_n + l2_reg * da
        grad[k + j] = grad[k + j] * inv_n + l2_reg * bj

    if hess is not None:
        for j in range(dim):
            for c in range(dim):
                hess[j][c] *= inv_n
            hess[j][j] += l2_reg

    return total_nll * inv_n + reg, grad, hess


def fit_vector_scaling(
    val_logits: Any,
    val_labels: Any,
    l2_reg: float = 1e-2,
    *,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> Dict[str, Any]:
    """Fit positive vector scaling ``u_k = a_k * z_k + b_k`` via damped Newton.

    Regularizes ``0.5 * l2_reg * sum_k ((a_k - 1)^2 + b_k^2)`` and solves the exact
    ``2K x 2K`` Newton system with pure-stdlib Gaussian elimination. Enforces
    ``a_k >= 1e-4`` so fitted scales remain compatible with ``RoutingCalibrationConfig``.
    """
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError("val_logits must have at least 2 classes for vector scaling")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(logits) != len(labels):
        raise ValueError(f"val_logits length ({len(logits)}) != val_labels length ({len(labels)})")
    reg = _require_nonneg_float(l2_reg, "l2_reg")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    nll_before = _nll_grad_hess_beta(logits, labels, 1.0)[0]
    dim = 2 * n_classes
    params = [1.0] * n_classes + [0.0] * n_classes
    converged = False
    iters = 0
    min_scale = 1e-4

    def _vs_grad_ok(p_vec: Sequence[float], g_vec: Sequence[float]) -> bool:
        for j in range(n_classes):
            if p_vec[j] <= min_scale + 1e-12 and g_vec[j] >= 0.0:
                continue
            if abs(g_vec[j]) > grad_tol:
                return False
        for j in range(n_classes, dim):
            if abs(g_vec[j]) > grad_tol:
                return False
        return True

    f_cur, g_cur, h_cur = _vector_scaling_obj_grad_hess(
        params, logits, labels, n_classes, reg, need_hess=True
    )
    assert h_cur is not None
    for it in range(1, max_it + 1):
        iters = it
        if _vs_grad_ok(params, g_cur):
            converged = True
            break

        rhs = [-v for v in g_cur]
        direction: Optional[List[float]] = None
        for ridge in (0.0, 1e-9, 1e-7, 1e-5, 1e-3, 1e-1, 1.0):
            if ridge == 0.0:
                mat = h_cur
            else:
                mat = [
                    [h_cur[r][c] + (ridge if r == c else 0.0) for c in range(dim)]
                    for r in range(dim)
                ]
            cand_dir = _solve_linear_system(mat, rhs)
            if cand_dir is not None and _vec_dot(g_cur, cand_dir) < 0.0:
                direction = cand_dir
                break

        if direction is None:
            direction = rhs

        dir_deriv = _vec_dot(g_cur, direction)
        if dir_deriv >= 0.0:
            break

        step = 1.0
        accepted = False
        while step >= 1e-10:
            cand = list(params)
            for j in range(n_classes):
                cand[j] = max(min_scale, params[j] + step * direction[j])
            for j in range(n_classes, dim):
                cand[j] = params[j] + step * direction[j]
            delta = [cand[j] - params[j] for j in range(dim)]
            f_cand, g_cand, h_cand = _vector_scaling_obj_grad_hess(
                cand, logits, labels, n_classes, reg, need_hess=True
            )
            if math.isfinite(f_cand) and f_cand <= f_cur + 1e-4 * _vec_dot(g_cur, delta):
                params = cand
                f_cur = f_cand
                g_cur = g_cand
                assert h_cand is not None
                h_cur = h_cand
                accepted = True
                if _vs_grad_ok(params, g_cur):
                    converged = True
                elif max(abs(d_j) for d_j in delta) <= 1e-14:
                    accepted = False
                break
            step *= 0.5

        if converged or not accepted:
            break

    scales = params[:n_classes]
    biases = params[n_classes:]
    scaled_logits = [[scales[j] * row[j] + biases[j] for j in range(n_classes)] for row in logits]
    nll_after = _nll_grad_hess_beta(scaled_logits, labels, 1.0)[0]
    if nll_after > nll_before:
        scales = [1.0] * n_classes
        biases = [0.0] * n_classes
        nll_after = nll_before

    return {
        "calibrator_type": "vector_scaling",
        "scales": scales,
        "biases": biases,
        "l2_reg": reg,
        "n_classes": n_classes,
        "val_nll_before": nll_before,
        "val_nll_after": nll_after,
        "converged": converged,
        "iterations": iters,
    }


def _odir_linear_softmax_obj_grad(
    params: Sequence[float],
    features: Sequence[Sequence[float]],
    labels: Sequence[int],
    n_classes: int,
    l2_offdiag: float,
    l2_bias: float,
    l2_diag: float = 0.0,
) -> Tuple[float, List[float]]:
    k = n_classes
    kk = k * k
    n = len(features)
    inv_n = 1.0 / n
    grad = [0.0] * (kk + k)
    total_nll = 0.0

    for feat, y in zip(features, labels):
        u = [
            math.fsum(params[i * k + j] * feat[j] for j in range(k)) + params[kk + i]
            for i in range(k)
        ]
        probs = softmax_temperature(u, 1.0)
        total_nll += -math.log(max(probs[y], 1e-15))
        for i in range(k):
            r_i = probs[i] - (1.0 if i == y else 0.0)
            row_off = i * k
            for j in range(k):
                grad[row_off + j] += r_i * feat[j]
            grad[kk + i] += r_i

    reg = 0.0
    for i in range(k):
        row_off = i * k
        for j in range(k):
            idx = row_off + j
            w_ij = params[idx]
            if i == j:
                dw = w_ij - 1.0
                reg += 0.5 * l2_diag * dw * dw
                grad[idx] = grad[idx] * inv_n + l2_diag * dw
            else:
                reg += 0.5 * l2_offdiag * w_ij * w_ij
                grad[idx] = grad[idx] * inv_n + l2_offdiag * w_ij
        b_i = params[kk + i]
        reg += 0.5 * l2_bias * b_i * b_i
        grad[kk + i] = grad[kk + i] * inv_n + l2_bias * b_i

    return total_nll * inv_n + reg, grad


def _unpack_matrix_bias(params: Sequence[float], k: int) -> Tuple[List[List[float]], List[float]]:
    kk = k * k
    weights = [[params[i * k + j] for j in range(k)] for i in range(k)]
    biases = [params[kk + i] for i in range(k)]
    return weights, biases


def _apply_matrix_bias_softmax(
    features: Sequence[Sequence[float]],
    weights: Sequence[Sequence[float]],
    biases: Sequence[float],
) -> List[List[float]]:
    k = len(biases)
    out: List[List[float]] = []
    for feat in features:
        u = [
            math.fsum(weights[i][j] * feat[j] for j in range(k)) + biases[i]
            for i in range(k)
        ]
        out.append(list(softmax_temperature(u, 1.0)))
    return out


def fit_matrix_scaling(
    val_logits: Any,
    val_labels: Any,
    l2_offdiag: float = 1e-1,
    l2_bias: float = 1e-2,
    *,
    l2_diag: float = 0.0,
    max_iter: int = 200,
    tol: float = 1e-7,
) -> Dict[str, Any]:
    """Fit ODIR-regularized matrix scaling ``softmax(W z + b)`` via L-BFGS (m=7)."""
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError("val_logits must have at least 2 classes for matrix scaling")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(logits) != len(labels):
        raise ValueError(f"val_logits length ({len(logits)}) != val_labels length ({len(labels)})")
    off_reg = _require_nonneg_float(l2_offdiag, "l2_offdiag")
    b_reg = _require_nonneg_float(l2_bias, "l2_bias")
    d_reg = _require_nonneg_float(l2_diag, "l2_diag")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    nll_before = _nll_grad_hess_beta(logits, labels, 1.0)[0]
    x0 = [1.0 if i == j else 0.0 for i in range(n_classes) for j in range(n_classes)] + [
        0.0
    ] * n_classes

    def _obj(p: Sequence[float]) -> Tuple[float, List[float]]:
        return _odir_linear_softmax_obj_grad(
            p, logits, labels, n_classes, off_reg, b_reg, l2_diag=d_reg
        )

    opt_params, _, _, converged, iters = _lbfgs_minimize(
        _obj, x0, m=7, max_iter=max_it, gtol=grad_tol
    )
    weights, biases = _unpack_matrix_bias(opt_params, n_classes)
    cal_probs = _apply_matrix_bias_softmax(logits, weights, biases)
    nll_after = nll(cal_probs, labels)
    if nll_after > nll_before:
        weights = [[1.0 if i == j else 0.0 for j in range(n_classes)] for i in range(n_classes)]
        biases = [0.0] * n_classes
        nll_after = nll_before

    return {
        "calibrator_type": "matrix_scaling",
        "weights": weights,
        "biases": biases,
        "l2_offdiag": off_reg,
        "l2_bias": b_reg,
        "l2_diag": d_reg,
        "n_classes": n_classes,
        "val_nll_before": nll_before,
        "val_nll_after": nll_after,
        "converged": converged,
        "iterations": iters,
    }


def _log_clip_probs(probs: Sequence[Sequence[float]], clip_eps: float = 1e-12) -> List[List[float]]:
    return [[math.log(min(max(p, clip_eps), 1.0)) for p in row] for row in probs]


def fit_dirichlet_calibration(
    val_probs: Any,
    val_labels: Any,
    l2_offdiag: float = 1e-2,
    l2_bias: float = 1e-2,
    *,
    l2_diag: float = 0.0,
    clip_eps: float = 1e-12,
    max_iter: int = 200,
    tol: float = 1e-7,
) -> Dict[str, Any]:
    """Fit ODIR-regularized Dirichlet calibration (Kull et al., NeurIPS 2019).

    Applies ``softmax(W * log(clip(p, clip_eps, 1.0)) + b)`` fit via pure-stdlib
    L-BFGS (``m=7``) with off-diagonal penalty ``l2_offdiag`` and bias penalty ``l2_bias``.
    """
    probs = _to_prob_matrix(val_probs, "val_probs")
    n_classes = len(probs[0])
    if n_classes < 2:
        raise ValueError("val_probs must have at least 2 classes for Dirichlet calibration")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(probs) != len(labels):
        raise ValueError(f"val_probs length ({len(probs)}) != val_labels length ({len(labels)})")
    off_reg = _require_nonneg_float(l2_offdiag, "l2_offdiag")
    b_reg = _require_nonneg_float(l2_bias, "l2_bias")
    d_reg = _require_nonneg_float(l2_diag, "l2_diag")
    eps = _require_pos_float(clip_eps, "clip_eps")
    if eps >= 1.0:
        raise ValueError(f"clip_eps must be < 1.0, got {eps}")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    nll_before = nll(probs, labels)
    log_feats = _log_clip_probs(probs, clip_eps=eps)
    x0 = [1.0 if i == j else 0.0 for i in range(n_classes) for j in range(n_classes)] + [
        0.0
    ] * n_classes

    def _obj(p: Sequence[float]) -> Tuple[float, List[float]]:
        return _odir_linear_softmax_obj_grad(
            p, log_feats, labels, n_classes, off_reg, b_reg, l2_diag=d_reg
        )

    opt_params, _, _, converged, iters = _lbfgs_minimize(
        _obj, x0, m=7, max_iter=max_it, gtol=grad_tol
    )
    weights, biases = _unpack_matrix_bias(opt_params, n_classes)
    cal_probs = _apply_matrix_bias_softmax(log_feats, weights, biases)
    nll_after = nll(cal_probs, labels)
    if nll_after > nll_before:
        weights = [[1.0 if i == j else 0.0 for j in range(n_classes)] for i in range(n_classes)]
        biases = [0.0] * n_classes
        nll_after = nll_before

    out: Dict[str, Any] = {
        "calibrator_type": "dirichlet_calibration",
        "weights": weights,
        "biases": biases,
        "l2_offdiag": off_reg,
        "l2_bias": b_reg,
        "l2_diag": d_reg,
        "clip_eps": eps,
        "n_classes": n_classes,
        "val_nll_before": nll_before,
        "val_nll_after": nll_after,
        "converged": converged,
        "iterations": iters,
    }
    if len(labels) < 5 * n_classes * n_classes:
        out["small_sample_warning"] = True
        out["small_sample_note"] = (
            f"n_cal={len(labels)} < 5 * n_classes^2 ({5 * n_classes * n_classes}); "
            "with unregularized diagonal (l2_diag=0.0 by default), Dirichlet "
            "calibration may overfit or reach max_iter before convergence."
        )
    return out


def _fit_binary_platt(
    scores: Sequence[float],
    binary_targets: Sequence[int],
    *,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> Tuple[float, float, bool, int]:
    """Fit Platt (1999) sigmoid ``sigma(a * x + b)`` with Bayesian target smoothing."""
    n = len(scores)
    n_pos = sum(binary_targets)
    n_neg = n - n_pos
    t_pos = (n_pos + 1.0) / (n_pos + 2.0)
    t_neg = 1.0 / (n_neg + 2.0)
    targets = [t_pos if y == 1 else t_neg for y in binary_targets]

    if n_pos == 0 or n_neg == 0:
        prior = (n_pos + 1.0) / (n + 2.0)
        return 0.0, math.log(prior / (1.0 - prior)), True, 1

    a = 1.0
    b = math.log((n_pos + 1.0) / (n_neg + 1.0))

    def _loss_grad_hess(a_val: float, b_val: float) -> Tuple[float, float, float, float, float, float]:
        loss = 0.0
        ga = 0.0
        gb = 0.0
        haa = 0.0
        hab = 0.0
        hbb = 0.0
        for x, t in zip(scores, targets):
            s = a_val * x + b_val
            # Numerically stable binary cross-entropy: log(1 + exp(s)) - t * s
            if s >= 0.0:
                bce = s + math.log1p(math.exp(-s)) - t * s if s < 709.0 else s - t * s
            else:
                bce = math.log1p(math.exp(s)) - t * s if s > -709.0 else -t * s
            p = _safe_sigmoid(s)
            diff = p - t
            w = p * (1.0 - p)
            loss += bce
            ga += diff * x
            gb += diff
            haa += w * x * x
            hab += w * x
            hbb += w
        inv_n = 1.0 / n
        return loss * inv_n, ga * inv_n, gb * inv_n, haa * inv_n, hab * inv_n, hbb * inv_n

    f_cur, ga, gb, haa, hab, hbb = _loss_grad_hess(a, b)
    converged = False
    iters = 0
    for it in range(1, max_iter + 1):
        iters = it
        if max(abs(ga), abs(gb)) <= tol:
            converged = True
            break
        direction: Optional[List[float]] = None
        for ridge in (1e-9, 1e-7, 1e-5, 1e-3, 1e-1):
            sol = _solve_linear_system([[haa + ridge, hab], [hab, hbb + ridge]], [-ga, -gb])
            if sol is not None and (ga * sol[0] + gb * sol[1]) < 0.0:
                direction = sol
                break
        if direction is None:
            direction = [-ga, -gb]
        dd = ga * direction[0] + gb * direction[1]
        if dd >= 0.0:
            break
        step = 1.0
        accepted = False
        while step >= 1e-10:
            a_cand = a + step * direction[0]
            b_cand = b + step * direction[1]
            fc, gac, gbc, haac, habc, hbbc = _loss_grad_hess(a_cand, b_cand)
            if math.isfinite(fc) and fc <= f_cur + 1e-4 * step * dd:
                a, b = a_cand, b_cand
                f_cur, ga, gb, haa, hab, hbb = fc, gac, gbc, haac, habc, hbbc
                accepted = True
                if max(abs(ga), abs(gb)) <= tol:
                    converged = True
                elif max(abs(step * direction[0]), abs(step * direction[1])) <= 1e-14:
                    accepted = False
                break
            step *= 0.5
        if converged or not accepted:
            break

    return a, b, converged, iters


def fit_platt_ovr(
    val_logits: Any,
    val_labels: Any,
    *,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> Dict[str, Any]:
    """Fit one-vs-rest 2-parameter Platt scaling per class with safe row renormalization."""
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError("val_logits must have at least 2 classes for Platt OvR")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(logits) != len(labels):
        raise ValueError(f"val_logits length ({len(logits)}) != val_labels length ({len(labels)})")
    max_it = _require_int(max_iter, "max_iter", min_value=1)
    grad_tol = _require_pos_float(tol, "tol")

    nll_before = _nll_grad_hess_beta(logits, labels, 1.0)[0]
    params: List[Tuple[float, float]] = []
    all_conv = True
    total_iters = 0
    for c in range(n_classes):
        col = [row[c] for row in logits]
        bin_y = [1 if y == c else 0 for y in labels]
        a_c, b_c, conv_c, it_c = _fit_binary_platt(col, bin_y, max_iter=max_it, tol=grad_tol)
        params.append((a_c, b_c))
        all_conv = all_conv and conv_c
        total_iters += it_c

    cal_probs: List[List[float]] = []
    zero_row_indices: List[int] = []
    for i, row in enumerate(logits):
        raw_p = [_safe_sigmoid(params[c][0] * row[c] + params[c][1]) for c in range(n_classes)]
        norm_p, is_zero = _safe_row_renorm(raw_p)
        if is_zero:
            zero_row_indices.append(i)
        cal_probs.append(norm_p)

    return {
        "calibrator_type": "platt_ovr",
        "params": params,
        "n_classes": n_classes,
        "n_zero_rows": len(zero_row_indices),
        "zero_row_indices": zero_row_indices,
        "val_nll_before": nll_before,
        "val_nll_after": nll(cal_probs, labels),
        "converged": all_conv,
        "iterations": total_iters,
    }


def _fit_pav_isotonic(scores: Sequence[float], binary_targets: Sequence[int]) -> Dict[str, List[float]]:
    """Tie-invariant O(n log n) Pool Adjacent Violators (PAV) isotonic regression."""
    pairs = sorted(zip(scores, binary_targets), key=lambda item: item[0])
    # Pre-aggregate duplicate score values so identical scores share one block.
    blocks: List[List[float]] = []  # [sum_y, count, x_min, x_max]
    for x, y in pairs:
        if blocks and blocks[-1][3] == x:
            blocks[-1][0] += float(y)
            blocks[-1][1] += 1.0
        else:
            blocks.append([float(y), 1.0, float(x), float(x)])
        while len(blocks) >= 2:
            prev_mean = blocks[-2][0] / blocks[-2][1]
            cur_mean = blocks[-1][0] / blocks[-1][1]
            if prev_mean > cur_mean:
                merged = blocks.pop()
                blocks[-1][0] += merged[0]
                blocks[-1][1] += merged[1]
                blocks[-1][3] = merged[3]
            else:
                break

    return {
        "x_min": [b[2] for b in blocks],
        "x_max": [b[3] for b in blocks],
        "values": [min(1.0, max(0.0, b[0] / b[1])) for b in blocks],
    }


def _eval_pav_isotonic(model: Mapping[str, Sequence[float]], x: float) -> float:
    x_min = model["x_min"]
    x_max = model["x_max"]
    values = model["values"]
    if not values:
        raise ValueError("Empty isotonic model")
    if x <= x_max[0]:
        return float(values[0])
    if x >= x_min[-1]:
        return float(values[-1])
    # Find rightmost block with x_max <= x via bisect_right.
    idx = bisect_right(x_max, x) - 1
    if idx < 0:
        return float(values[0])
    if idx + 1 >= len(values):
        return float(values[-1])
    if x <= x_max[idx]:
        return float(values[idx])
    nxt_min = x_min[idx + 1]
    if x >= nxt_min:
        return float(values[idx + 1])
    span = nxt_min - x_max[idx]
    if span <= 0.0:
        return float(values[idx + 1])
    frac = (x - x_max[idx]) / span
    return float(values[idx] + frac * (values[idx + 1] - values[idx]))


def _looks_like_prob_matrix(matrix: Sequence[Sequence[float]]) -> bool:
    for row in matrix:
        for p in row:
            if p < 0.0 or p > 1.0:
                return False
        if abs(math.fsum(row) - 1.0) > 1e-5:
            return False
    return True


def fit_isotonic_ovr(
    val_scores_or_probs: Any,
    val_labels: Any,
    *,
    input_kind: Optional[str] = None,
) -> Dict[str, Any]:
    """Fit one-vs-rest O(n log n) PAV isotonic regression per class with safe renorm.

    Accepts probability matrices (rows summing to 1), raw logits (pass
    ``input_kind="logits"`` to compute ``val_nll_before`` via softmax), or
    arbitrary finite score matrices (``val_nll_before`` is ``None`` so arbitrary
    scores are never passed to softmax NLL). Flags any validation rows where all
    K isotonic estimates equal zero (``n_zero_rows`` / ``zero_row_indices``),
    substituting uniform ``1 / K`` safely.
    """
    if input_kind not in (None, "probs", "logits", "scores"):
        raise ValueError(
            f"input_kind must be None, 'probs', 'logits', or 'scores'; got {input_kind!r}"
        )
    if input_kind == "probs":
        matrix = _to_prob_matrix(val_scores_or_probs, "val_scores_or_probs")
        resolved_kind = "probs"
    else:
        matrix = _to_matrix(val_scores_or_probs, "val_scores_or_probs")
        if input_kind is not None:
            resolved_kind = input_kind
        else:
            resolved_kind = "probs" if _looks_like_prob_matrix(matrix) else "scores"
    n_classes = len(matrix[0])
    if n_classes < 2:
        raise ValueError("val_scores_or_probs must have at least 2 classes for isotonic OvR")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(matrix) != len(labels):
        raise ValueError(
            f"val_scores_or_probs length ({len(matrix)}) != val_labels length ({len(labels)})"
        )

    nll_before: Optional[float]
    if resolved_kind == "probs":
        nll_before = nll(matrix, labels, from_logits=False)
    elif resolved_kind == "logits":
        nll_before = nll(matrix, labels, from_logits=True)
    else:
        nll_before = None

    models: List[Dict[str, List[float]]] = []
    for c in range(n_classes):
        col = [row[c] for row in matrix]
        bin_y = [1 if y == c else 0 for y in labels]
        models.append(_fit_pav_isotonic(col, bin_y))

    cal_probs: List[List[float]] = []
    zero_row_indices: List[int] = []
    for i, row in enumerate(matrix):
        raw_p = [_eval_pav_isotonic(models[c], row[c]) for c in range(n_classes)]
        norm_p, is_zero = _safe_row_renorm(raw_p)
        if is_zero:
            zero_row_indices.append(i)
        cal_probs.append(norm_p)

    return {
        "calibrator_type": "isotonic_ovr",
        "models": models,
        "input_kind": resolved_kind,
        "n_classes": n_classes,
        "n_zero_rows": len(zero_row_indices),
        "zero_row_indices": zero_row_indices,
        "val_nll_before": nll_before,
        "val_nll_after": nll(cal_probs, labels),
        "converged": True,
        "iterations": n_classes,
    }


def _apply_scaling_binning_row(
    row_logits: Sequence[float],
    temperature: float,
    bin_edges: Sequence[float],
    bin_values: Sequence[float],
    *,
    prob_eps: float = 1e-6,
) -> List[float]:
    probs = list(softmax_temperature(row_logits, temperature))
    k = len(probs)
    top_idx = max(range(k), key=lambda c: (probs[c], -c))
    top_p = probs[top_idx]
    b_idx = bisect_right(bin_edges, top_p)
    if b_idx >= len(bin_values):
        b_idx = len(bin_values) - 1
    target_top = min(1.0 - prob_eps, max(prob_eps, float(bin_values[b_idx])))
    rest_sum = math.fsum(probs[c] for c in range(k) if c != top_idx)
    runner_up_idx = max((c for c in range(k) if c != top_idx), key=lambda c: (probs[c], -c))
    if rest_sum <= 1e-15:
        min_top = 1.0 / k
    else:
        runner_up_p = probs[runner_up_idx]
        min_top = runner_up_p / (rest_sum + runner_up_p)
    # Prevent argmax flips when the empirical bin accuracy falls below the rescaled runner-up.
    if target_top < min_top or (runner_up_idx < top_idx and target_top <= min_top):
        bump = 1e-12 if runner_up_idx < top_idx else 0.0
        target_top = min(1.0 - prob_eps, min_top + bump)
    rem_mass = 1.0 - target_top
    out = [0.0] * k
    out[top_idx] = target_top
    if rest_sum <= 1e-15:
        share = rem_mass / (k - 1)
        for c in range(k):
            if c != top_idx:
                out[c] = share
    else:
        scale = rem_mass / rest_sum
        for c in range(k):
            if c != top_idx:
                out[c] = probs[c] * scale
    return out


def fit_scaling_binning(
    val_logits: Any,
    val_labels: Any,
    n_bins: int = 15,
) -> Dict[str, Any]:
    """Fit Kumar et al. (NeurIPS 2019) scaling-binning calibrator on logits.

    First applies convex temperature scaling, then groups top-1 confidences into
    uniform-mass (quantile) bins (merging tied bin boundaries for tie invariance)
    and replaces top-1 confidence with each bin's empirical accuracy while
    proportionally re-normalizing the remaining ``K - 1`` class probabilities.
    """
    logits = _to_matrix(val_logits, "val_logits")
    n_classes = len(logits[0])
    if n_classes < 2:
        raise ValueError("val_logits must have at least 2 classes for scaling-binning")
    labels = _to_class_indices(val_labels, n_classes, "val_labels")
    if len(logits) != len(labels):
        raise ValueError(f"val_logits length ({len(logits)}) != val_labels length ({len(labels)})")
    m = _require_int(n_bins, "n_bins", min_value=1)

    ts = fit_temperature_scaling(logits, labels)
    cal_probs = [softmax_temperature(row, ts.temperature) for row in logits]
    confs, correct = _confidences_and_correct(cal_probs, labels)

    n = len(confs)
    k_bins = min(m, n)
    order = sorted(range(n), key=lambda i: (confs[i], i))
    base, rem = divmod(n, k_bins)
    raw_chunks: List[Tuple[float, float, int, int, float]] = []
    start = 0
    for b in range(k_bins):
        size = base + (1 if b < rem else 0)
        chunk = order[start : start + size]
        start += size
        c_min = confs[chunk[0]]
        c_max = confs[chunk[-1]]
        hits = sum(1 for i in chunk if correct[i])
        conf_sum = math.fsum(confs[i] for i in chunk)
        raw_chunks.append((c_min, c_max, size, hits, conf_sum))

    # Merge adjacent chunks whose confidence boundaries tie for strict tie invariance.
    merged: List[List[float]] = []  # [c_min, c_max, count, hits, conf_sum]
    for c_min, c_max, size, hits, conf_sum in raw_chunks:
        if merged and c_min <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], c_max)
            merged[-1][2] += size
            merged[-1][3] += hits
            merged[-1][4] += conf_sum
        else:
            merged.append([c_min, c_max, float(size), float(hits), conf_sum])

    bin_edges = [0.5 * (merged[i][1] + merged[i + 1][0]) for i in range(len(merged) - 1)]
    bin_values = [b[3] / b[2] for b in merged]
    bin_counts = [int(b[2]) for b in merged]
    bin_mean_confs = [b[4] / b[2] for b in merged]

    sb_probs = [
        _apply_scaling_binning_row(row, ts.temperature, bin_edges, bin_values)
        for row in logits
    ]
    return {
        "calibrator_type": "scaling_binning",
        "temperature": ts.temperature,
        "n_bins": m,
        "n_bins_effective": len(bin_values),
        "bin_edges": bin_edges,
        "bin_values": bin_values,
        "bin_counts": bin_counts,
        "bin_mean_confs": bin_mean_confs,
        "n_classes": n_classes,
        "val_nll_before": ts.val_nll_before,
        "val_nll_after": nll(sb_probs, labels),
        "converged": ts.converged,
        "iterations": ts.iterations,
    }


def apply_calibrator(
    calibrator: Any,
    logits_or_probs: Any,
    *,
    extraction_statuses: Optional[Any] = None,
) -> List[List[float]]:
    """Apply a fitted calibrator (dict or ``TemperatureScalingResult``) to new inputs."""
    if isinstance(calibrator, TemperatureScalingResult):
        logits = _to_matrix(logits_or_probs, "logits")
        return [list(softmax_temperature(row, calibrator.temperature)) for row in logits]

    if not isinstance(calibrator, Mapping) or "calibrator_type" not in calibrator:
        raise ValueError(
            "calibrator must be a TemperatureScalingResult or a dict with 'calibrator_type'"
        )
    ctype = calibrator["calibrator_type"]
    expected_k = calibrator.get("n_classes")

    if ctype == "extraction_conditioned_temperature_scaling":
        if extraction_statuses is None:
            raise ValueError(
                "extraction_conditioned_temperature_scaling requires extraction_statuses"
            )
        probs = apply_extraction_conditioned_temperature_scaling(
            calibrator, logits_or_probs, extraction_statuses
        )
        assert isinstance(probs, list)
        return probs

    if ctype == "temperature_scaling":
        logits = _to_matrix(logits_or_probs, "logits")
        if expected_k is not None and len(logits[0]) != expected_k:
            raise ValueError(f"Expected {expected_k} classes, got {len(logits[0])}")
        temp = _require_pos_float(calibrator["temperature"], "temperature")
        return [list(softmax_temperature(row, temp)) for row in logits]

    if ctype == "vector_scaling":
        logits = _to_matrix(logits_or_probs, "logits")
        scales = _to_float_list(calibrator["scales"], "scales")
        biases = _to_float_list(calibrator["biases"], "biases")
        k = len(scales)
        if len(biases) != k or len(logits[0]) != k:
            raise ValueError(f"vector_scaling dimension mismatch: expected {k}, got {len(logits[0])}")
        return [
            list(softmax_temperature([scales[j] * row[j] + biases[j] for j in range(k)], 1.0))
            for row in logits
        ]

    if ctype == "matrix_scaling":
        logits = _to_matrix(logits_or_probs, "logits")
        weights = _to_matrix(calibrator["weights"], "weights")
        biases = _to_float_list(calibrator["biases"], "biases")
        k = len(biases)
        if len(weights) != k or len(weights[0]) != k or len(logits[0]) != k:
            raise ValueError(f"matrix_scaling dimension mismatch: expected {k}, got {len(logits[0])}")
        return _apply_matrix_bias_softmax(logits, weights, biases)

    if ctype == "dirichlet_calibration":
        probs = _to_prob_matrix(logits_or_probs, "probs")
        weights = _to_matrix(calibrator["weights"], "weights")
        biases = _to_float_list(calibrator["biases"], "biases")
        eps = _require_pos_float(calibrator.get("clip_eps", 1e-12), "clip_eps")
        k = len(biases)
        if len(weights) != k or len(weights[0]) != k or len(probs[0]) != k:
            raise ValueError(
                f"dirichlet_calibration dimension mismatch: expected {k}, got {len(probs[0])}"
            )
        return _apply_matrix_bias_softmax(_log_clip_probs(probs, clip_eps=eps), weights, biases)

    if ctype == "platt_ovr":
        logits = _to_matrix(logits_or_probs, "logits")
        params = calibrator["params"]
        if not _is_seq(params) or len(params) == 0:
            raise ValueError("platt_ovr params must be a non-empty sequence of (a, b) pairs")
        k = len(params)
        if expected_k is not None and k != expected_k:
            raise ValueError(f"platt_ovr dimension mismatch: params has {k}, expected {expected_k}")
        if len(logits[0]) != k:
            raise ValueError(f"platt_ovr dimension mismatch: expected {k}, got {len(logits[0])}")
        validated_params: List[Tuple[float, float]] = []
        for c in range(k):
            pair = params[c]
            if not _is_seq(pair) or len(pair) != 2:
                raise ValueError(f"platt_ovr params[{c}] must be a finite (a, b) pair")
            a_c, b_c = _to_float_list(pair, f"platt_ovr.params[{c}]")
            validated_params.append((a_c, b_c))
        out: List[List[float]] = []
        for row in logits:
            raw_p = [
                _safe_sigmoid(validated_params[c][0] * row[c] + validated_params[c][1])
                for c in range(k)
            ]
            norm_p, _ = _safe_row_renorm(raw_p)
            out.append(norm_p)
        return out

    if ctype == "isotonic_ovr":
        matrix = _to_matrix(logits_or_probs, "scores_or_probs")
        models = calibrator["models"]
        k = len(models)
        if len(matrix[0]) != k:
            raise ValueError(f"isotonic_ovr dimension mismatch: expected {k}, got {len(matrix[0])}")
        out = []
        for row in matrix:
            raw_p = [_eval_pav_isotonic(models[c], row[c]) for c in range(k)]
            norm_p, _ = _safe_row_renorm(raw_p)
            out.append(norm_p)
        return out

    if ctype == "scaling_binning":
        logits = _to_matrix(logits_or_probs, "logits")
        if expected_k is not None and len(logits[0]) != expected_k:
            raise ValueError(f"scaling_binning dimension mismatch: expected {expected_k}, got {len(logits[0])}")
        temp = _require_pos_float(calibrator["temperature"], "temperature")
        raw_edges = calibrator["bin_edges"]
        if not _is_seq(raw_edges):
            raise ValueError("scaling_binning bin_edges must be a sequence")
        edges = _to_float_list(raw_edges, "bin_edges") if len(raw_edges) > 0 else []
        vals = _to_float_list(calibrator["bin_values"], "bin_values")
        if len(edges) != len(vals) - 1:
            raise ValueError(
                f"scaling_binning bin_edges length ({len(edges)}) must equal len(bin_values) - 1 ({len(vals) - 1})"
            )
        if any(edges[i] > edges[i + 1] for i in range(len(edges) - 1)):
            raise ValueError("scaling_binning bin_edges must be sorted non-decreasing")
        return [_apply_scaling_binning_row(row, temp, edges, vals) for row in logits]

    raise ValueError(f"Unknown calibrator_type: {ctype!r}")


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
    """Compute top-1 equal-mass (quantile) Adaptive ECE with tie-merged bins.

    Bins only the top-1 predicted class confidence, merging adjacent bins that
    share a tied boundary value for strict input-order invariance. For all-class
    equal-mass Adaptive Calibration Error (ACE, Nixon et al. 2019), use
    ``classwise_ece(probs, labels, n_bins=n_bins, adaptive=True)``.
    """
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    n = len(confs)
    bins = _assign_equal_mass_bins(confs, m)
    err = 0.0
    for chunk in bins:
        if not chunk:
            continue
        acc_b = math.fsum(1.0 for i in chunk if correct[i]) / len(chunk)
        conf_b = math.fsum(confs[i] for i in chunk) / len(chunk)
        err += (len(chunk) / n) * abs(acc_b - conf_b)
    return err


def _assign_equal_width_bins(values: Sequence[float], n_bins: int) -> List[List[int]]:
    bins: List[List[int]] = [[] for _ in range(n_bins)]
    for idx, val in enumerate(values):
        if val <= 0.0:
            b = 0
        elif val >= 1.0:
            b = n_bins - 1
        else:
            b = min(n_bins - 1, int(math.ceil(val * n_bins)) - 1)
            if b < 0:
                b = 0
        bins[b].append(idx)
    return bins


def _assign_equal_mass_bins(values: Sequence[float], n_bins: int) -> List[List[int]]:
    n = len(values)
    k_bins = min(n_bins, n)
    order = sorted(range(n), key=lambda i: (values[i], i))
    base, rem = divmod(n, k_bins)
    raw_bins: List[List[int]] = []
    start = 0
    for b in range(k_bins):
        size = base + (1 if b < rem else 0)
        raw_bins.append(order[start : start + size])
        start += size
    # Merge adjacent chunks sharing a tied boundary value for strict tie invariance.
    merged: List[List[int]] = []
    for chunk in raw_bins:
        if not chunk:
            continue
        if merged and values[chunk[0]] <= values[merged[-1][-1]]:
            merged[-1].extend(chunk)
        else:
            merged.append(list(chunk))
    return merged


def classwise_ece(
    probs: Any,
    labels: Any,
    n_bins: int = 15,
    adaptive: bool = False,
) -> float:
    """Compute classwise Static/Adaptive Calibration Error (Nixon et al., 2019).

    Averages the marginal binary ECE over all ``K`` classes:
    - ``adaptive=False``: equal-width binning (Static Calibration Error, SCE).
    - ``adaptive=True``: equal-mass quantile binning (Adaptive Calibration Error, ACE).
    """
    if not isinstance(adaptive, bool):
        raise ValueError("adaptive must be a bool")
    m = _require_int(n_bins, "n_bins", min_value=1)
    matrix = _to_prob_matrix(probs, "probs")
    n_classes = len(matrix[0])
    idx_labels = _to_class_indices(labels, n_classes, "labels")
    if len(matrix) != len(idx_labels):
        raise ValueError("probs and labels lengths must match")
    n = len(matrix)

    per_class_err = 0.0
    for c in range(n_classes):
        col_p = [row[c] for row in matrix]
        col_y = [1.0 if y == c else 0.0 for y in idx_labels]
        bins = _assign_equal_mass_bins(col_p, m) if adaptive else _assign_equal_width_bins(col_p, m)
        ece_c = 0.0
        for idxs in bins:
            if not idxs:
                continue
            acc_b = math.fsum(col_y[i] for i in idxs) / len(idxs)
            conf_b = math.fsum(col_p[i] for i in idxs) / len(idxs)
            ece_c += (len(idxs) / n) * abs(acc_b - conf_b)
        per_class_err += ece_c
    return per_class_err / n_classes


def debiased_ece_l2(
    probs: Any,
    labels: Any,
    n_bins: int = 15,
) -> float:
    """Compute debiased L2 calibration error (Kumar et al., NeurIPS 2019).

    Computes ``sqrt(max(0.0, sum_b (n_b / N) * [(acc_b - conf_b)^2 - acc_b*(1-acc_b)/(n_b-1)]))``
    across equal-width top-1 confidence bins (omitting the variance bias term for
    singleton bins where ``n_b < 2``).
    """
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    n = len(confs)
    bins = _assign_equal_width_bins(confs, m)
    debiased_sq = 0.0
    for idxs in bins:
        nb = len(idxs)
        if nb == 0:
            continue
        acc_b = math.fsum(1.0 for i in idxs if correct[i]) / nb
        conf_b = math.fsum(confs[i] for i in idxs) / nb
        plugin = (acc_b - conf_b) * (acc_b - conf_b)
        bias = (acc_b * (1.0 - acc_b) / (nb - 1)) if nb >= 2 else 0.0
        debiased_sq += (nb / n) * (plugin - bias)
    return math.sqrt(max(0.0, debiased_sq))


def reliability_diagram_bins(
    probs: Any,
    labels: Any,
    n_bins: int = 15,
    adaptive: bool = False,
) -> List[Dict[str, Any]]:
    """Return top-1 reliability diagram bin summaries preserving empty bins as ``None``."""
    if not isinstance(adaptive, bool):
        raise ValueError("adaptive must be a bool")
    m = _require_int(n_bins, "n_bins", min_value=1)
    confs, correct = _confidences_and_correct(probs, labels)
    if adaptive:
        bins = _assign_equal_mass_bins(confs, m)
    else:
        bins = _assign_equal_width_bins(confs, m)

    out: List[Dict[str, Any]] = []
    for b_idx, idxs in enumerate(bins):
        if adaptive:
            bin_lo = min(confs[i] for i in idxs)
            bin_hi = max(confs[i] for i in idxs)
        else:
            bin_lo = b_idx / m
            bin_hi = (b_idx + 1) / m
        if not idxs:
            out.append(
                {
                    "bin_lo": bin_lo,
                    "bin_hi": bin_hi,
                    "count": 0,
                    "mean_conf": None,
                    "mean_acc": None,
                    "gap": None,
                }
            )
            continue
        mean_conf = math.fsum(confs[i] for i in idxs) / len(idxs)
        mean_acc = math.fsum(1.0 for i in idxs if correct[i]) / len(idxs)
        out.append(
            {
                "bin_lo": bin_lo,
                "bin_hi": bin_hi,
                "count": len(idxs),
                "mean_conf": mean_conf,
                "mean_acc": mean_acc,
                "gap": mean_acc - mean_conf,
            }
        )
    return out


def stratified_calibration_report(
    probs: Any,
    labels: Any,
    strata: Any,
    n_bins: int = 15,
) -> Dict[Any, Dict[str, Any]]:
    """Compute calibration and selective-risk metrics broken down by stratum."""
    m = _require_int(n_bins, "n_bins", min_value=1)
    matrix = _to_prob_matrix(probs, "probs")
    n_classes = len(matrix[0])
    idx_labels = _to_class_indices(labels, n_classes, "labels")
    n = len(matrix)
    if len(idx_labels) != n:
        raise ValueError("probs and labels lengths must match")
    if not _is_seq(strata) or len(strata) != n:
        raise ValueError("strata must be a sequence matching probs length")

    groups: Dict[Any, List[int]] = {}
    for i in range(n):
        groups.setdefault(strata[i], []).append(i)

    report: Dict[Any, Dict[str, Any]] = {}
    for key in sorted(groups.keys(), key=lambda x: (type(x).__name__, str(x))):
        idxs = groups[key]
        sub_p = [matrix[i] for i in idxs]
        sub_y = [idx_labels[i] for i in idxs]
        confs_s, corr_s = _confidences_and_correct(sub_p, sub_y)
        rc = risk_coverage_curve(confs_s, corr_s)
        report[key] = {
            "n": len(idxs),
            "nll": nll(sub_p, sub_y),
            "brier": brier_score(sub_p, sub_y),
            "ece": ece(sub_p, sub_y, n_bins=m),
            "adaptive_ece": adaptive_ece(sub_p, sub_y, n_bins=m),
            "classwise_ece": classwise_ece(sub_p, sub_y, n_bins=m, adaptive=False),
            "mce": mce(sub_p, sub_y, n_bins=m),
            "aurc": rc["aurc"],
            "excess_aurc": rc["excess_aurc"],
        }
    return report


def _to_bounded_loss_list(errors: Any, loss_bound: float, name: str = "errors") -> List[float]:
    if not _is_seq(errors) or len(errors) == 0:
        raise ValueError(f"{name} must be a non-empty sequence")
    out: List[float] = []
    for i in range(len(errors)):
        raw = errors[i]
        if hasattr(raw, "item"):
            raw = raw.item()
        if isinstance(raw, bool):
            val = 1.0 if raw else 0.0
        elif isinstance(raw, (int, float)):
            val = float(raw)
        else:
            raise ValueError(f"{name}[{i}] must be a bool or finite real in [0, {loss_bound}]")
        if not math.isfinite(val) or val < 0.0 or val > loss_bound:
            raise ValueError(f"{name}[{i}]={val!r} must be finite in [0.0, {loss_bound}]")
        out.append(val)
    return out


def _to_binary_error_list(errors: Any, name: str = "errors") -> List[int]:
    if not _is_seq(errors) or len(errors) == 0:
        raise ValueError(f"{name} must be a non-empty sequence")
    out: List[int] = []
    for i in range(len(errors)):
        raw = errors[i]
        if hasattr(raw, "item"):
            raw = raw.item()
        if isinstance(raw, bool):
            out.append(1 if raw else 0)
        elif isinstance(raw, int) and raw in (0, 1):
            out.append(raw)
        else:
            raise ValueError(f"{name}[{i}] must be binary (bool or 0/1), got {raw!r}")
    return out


def fit_crc_threshold(
    scores: Any,
    errors: Any,
    alpha: float,
    loss_bound: float = 1.0,
) -> Dict[str, Any]:
    """Fit Angelopoulos et al. (ICLR 2024) Conformal Risk Control threshold.

    Applies strictly to the **monotone marginal abstention error**
    ``L_i(tau) = e_i * 1[score_i >= tau]``, selecting the smallest threshold ``tau``
    satisfying the exact finite-sample rule::

        (n / (n + 1)) * R_n(tau) + B / (n + 1) <= alpha

    where ``R_n(tau) = (1 / n) * sum_i e_i * 1[score_i >= tau]`` and ``B = loss_bound``.
    This does NOT control conditional risk ``P(error | score >= tau)``; use
    ``fit_ltt_conditional_risk_threshold`` for high-probability conditional control.
    """
    score_vals = _to_float_list(scores, "scores")
    bound = _require_pos_float(loss_bound, "loss_bound")
    err_vals = _to_bounded_loss_list(errors, bound, "errors")
    if len(score_vals) != len(err_vals):
        raise ValueError(f"scores length ({len(score_vals)}) != errors length ({len(err_vals)})")
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError("alpha must be a finite real in [0.0, loss_bound]")
    alpha_f = float(alpha)
    if not math.isfinite(alpha_f) or alpha_f < 0.0 or alpha_f > bound:
        raise ValueError(f"alpha must be in [0.0, {bound}], got {alpha!r}")

    n = len(score_vals)
    # Sort descending so prefix sums give accepted set {score >= tau}.
    grouped: Dict[float, List[float]] = {}
    for s, e in zip(score_vals, err_vals):
        entry = grouped.get(s)
        if entry is None:
            grouped[s] = [1.0, e]
        else:
            entry[0] += 1.0
            entry[1] += e

    unique_desc = sorted(grouped.keys(), reverse=True)
    # Empty accept set (threshold = +inf) has CRC risk B / (n + 1).
    candidates: List[Tuple[float, int, float]] = [(math.inf, 0, 0.0)]
    cum_cnt = 0
    cum_err = 0.0
    for tau in unique_desc:
        cnt, err_sum = grouped[tau]
        cum_cnt += int(cnt)
        cum_err += err_sum
        candidates.append((tau, cum_cnt, cum_err))

    # Find smallest threshold where every tau' >= tau satisfies CRC inequality.
    # Monotonicity guarantees scanning from +inf downward and stopping at first failure works.
    best: Optional[Tuple[float, int, float, float]] = None
    for tau, n_acc, err_sum in candidates:
        emp_marginal = err_sum / n
        crc_risk = (n / (n + 1.0)) * emp_marginal + bound / (n + 1.0)
        if crc_risk <= alpha_f:
            best = (tau, n_acc, err_sum, crc_risk)
        else:
            break

    if best is None:
        return {
            "method": "crc_marginal_abstention",
            "threshold": math.inf,
            "feasible": False,
            "target_alpha": alpha_f,
            "loss_bound": bound,
            "empirical_marginal_risk": 0.0,
            "crc_upper_risk": bound / (n + 1.0),
            "empirical_conditional_risk": None,
            "coverage": 0.0,
            "n_cal": n,
            "n_accepted": 0,
            "note": (
                "Even abstaining on all samples yields B/(n+1) > alpha; "
                "marginal CRC is infeasible at this sample size."
            ),
        }

    tau_star, n_acc, err_sum, crc_risk = best
    return {
        "method": "crc_marginal_abstention",
        "threshold": tau_star,
        "feasible": True,
        "target_alpha": alpha_f,
        "loss_bound": bound,
        "empirical_marginal_risk": err_sum / n,
        "crc_upper_risk": crc_risk,
        "empirical_conditional_risk": (err_sum / n_acc) if n_acc > 0 else None,
        "coverage": n_acc / n,
        "n_cal": n,
        "n_accepted": n_acc,
        "note": (
            "Exact finite-sample guarantee for monotone marginal abstention error "
            "(n/(n+1))*R_n + B/(n+1) <= alpha, not conditional risk P(error | score >= tau)."
        ),
    }


def fit_ltt_conditional_risk_threshold(
    scores: Any,
    errors: Any,
    alpha: float,
    delta: float = 0.05,
    threshold_grid: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Fit conditional selective-risk threshold via Learn-Then-Test fixed-sequence testing.

    Scans candidate thresholds downward (from strictest to loosest) using exact
    one-sided Clopper-Pearson upper bounds ``clopper_pearson_upper(k, n_acc, delta)``
    (Geifman & El-Yaniv 2017; Angelopoulos et al. 2025). Begins testing at the
    data-independent minimum sample size ``n_min = ceil(log(delta) / log(1 - alpha))``
    (since no threshold with ``n_acc < n_min`` can reject even at ``k = 0``), and
    stops at the first failure to preserve family-wise error control ``<= delta``
    without Bonferroni loss.

    Order-statistic caveat: when ``threshold_grid`` is ``None``, candidate thresholds
    are taken from the calibration sample's own observed order statistics. Because
    selecting candidate thresholds from calibration data introduces data-dependent
    grid selection, that default mode is approximate rather than strictly
    distribution-free LTT. Supply a data-independent, fixed ``threshold_grid``
    (chosen prior to inspecting calibration errors) for rigorous finite-sample
    FWER ``<= delta`` fixed-sequence testing.
    """
    score_vals = _to_float_list(scores, "scores")
    err_vals = _to_binary_error_list(errors, "errors")
    if len(score_vals) != len(err_vals):
        raise ValueError(f"scores length ({len(score_vals)}) != errors length ({len(err_vals)})")
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError("alpha must be a finite real in [0.0, 1.0]")
    alpha_f = float(alpha)
    if not math.isfinite(alpha_f) or alpha_f < 0.0 or alpha_f > 1.0:
        raise ValueError(f"alpha must be in [0.0, 1.0], got {alpha!r}")
    if isinstance(delta, bool) or not isinstance(delta, (int, float)):
        raise ValueError("delta must be a finite real strictly in (0.0, 1.0)")
    delta_f = float(delta)
    if not math.isfinite(delta_f) or delta_f <= 0.0 or delta_f >= 1.0:
        raise ValueError(f"delta must be strictly in (0.0, 1.0), got {delta!r}")

    fixed_grid_desc: Optional[List[float]] = None
    if threshold_grid is not None:
        fixed_grid_desc = sorted(set(_to_float_list(threshold_grid, "threshold_grid")), reverse=True)

    n = len(score_vals)
    if alpha_f == 0.0:
        n_min = n + 1  # No finite sample size can prove p <= 0 with delta < 1.
    elif alpha_f == 1.0:
        n_min = 1
    else:
        n_min = max(1, int(math.ceil(math.log(delta_f) / math.log1p(-alpha_f))))

    grouped: Dict[float, List[int]] = {}
    for s, e in zip(score_vals, err_vals):
        entry = grouped.get(s)
        if entry is None:
            grouped[s] = [1, e]
        else:
            entry[0] += 1
            entry[1] += e

    unique_desc = sorted(grouped.keys(), reverse=True)
    candidate_taus = fixed_grid_desc if fixed_grid_desc is not None else unique_desc
    data_idx = 0
    cum_n = 0
    cum_k = 0
    best_tau = math.inf
    best_n = 0
    best_k = 0
    best_ucb: Optional[float] = None
    n_tested = 0
    stopped_tau: Optional[float] = None

    for tau in candidate_taus:
        while data_idx < len(unique_desc) and unique_desc[data_idx] >= tau:
            cnt, k_sum = grouped[unique_desc[data_idx]]
            cum_n += cnt
            cum_k += k_sum
            data_idx += 1
        if cum_n < n_min:
            continue
        n_tested += 1
        ucb = clopper_pearson_upper(cum_k, cum_n, delta_f)
        if ucb <= alpha_f:
            best_tau = tau
            best_n = cum_n
            best_k = cum_k
            best_ucb = ucb
        else:
            stopped_tau = tau
            break

    feasible = best_n > 0
    return {
        "method": "ltt_fst_conditional_risk",
        "grid_source": "fixed" if fixed_grid_desc is not None else "calibration_order_statistics",
        "threshold": best_tau,
        "feasible": feasible,
        "target_alpha": alpha_f,
        "delta": delta_f,
        "ucb_risk": best_ucb,
        "empirical_conditional_risk": (best_k / best_n) if best_n > 0 else None,
        "coverage": best_n / n,
        "n_cal": n,
        "n_accepted": best_n,
        "n_min": n_min,
        "n_tested": n_tested,
        "stopped_at_threshold": stopped_tau,
    }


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
    *,
    return_per_item: bool = False,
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
    out: Dict[str, Any] = {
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
    if return_per_item:
        out["per_item"] = [
            {
                "correct": (p is not None and p == t),
                "tier": tier,
                "latency_ms": lat,
                "pred": p,
            }
            for t, p, tier, lat in zip(true_labels, preds, tiers, latencies)
        ]
    return out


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
    return_per_item: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Evaluate budget-matched routing policies on a held-out evaluation split.

    Policies reported: ``rule_only``, ``tier1_only``, ``tier2_only``, ``random``
    (mean and IQR over ``random_seeds`` draws), ``naive_confidence`` (raw T=1.0 MSP
    plus uncalibrated rule hard gate), ``raw_energy`` (when ``"energy"`` is in
    ``uncertainty_methods``), ``calibrated_<method>`` for each method in
    ``uncertainty_methods`` (using T-scaled ``energy_score`` for ``"energy"``),
    ``calibrated_confidence`` (matching ``config.uncertainty_fn``), and
    budget-matched ``oracle``. Set ``return_per_item=True`` to include per-item
    ``correct``, ``tier``, ``latency_ms``, and ``pred`` entries on deterministic policies.
    """
    if not isinstance(return_per_item, bool):
        raise ValueError("return_per_item must be a bool")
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
    results["rule_only"] = _policy_summary(
        "rule_only", true_y, r_preds, r_tiers, r_lats, label_ids, 0.0, return_per_item=return_per_item
    )

    # 2. tier1_only
    results["tier1_only"] = _policy_summary(
        "tier1_only",
        true_y,
        list(t1_preds),
        ["tier1"] * n,
        lat1,
        label_ids,
        0.0,
        return_per_item=return_per_item,
    )

    # 3. tier2_only
    results["tier2_only"] = _policy_summary(
        "tier2_only",
        true_y,
        list(t2_y),
        ["tier2"] * n,
        lat2,
        label_ids,
        1.0,
        return_per_item=return_per_item,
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
    rand_entry: Dict[str, Any] = {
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
    if return_per_item:
        rand_entry["per_item"] = None
    results["random"] = rand_entry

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
        "naive_confidence",
        true_y,
        naive_preds,
        naive_tiers,
        naive_lats,
        label_ids,
        budget_f,
        return_per_item=return_per_item,
    )

    # 6. calibrated_confidence (for each uncertainty method) and raw_energy
    def _run_scored(policy_name: str, cal_scores: Sequence[float]) -> Dict[str, Any]:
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
            policy_name,
            true_y,
            preds_c,
            tiers_c,
            lats_c,
            label_ids,
            budget_f,
            return_per_item=return_per_item,
        )

    def _run_calibrated(method: str) -> Dict[str, Any]:
        if method == "energy":
            scores = [energy_score(row, temperature=cfg.temperature_t1) for row in logits]
        else:
            scores = [uncertainty_score(p, method) for p in cal_probs]
        return _run_scored(f"calibrated_{method}", scores)

    if "energy" in methods:
        raw_energy_scores = [energy_score(row, temperature=1.0) for row in logits]
        results["raw_energy"] = _run_scored("raw_energy", raw_energy_scores)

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
        "oracle",
        true_y,
        oracle_preds,
        oracle_tiers,
        oracle_lats,
        label_ids,
        budget_f,
        return_per_item=return_per_item,
    )

    return results


def fit_cascade_router_gain(
    cal_t1_scores: Any,
    cal_t1_correct: Any,
    cal_t2_correct: Any,
    n_bins: int = 10,
) -> Dict[str, Any]:
    """Fit monotone/binned expected cascade deferral gain (Dekoninck et al., 2025 style).

    Estimates net expected accuracy gain ``g(s) = E[1(t2_ok) - 1(t1_ok) | s]``
    and gross fix probability ``P(not t1_ok and t2_ok | s)`` across equal-mass
    bins ordered by Tier-1 certainty score ``s``. Antitonic Pool Adjacent
    Violators (PAV) guarantees non-increasing monotonicity of ``bin_gains``
    (``net_gain``) with increasing certainty — it does NOT separately enforce
    monotonicity of ``bin_p_fix``, which is averaged over the resulting PAV blocks.
    """
    scores = _to_float_list(cal_t1_scores, "cal_t1_scores")
    t1_ok = _require_bool_list(cal_t1_correct, "cal_t1_correct")
    t2_ok = _require_bool_list(cal_t2_correct, "cal_t2_correct")
    n = len(scores)
    if len(t1_ok) != n or len(t2_ok) != n:
        raise ValueError("cal_t1_scores, cal_t1_correct, and cal_t2_correct must share length")
    m = _require_int(n_bins, "n_bins", min_value=1)

    k_bins = min(m, n)
    order = sorted(range(n), key=lambda i: (scores[i], i))
    base, rem = divmod(n, k_bins)
    raw_chunks: List[Tuple[float, float, int, float, float, float]] = []
    start = 0
    for b in range(k_bins):
        size = base + (1 if b < rem else 0)
        chunk = order[start : start + size]
        start += size
        s_min = scores[chunk[0]]
        s_max = scores[chunk[-1]]
        fix_sum = math.fsum(1.0 for i in chunk if (not t1_ok[i]) and t2_ok[i])
        harm_sum = math.fsum(1.0 for i in chunk if t1_ok[i] and (not t2_ok[i]))
        net_sum = fix_sum - harm_sum
        raw_chunks.append((s_min, s_max, size, net_sum, fix_sum, harm_sum))

    # Merge chunks sharing a tied boundary score for strict tie invariance.
    merged: List[List[float]] = []  # [s_min, s_max, count, net_sum, fix_sum, harm_sum]
    for s_min, s_max, size, net_sum, fix_sum, harm_sum in raw_chunks:
        if merged and s_min <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], s_max)
            merged[-1][2] += size
            merged[-1][3] += net_sum
            merged[-1][4] += fix_sum
            merged[-1][5] += harm_sum
        else:
            merged.append([s_min, s_max, float(size), net_sum, fix_sum, harm_sum])

    raw_bin_net = [b[3] / b[2] for b in merged]
    raw_bin_p_fix = [b[4] / b[2] for b in merged]

    # Antitonic PAV guarantees non-increasing net_gain (bin_gains) as score increases;
    # bin_p_fix and bin_p_harm are pooled across those same blocks (not separately constrained).
    blocks: List[List[float]] = []  # [s_min, s_max, count, net_sum, fix_sum, harm_sum]
    for blk in merged:
        blocks.append(list(blk))
        while len(blocks) >= 2:
            prev_gain = blocks[-2][3] / blocks[-2][2]
            cur_gain = blocks[-1][3] / blocks[-1][2]
            if prev_gain < cur_gain:
                tail = blocks.pop()
                blocks[-1][1] = tail[1]
                blocks[-1][2] += tail[2]
                blocks[-1][3] += tail[3]
                blocks[-1][4] += tail[4]
                blocks[-1][5] += tail[5]
            else:
                break

    bin_edges = [0.5 * (blocks[i][1] + blocks[i + 1][0]) for i in range(len(blocks) - 1)]
    bin_gains = [b[3] / b[2] for b in blocks]
    bin_p_fix = [b[4] / b[2] for b in blocks]
    bin_p_harm = [b[5] / b[2] for b in blocks]
    bin_counts = [int(b[2]) for b in blocks]

    return {
        "method": "cascade_router_gain_pav",
        "n_bins_requested": m,
        "n_bins_effective": len(blocks),
        "bin_edges": bin_edges,
        "bin_gains": bin_gains,
        "bin_p_fix": bin_p_fix,
        "bin_p_harm": bin_p_harm,
        "bin_counts": bin_counts,
        "raw_bin_edges": [0.5 * (merged[i][1] + merged[i + 1][0]) for i in range(len(merged) - 1)],
        "raw_bin_net_gain": raw_bin_net,
        "raw_bin_p_fix": raw_bin_p_fix,
        "n_cal": n,
    }


def predict_cascade_gain(
    router_model: Mapping[str, Any],
    score: float,
    *,
    metric: str = "net_gain",
) -> float:
    """Predict calibrated cascade deferral gain for a single Tier-1 certainty score."""
    if not isinstance(router_model, Mapping) or "bin_edges" not in router_model:
        raise ValueError("router_model must be a dict returned by fit_cascade_router_gain")
    if metric not in ("net_gain", "p_fix"):
        raise ValueError("metric must be 'net_gain' or 'p_fix'")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValueError("score must be a finite real number (not bool)")
    s_val = float(score)
    if not math.isfinite(s_val):
        raise ValueError(f"score must be finite, got {score!r}")
    edges = router_model["bin_edges"]
    values = router_model["bin_gains"] if metric == "net_gain" else router_model["bin_p_fix"]
    idx = bisect_right(edges, s_val)
    if idx >= len(values):
        idx = len(values) - 1
    return float(values[idx])


def should_defer_cascade(
    router_model: Mapping[str, Any],
    score: float,
    gamma: float,
    c2: float,
    *,
    metric: str = "net_gain",
) -> bool:
    """Return ``True`` when predicted cascade gain exceeds ``gamma * c2``."""
    gamma_f = _require_nonneg_float(gamma, "gamma")
    c2_f = _require_nonneg_float(c2, "c2")
    gain = predict_cascade_gain(router_model, score, metric=metric)
    return gain > (gamma_f * c2_f)


def sweep_routing_budgets(
    labels: Any,
    t1_logits: Any,
    t2_preds: Any,
    *,
    tier0_signals: Optional[Sequence[Optional[Mapping[str, Any]]]] = None,
    config: Optional[RoutingCalibrationConfig] = None,
    budgets: Sequence[float] = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0),
    t0_latency_ms: float | Sequence[float] = 0.05,
    t1_latency_ms: float | Sequence[float] = 5.0,
    t2_latency_ms: float | Sequence[float] = 100.0,
    uncertainty_methods: Sequence[str] = VALID_UNCERTAINTY_METHODS,
    random_seeds: int = 200,
    base_seed: int = 42,
    ref_point: Optional[Tuple[float, float]] = None,
    quality_key: str = "macro_f1",
) -> Dict[str, Any]:
    """Sweep routing policies across T2 budgets and compute Pareto frontiers + hypervolume."""
    if not _is_seq(budgets) or len(budgets) == 0:
        raise ValueError("budgets must be a non-empty sequence")
    budget_list = [float(b) for b in budgets]
    for i, b in enumerate(budget_list):
        raw = budgets[i]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(b) or b < 0.0 or b > 1.0:
            raise ValueError(f"budgets[{i}] must be a finite float in [0.0, 1.0], got {raw!r}")

    by_budget: Dict[float, Dict[str, Dict[str, Any]]] = {}
    curves_by_policy: Dict[str, List[Dict[str, Any]]] = {}
    excluded_non_deployable = frozenset({"oracle", "calibrated_confidence"})
    deployable_points: List[Dict[str, Any]] = []
    max_lat = 0.0

    for b in budget_list:
        res = evaluate_routing_policies(
            labels,
            t1_logits,
            t2_preds,
            tier0_signals=tier0_signals,
            config=config,
            t2_budget_frac=b,
            t0_latency_ms=t0_latency_ms,
            t1_latency_ms=t1_latency_ms,
            t2_latency_ms=t2_latency_ms,
            uncertainty_methods=uncertainty_methods,
            random_seeds=random_seeds,
            base_seed=base_seed,
        )
        by_budget[b] = res
        for pol, summary in res.items():
            pt = dict(summary)
            pt["target_budget"] = b
            curves_by_policy.setdefault(pol, []).append(pt)
            if pol not in excluded_non_deployable:
                deployable_points.append(pt)
            if pt["mean_latency_ms"] > max_lat:
                max_lat = pt["mean_latency_ms"]

    effective_ref = ref_point if ref_point is not None else (max_lat * 1.05 if max_lat > 0.0 else 1.0, 0.0)
    frontiers_by_policy: Dict[str, List[Dict[str, Any]]] = {}
    hypervolume_by_policy: Dict[str, float] = {}
    for pol, pts in curves_by_policy.items():
        frontiers_by_policy[pol] = extract_pareto_frontier(
            pts, latency_key="mean_latency_ms", quality_key=quality_key
        )
        hypervolume_by_policy[pol] = pareto_hypervolume_2d(
            pts, effective_ref, latency_key="mean_latency_ms", quality_key=quality_key
        )

    global_frontier = extract_pareto_frontier(
        deployable_points, latency_key="mean_latency_ms", quality_key=quality_key
    )
    global_hv = pareto_hypervolume_2d(
        deployable_points, effective_ref, latency_key="mean_latency_ms", quality_key=quality_key
    )

    return {
        "budgets": budget_list,
        "quality_key": quality_key,
        "ref_point": effective_ref,
        "by_budget": by_budget,
        "curves_by_policy": curves_by_policy,
        "pareto_frontiers_by_policy": frontiers_by_policy,
        "hypervolume_by_policy": hypervolume_by_policy,
        "excluded_from_global_frontier": sorted(excluded_non_deployable),
        "global_pareto_frontier": global_frontier,
        "global_hypervolume": global_hv,
        "global_deployable_frontier": global_frontier,
        "global_deployable_hypervolume": global_hv,
    }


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


def _optional_finite_float(value: Any, name: str) -> Optional[float]:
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


def performance_gap_recovered(
    router_perf: Optional[float],
    weak_perf: Optional[float],
    strong_perf: Optional[float],
) -> Optional[float]:
    """Compute RouteLLM Performance Gap Recovered (PGR; Ong et al., ICLR 2025).

    ``PGR = (r_router - r_weak) / (r_strong - r_weak)``.

    Returns ``None`` if any input is ``None``/non-finite or if ``strong_perf <= weak_perf``
    (zero or inverted baseline gap, avoiding division by zero and sign inversion).
    Unclamped: routers worse than weak yield ``< 0``; better than strong yield ``> 1``.
    """
    r_val = _optional_finite_float(router_perf, "router_perf")
    w_val = _optional_finite_float(weak_perf, "weak_perf")
    s_val = _optional_finite_float(strong_perf, "strong_perf")
    if r_val is None or w_val is None or s_val is None:
        return None
    gap = s_val - w_val
    if gap <= 0.0:
        return None
    return (r_val - w_val) / gap


def _collect_valid_pgr_points(
    cost_fracs: Sequence[Optional[float]],
    router_perfs: Sequence[Optional[float]],
    weak_perf: Optional[float],
    strong_perf: Optional[float],
) -> List[Tuple[float, float]]:
    if not _is_seq(cost_fracs) or not _is_seq(router_perfs):
        raise ValueError("cost_fracs and router_perfs must be sequences")
    if len(cost_fracs) != len(router_perfs):
        raise ValueError(
            f"cost_fracs length ({len(cost_fracs)}) != router_perfs length ({len(router_perfs)})"
        )
    w_val = _optional_finite_float(weak_perf, "weak_perf")
    s_val = _optional_finite_float(strong_perf, "strong_perf")
    if w_val is None or s_val is None or s_val <= w_val:
        return []
    gap = s_val - w_val

    points: List[Tuple[float, float]] = []
    for i in range(len(cost_fracs)):
        c_val = _optional_finite_float(cost_fracs[i], f"cost_fracs[{i}]")
        r_val = _optional_finite_float(router_perfs[i], f"router_perfs[{i}]")
        if c_val is not None and (c_val < 0.0 or c_val > 1.0):
            raise ValueError(f"cost_fracs[{i}] must be in [0.0, 1.0], got {c_val}")
        if c_val is None or r_val is None:
            continue
        points.append((c_val, (r_val - w_val) / gap))
    return points


def apgr(
    cost_fracs: Sequence[Optional[float]],
    router_perfs: Sequence[Optional[float]],
    weak_perf: Optional[float],
    strong_perf: Optional[float],
    *,
    c_min: Optional[float] = None,
    c_max: Optional[float] = None,
) -> Optional[float]:
    """Compute RouteLLM Average Performance Gap Recovered (APGR; Ong et al., ICLR 2025).

    Integrates PGR over strong-model call fraction via the trapezoidal rule, normalized
    by the observed cost-fraction span ``x_max - x_min`` (no extrapolation beyond observed
    points). Duplicate ``cost_frac`` values are averaged before integration so the result
    is strictly invariant to input order.

    Drops entries with ``None`` or non-finite values; returns ``None`` when
    ``strong_perf <= weak_perf``, fewer than two distinct valid ``cost_frac`` points
    remain (or fall inside ``[c_min, c_max]``), or the cost span is zero.
    """
    lo: Optional[float] = None
    hi: Optional[float] = None
    if c_min is not None:
        lo = _require_nonneg_float(c_min, "c_min")
        if lo > 1.0:
            raise ValueError(f"c_min must be in [0.0, 1.0], got {lo}")
    if c_max is not None:
        hi = _require_nonneg_float(c_max, "c_max")
        if hi > 1.0:
            raise ValueError(f"c_max must be in [0.0, 1.0], got {hi}")
    if lo is not None and hi is not None and hi <= lo:
        raise ValueError(f"c_max ({hi}) must be > c_min ({lo})")

    raw_pts = _collect_valid_pgr_points(cost_fracs, router_perfs, weak_perf, strong_perf)
    if not raw_pts:
        return None

    grouped: Dict[float, List[float]] = {}
    for c_val, pgr_val in raw_pts:
        if lo is not None and c_val < lo:
            continue
        if hi is not None and c_val > hi:
            continue
        grouped.setdefault(c_val, []).append(pgr_val)

    if len(grouped) < 2:
        return None

    xs = sorted(grouped.keys())
    span = xs[-1] - xs[0]
    if span <= 0.0:
        return None
    ys = [math.fsum(grouped[x]) / len(grouped[x]) for x in xs]
    area = math.fsum(
        0.5 * (ys[i] + ys[i + 1]) * (xs[i + 1] - xs[i])
        for i in range(len(xs) - 1)
    )
    return area / span


def cpt(
    cost_fracs: Sequence[Optional[float]],
    router_perfs: Sequence[Optional[float]],
    weak_perf: Optional[float],
    strong_perf: Optional[float],
    target_pgr: float = 0.5,
) -> Optional[float]:
    """Compute RouteLLM Call-Performance Threshold CPT(x) (Ong et al., ICLR 2025).

    Returns the minimum observed strong-model call fraction ``c`` such that
    ``PGR(c) >= target_pgr`` (no interpolation/extrapolation).

    Validates ``target_pgr`` in ``[0.0, 1.0]`` (e.g. ``0.5`` for CPT(50%), ``0.8``
    for CPT(80%)). Drops ``None``/non-finite entries and returns ``None`` if
    ``strong_perf <= weak_perf`` or no observed point meets ``target_pgr``.
    """
    if hasattr(target_pgr, "item") and not isinstance(target_pgr, bool):
        target_pgr = target_pgr.item()
    if isinstance(target_pgr, bool) or not isinstance(target_pgr, (int, float)):
        raise ValueError("target_pgr must be a finite real in [0.0, 1.0]")
    target_f = float(target_pgr)
    if not math.isfinite(target_f) or target_f < 0.0 or target_f > 1.0:
        raise ValueError(f"target_pgr must be in [0.0, 1.0], got {target_pgr!r}")

    pts = _collect_valid_pgr_points(cost_fracs, router_perfs, weak_perf, strong_perf)
    qualifying = [
        c_val
        for c_val, pgr_val in pts
        if pgr_val >= target_f or math.isclose(pgr_val, target_f, rel_tol=1e-12, abs_tol=1e-15)
    ]
    if not qualifying:
        return None
    return min(qualifying)


def delta_ibc(
    method_perf: Optional[float],
    method_cost: Optional[float],
    weak_perf: Optional[float],
    weak_cost: Optional[float],
    strong_perf: Optional[float],
    strong_cost: Optional[float],
) -> Optional[float]:
    """Compute AutoMix Incremental Benefit per Cost lift ``Delta_IBC`` (Aggarwal et al., NeurIPS 2024).

    Computes ``IBC(M) = (P_M - P_weak) / (C_M - C_weak)``,
    ``IBC_base = (P_strong - P_weak) / (C_strong - C_weak)``, and
    ``Delta_IBC = ((IBC(M) - IBC_base) / IBC_base) * 100.0``.

    Returns ``None`` when any input is ``None``/non-finite, when ``method_cost <= weak_cost``
    or ``strong_cost <= weak_cost`` (zero/negative incremental cost), or when
    ``strong_perf <= weak_perf`` (``IBC_base <= 0``, avoiding division by zero and
    sign inversion).
    """
    pm = _optional_finite_float(method_perf, "method_perf")
    cm = _optional_finite_float(method_cost, "method_cost")
    pw = _optional_finite_float(weak_perf, "weak_perf")
    cw = _optional_finite_float(weak_cost, "weak_cost")
    ps = _optional_finite_float(strong_perf, "strong_perf")
    cs = _optional_finite_float(strong_cost, "strong_cost")
    if None in (pm, cm, pw, cw, ps, cs):
        return None
    assert pm is not None and cm is not None and pw is not None
    assert cw is not None and ps is not None and cs is not None
    dc_m = cm - cw
    dc_base = cs - cw
    dp_base = ps - pw
    if dc_m <= 0.0 or dc_base <= 0.0 or dp_base <= 0.0:
        return None
    ibc_m = (pm - pw) / dc_m
    ibc_base = dp_base / dc_base
    if ibc_base <= 0.0:
        return None
    return ((ibc_m - ibc_base) / ibc_base) * 100.0


__all__ = [
    "TemperatureScalingResult",
    "adaptive_ece",
    "accuracy",
    "apgr",
    "apply_calibrator",
    "apply_extraction_conditioned_temperature_scaling",
    "brier_score",
    "classwise_ece",
    "cpt",
    "debiased_ece_l2",
    "delta_ibc",
    "ece",
    "evaluate_routing_policies",
    "extract_pareto_frontier",
    "fit_cascade_router_gain",
    "fit_crc_threshold",
    "fit_dirichlet_calibration",
    "fit_extraction_conditioned_temperature_scaling",
    "fit_isotonic_ovr",
    "fit_ltt_conditional_risk_threshold",
    "fit_matrix_scaling",
    "fit_platt_ovr",
    "fit_scaling_binning",
    "fit_temperature_scaling",
    "fit_tier0_rule_priors",
    "fit_vector_scaling",
    "interpolate_at_budget",
    "macro_f1",
    "mce",
    "nll",
    "pareto_hypervolume_2d",
    "per_class_metrics",
    "performance_gap_recovered",
    "predict_cascade_gain",
    "reliability_diagram_bins",
    "risk_coverage_curve",
    "should_defer_cascade",
    "stratified_calibration_report",
    "sweep_routing_budgets",
]
