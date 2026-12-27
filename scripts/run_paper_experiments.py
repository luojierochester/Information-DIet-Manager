"""Reproducible Paper Experiment Runner & LaTeX Booktabs Table Generator.

Imports all calibration, selective routing, retrieval, and statistical-testing math
directly from Dept 1 modules (``src.hyh.adaptive_routing``, ``scripts.paper_calibration``,
``scripts.paper_stats``, ``scripts.paper_retrieval_eval``) — zero duplicated math.

Modes:
  1. Real evaluation: ``--gold <gold.jsonl> --splits <splits.json> [--predictions-dir <dir>] [--tier1-file <file>] [--tier2-file <file>] [--qrels <qrels.json>] --out-dir <dir>``
  2. End-to-end synthetic smoke test: ``--smoke-synthetic --out-dir <dir>``
     Strictly stamps ``SYNTHETIC_SMOKE_ONLY`` into EVERY emitted JSON, CSV, TeX, and SVG artifact.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import sqlite3
import subprocess
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import paper_calibration as pc  # noqa: E402
from scripts import paper_figures as pf  # noqa: E402
from scripts import paper_retrieval_eval as pre  # noqa: E402
from scripts import paper_stats as ps  # noqa: E402
from src.hyh.adaptive_routing import (  # noqa: E402
    CANONICAL_ID2LABEL,
    CANONICAL_LABEL2ID,
    CANONICAL_LABELS,
    RoutingCalibrationConfig,
    VALID_UNCERTAINTY_METHODS,
    energy_score,
    softmax_temperature,
    uncertainty_score,
)

SMOKE_STAMP = "SYNTHETIC_SMOKE_ONLY"
FROZEN_STAMP = "FROZEN_EVAL"
DEFAULT_RISK_ALPHAS: Tuple[float, ...] = (0.05, 0.10, 0.15, 0.20)
DEFAULT_LTT_DELTA = 0.05
DEFAULT_SWEEP_BUDGETS: Tuple[float, ...] = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0)
DEFAULT_CPT_TARGETS: Tuple[float, ...] = (0.5, 0.8)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_environment() -> Dict[str, str]:
    env = os.environ.copy()
    for name in tuple(env):
        if (
            name == "GIT_CONFIG_COUNT"
            or name.startswith("GIT_CONFIG_KEY_")
            or name.startswith("GIT_CONFIG_VALUE_")
        ):
            env.pop(name, None)
    env.pop("GIT_CONFIG_PARAMETERS", None)
    return env


def _git_provenance() -> Dict[str, Any]:
    sha: Optional[str] = None
    dirty: Optional[bool] = None
    git_env = _git_environment()
    safe_dir = f"safe.directory={ROOT.as_posix()}"
    try:
        sha_res = subprocess.run(
            ["git", "-c", safe_dir, "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=git_env,
            timeout=5,
            check=False,
        )
        if sha_res.returncode == 0 and sha_res.stdout.strip():
            sha = sha_res.stdout.strip()
        st_res = subprocess.run(
            ["git", "-c", safe_dir, "-C", str(ROOT), "status", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=git_env,
            timeout=5,
            check=False,
        )
        if st_res.returncode == 0:
            dirty = bool(st_res.stdout.strip())
    except Exception:
        pass
    return {"git_sha": sha, "git_dirty": dirty}


def _numpy_version() -> Optional[str]:
    try:
        import numpy as np  # type: ignore

        return str(getattr(np, "__version__", "unknown"))
    except ImportError:
        return None


_LATEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")
_CSV_FORMULA_PREFIX_RE = re.compile(r"^[\s\ufeff]*[=+\-@\t\r\n]")


def _latex_escape(text: Any) -> str:
    return _LATEX_ESCAPE_RE.sub(lambda m: _LATEX_ESCAPE_MAP[m.group(0)], str(text))


def _csv_safe(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, str) and _CSV_FORMULA_PREFIX_RE.match(val):
        return "'" + val
    return val


def _sig_marker(p_adj: Optional[float]) -> str:
    if p_adj is None or not math.isfinite(p_adj):
        return ""
    if p_adj < 0.001:
        return "***"
    if p_adj < 0.01:
        return "**"
    if p_adj < 0.05:
        return "*"
    return ""


def _fmt_float(val: Optional[float], digits: int = 4) -> str:
    if val is None or not math.isfinite(val):
        return "--"
    return f"{val:.{digits}f}"


def _fmt_round(val: Optional[float], digits: int = 4) -> Optional[float]:
    if val is None or not math.isfinite(val):
        return None
    return round(float(val), digits)


def _finite_or_none(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    out = float(val)
    return out if math.isfinite(out) else None


def _fmt_ci(val: Optional[float], lo: Optional[float], hi: Optional[float], digits: int = 4) -> str:
    if val is None or not math.isfinite(val):
        return "--"
    if lo is None or hi is None or not (math.isfinite(lo) and math.isfinite(hi)):
        return f"{val:.{digits}f}"
    return f"{val:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def _fmt_bool(val: Optional[bool]) -> str:
    if val is None:
        return "--"
    return "Yes" if val else "No"


def _sanitize_mcnemar(mc: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(mc)
    orr = out.get("odds_ratio")
    if isinstance(orr, float) and not math.isfinite(orr):
        out["odds_ratio"] = None
        out["odds_ratio_display"] = "inf" if orr > 0 else "-inf"
    return out


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Dict[str, Any]], data_regime: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    full_cols = ["data_regime", *columns]
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(f"# data_regime: {data_regime}\n")
        writer = csv.DictWriter(fh, fieldnames=full_cols, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            out_row = {"data_regime": data_regime}
            for col in columns:
                out_row[col] = _csv_safe(row.get(col))
            writer.writerow(out_row)


def _write_booktabs_tex(
    path: Path,
    *,
    caption: str,
    label: str,
    col_spec: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    data_regime: str,
    note: str = "",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp_prefix = f"\\textbf{{{_latex_escape(SMOKE_STAMP)}}} --- " if data_regime == SMOKE_STAMP else ""
    safe_label = re.sub(r"[^A-Za-z0-9:._-]", "", str(label))
    lines = [
        f"% data_regime: {data_regime}",
        "% Auto-generated by scripts/run_paper_experiments.py (booktabs format)",
        r"\begin{table}[t]",
        r"\centering",
        r"\small",
        f"\\caption{{{stamp_prefix}{_latex_escape(caption)}}}",
        f"\\label{{{safe_label}}}",
        f"\\begin{{tabular}}{{{col_spec}}}",
        r"\toprule",
        " & ".join(_latex_escape(h) for h in headers) + r" \\",
        r"\midrule",
    ]
    for row in rows:
        lines.append(" & ".join(row) + r" \\")
    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
        ]
    )
    if note or data_regime == SMOKE_STAMP:
        full_note = note
        if data_regime == SMOKE_STAMP:
            smoke_note = "SYNTHETIC_SMOKE_ONLY: pipeline verification only; NOT empirical paper results."
            full_note = f"{smoke_note} {full_note}".strip()
        lines.append(
            r"\par\smallskip\footnotesize\textit{Note:} " + _latex_escape(full_note)
        )
    lines.append(r"\end{table}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as fh:
        for line_no, line in enumerate(fh, start=1):
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            items.append(obj)
    return items


def _label_to_id(label: Any) -> int:
    if isinstance(label, int) and not isinstance(label, bool):
        if label not in CANONICAL_ID2LABEL:
            raise ValueError(f"Unknown label id: {label}")
        return label
    text = str(label).strip()
    for canon, idx in CANONICAL_LABEL2ID.items():
        if canon.lower() == text.lower():
            return idx
    raise ValueError(f"Unknown canonical label: {label!r}; expected one of {CANONICAL_LABELS}")


def _select_baseline(names: Sequence[str], explicit: str, preferred_tokens: Sequence[str], kind: str) -> str:
    if not names:
        raise ValueError(f"No {kind} entries available to select baseline")
    req = (explicit or "").strip()
    if req:
        if req not in names:
            raise ValueError(f"Requested baseline {kind} {req!r} not found in {list(names)}")
        return req
    ordered = sorted(names)
    for token in preferred_tokens:
        tok = token.lower()
        for name in ordered:
            if name.lower() == tok:
                return name
        for name in ordered:
            if tok in name.lower():
                return name
    return names[0]


def _select_primary_tier1_model(
    model_names: Sequence[str],
    details_map: Dict[str, Any],
    *,
    preferred_model: Optional[str] = None,
) -> Optional[str]:
    if preferred_model and preferred_model in details_map and details_map[preferred_model].get("temperature_t") is not None:
        return preferred_model
    ordered = sorted(model_names)
    for exact in ("tier1", "01_tier1"):
        if exact in details_map and details_map[exact].get("temperature_t") is not None:
            return exact
    for name in ordered:
        if "tier1" in name.lower() and details_map.get(name, {}).get("temperature_t") is not None:
            return name
    for name in ordered:
        if details_map.get(name, {}).get("temperature_t") is not None:
            return name
    return None


def _compute_prob_metrics(
    probs: List[List[float]],
    labels: List[int],
    n_bins: int = 15,
) -> Dict[str, float]:
    pred_ids = [max(range(len(p)), key=lambda c: (p[c], -c)) for p in probs]
    correct_bools = [bool(yt == yp) for yt, yp in zip(labels, pred_ids)]
    confs = [max(p) for p in probs]
    rc = pc.risk_coverage_curve(confs, correct_bools)
    return {
        "nll": pc.nll(probs, labels, from_logits=False),
        "brier": pc.brier_score(probs, labels),
        "ece": pc.ece(probs, labels, n_bins=n_bins),
        "ace_top1": pc.adaptive_ece(probs, labels, n_bins=n_bins),
        "classwise_ece_sce": pc.classwise_ece(probs, labels, n_bins=n_bins, adaptive=False),
        "debiased_ece_l2": pc.debiased_ece_l2(probs, labels, n_bins=n_bins),
        "mce": pc.mce(probs, labels, n_bins=n_bins),
        "aurc": float(rc["aurc"]),
        "excess_aurc": float(rc["excess_aurc"]),
    }


def _evaluate_classification(
    *,
    gold_by_uid: Dict[str, Dict[str, Any]],
    cal_uids: Sequence[str],
    test_uids: Sequence[str],
    model_preds: Dict[str, Dict[str, Dict[str, Any]]],
    baseline_model: str,
    seed: int,
    n_resamples: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[Dict[str, Any]], str]:
    y_test = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]
    y_cal = [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids]
    all_label_ids = list(range(len(CANONICAL_LABELS)))

    summary_rows: List[Dict[str, Any]] = []
    raw_details: Dict[str, Any] = {}
    correct_vectors: Dict[str, List[bool]] = {}
    model_names = sorted(model_preds.keys())

    chosen_baseline = _select_baseline(
        model_names,
        baseline_model,
        ("rule_baseline", "00_rule", "rule_only", "tier0", "rule", "baseline"),
        "model",
    )

    for m_name in model_names:
        preds_map = model_preds[m_name]
        missing_test = [u for u in test_uids if u not in preds_map]
        if missing_test:
            raise ValueError(f"Model {m_name!r} missing {len(missing_test)} test predictions (e.g. {missing_test[0]})")

        has_logits = all(preds_map[u].get("logits") is not None for u in test_uids) and (
            len(cal_uids) > 0 and all(u in preds_map and preds_map[u].get("logits") is not None for u in cal_uids)
        )
        has_probs = all(preds_map[u].get("probs") is not None for u in test_uids)

        temp_val: Optional[float] = None
        calibrator_type: Optional[str] = None
        val_nll_before: Optional[float] = None
        val_nll_after: Optional[float] = None
        ts_converged: Optional[bool] = None
        test_probs: Optional[List[List[float]]] = None
        pred_ids: List[int] = []

        if has_logits:
            cal_logits = [[float(x) for x in preds_map[u]["logits"]] for u in cal_uids]
            test_logits = [[float(x) for x in preds_map[u]["logits"]] for u in test_uids]
            ts_res = pc.fit_temperature_scaling(cal_logits, y_cal)
            temp_val = float(ts_res.temperature)
            calibrator_type = "temperature_scaling"
            val_nll_before = float(ts_res.val_nll_before)
            val_nll_after = float(ts_res.val_nll_after)
            ts_converged = bool(ts_res.converged)
            test_probs = [list(softmax_temperature(lg, temperature=temp_val)) for lg in test_logits]
            pred_ids = [max(range(len(p)), key=lambda i: (p[i], -i)) for p in test_probs]
        elif has_probs:
            test_probs = [[float(x) for x in preds_map[u]["probs"]] for u in test_uids]
            pred_ids = [max(range(len(p)), key=lambda i: (p[i], -i)) for p in test_probs]
        else:
            pred_ids = [
                _label_to_id(preds_map[u].get("pred") if preds_map[u].get("pred") is not None else preds_map[u].get("label"))
                for u in test_uids
            ]

        acc = pc.accuracy(y_test, pred_ids)
        mf1 = pc.macro_f1(y_test, pred_ids, labels=all_label_ids)

        pairs = list(zip(y_test, pred_ids))
        lang_strata = [str(gold_by_uid[u].get("lang") or "") for u in test_uids]
        if all(lang_strata) and len(set(lang_strata)) >= 2:
            f1_ci = ps.stratified_bootstrap_ci(
                lambda sample: pc.macro_f1([a for a, _ in sample], [b for _, b in sample], labels=all_label_ids),
                pairs,
                lang_strata,
                n_resamples=n_resamples,
                seed=seed,
            )
            acc_ci = ps.stratified_bootstrap_ci(
                lambda sample: pc.accuracy([a for a, _ in sample], [b for _, b in sample]),
                pairs,
                lang_strata,
                n_resamples=n_resamples,
                seed=seed + 1,
            )
        else:
            f1_ci = ps.paired_bootstrap_ci(
                lambda sample: pc.macro_f1([a for a, _ in sample], [b for _, b in sample], labels=all_label_ids),
                pairs,
                n_resamples=n_resamples,
                seed=seed,
            )
            acc_ci = ps.paired_bootstrap_ci(
                lambda sample: pc.accuracy([a for a, _ in sample], [b for _, b in sample]),
                pairs,
                n_resamples=n_resamples,
                seed=seed + 1,
            )

        ece_val: Optional[float] = None
        aece_val: Optional[float] = None
        mce_val: Optional[float] = None
        brier_val: Optional[float] = None
        nll_val: Optional[float] = None
        aurc_val: Optional[float] = None
        excess_aurc_val: Optional[float] = None
        correct_bools = [bool(yt == yp) for yt, yp in zip(y_test, pred_ids)]
        correct_vectors[m_name] = correct_bools

        if test_probs is not None:
            pm = _compute_prob_metrics(test_probs, y_test, n_bins=15)
            nll_val = pm["nll"]
            brier_val = pm["brier"]
            ece_val = pm["ece"]
            aece_val = pm["ace_top1"]
            mce_val = pm["mce"]
            aurc_val = pm["aurc"]
            excess_aurc_val = pm["excess_aurc"]

        row = {
            "model": m_name,
            "n_test": len(test_uids),
            "accuracy": round(acc, 4),
            "accuracy_ci_low": round(float(acc_ci["ci_low"]), 4),
            "accuracy_ci_high": round(float(acc_ci["ci_high"]), 4),
            "macro_f1": round(mf1, 4),
            "macro_f1_ci_low": round(float(f1_ci["ci_low"]), 4),
            "macro_f1_ci_high": round(float(f1_ci["ci_high"]), 4),
            "temperature_t": _fmt_round(temp_val, 4),
            "nll": _fmt_round(nll_val, 4),
            "brier": _fmt_round(brier_val, 4),
            "ece": _fmt_round(ece_val, 4),
            "adaptive_ece": _fmt_round(aece_val, 4),
            "mce": _fmt_round(mce_val, 4),
            "aurc": _fmt_round(aurc_val, 4),
            "excess_aurc": _fmt_round(excess_aurc_val, 4),
            "mcnemar_vs_baseline": None,
            "p_raw": None,
            "p_holm": None,
            "q_bh": None,
            "sig": "",
        }
        summary_rows.append(row)
        raw_details[m_name] = {
            "temperature_t": temp_val,
            "calibrator_type": calibrator_type,
            "val_nll_before": val_nll_before,
            "val_nll_after": val_nll_after,
            "converged": ts_converged,
            "per_class": pc.per_class_metrics(y_test, pred_ids, labels=all_label_ids),
            "f1_bootstrap": f1_ci,
            "accuracy_bootstrap": acc_ci,
        }

    # Pairwise McNemar significance vs chosen baseline with Holm-Bonferroni & BH corrections.
    if len(model_names) >= 2:
        p_raw_list: List[float] = []
        compared_indices: List[int] = []
        for idx, row in enumerate(summary_rows):
            m_name = row["model"]
            if m_name == chosen_baseline:
                continue
            mc = _sanitize_mcnemar(ps.mcnemar_test(correct_vectors[m_name], correct_vectors[chosen_baseline]))
            p_val = float(mc["p_value_exact"])
            row["mcnemar_vs_baseline"] = f"vs {chosen_baseline}"
            row["p_raw"] = round(p_val, 6)
            p_raw_list.append(p_val)
            compared_indices.append(idx)
            raw_details[m_name]["mcnemar_vs_baseline"] = mc
        p_adj_list = ps.holm_bonferroni(p_raw_list)
        q_bh_list = ps.benjamini_hochberg(p_raw_list)
        for idx, p_adj, q_bh in zip(compared_indices, p_adj_list, q_bh_list):
            summary_rows[idx]["p_holm"] = round(float(p_adj), 6)
            summary_rows[idx]["q_bh"] = round(float(q_bh), 6)
            summary_rows[idx]["sig"] = _sig_marker(float(p_adj))

    # Extraction-status slices (`ok` vs degraded) when gold records carry extraction_status.
    slice_rows: List[Dict[str, Any]] = []
    if any(gold_by_uid[u].get("extraction_status") for u in test_uids):
        slices = {
            "ok": [i for i, u in enumerate(test_uids) if str(gold_by_uid[u].get("extraction_status") or "").lower() == "ok"],
            "degraded": [
                i
                for i, u in enumerate(test_uids)
                if str(gold_by_uid[u].get("extraction_status") or "").lower()
                in ("boilerplate", "js_shell", "paywall", "truncated")
            ],
        }
        for s_name, idxs in slices.items():
            if not idxs:
                continue
            ys = [y_test[i] for i in idxs]
            for m_name in model_names:
                preds_map = model_preds[m_name]
                p_sub: List[int] = []
                for i in idxs:
                    rec = preds_map[test_uids[i]]
                    if rec.get("logits") is not None:
                        lg = [float(x) for x in rec["logits"]]
                        p_sub.append(max(range(len(lg)), key=lambda j: (lg[j], -j)))
                    elif rec.get("probs") is not None:
                        pr = [float(x) for x in rec["probs"]]
                        p_sub.append(max(range(len(pr)), key=lambda j: (pr[j], -j)))
                    else:
                        raw_p = rec.get("pred")
                        p_sub.append(_label_to_id(rec.get("label") if raw_p is None else raw_p))
                slice_rows.append(
                    {
                        "slice": s_name,
                        "model": m_name,
                        "n_items": len(idxs),
                        "accuracy": round(pc.accuracy(ys, p_sub), 4),
                        "macro_f1": round(pc.macro_f1(ys, p_sub, labels=all_label_ids), 4),
                    }
                )

    return summary_rows, raw_details, slice_rows, chosen_baseline


def _evaluate_calibrators(
    *,
    gold_by_uid: Dict[str, Dict[str, Any]],
    cal_uids: Sequence[str],
    test_uids: Sequence[str],
    model_preds: Dict[str, Dict[str, Dict[str, Any]]],
    n_bins: int = 15,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Benchmark all 8 calibrators, stratified calibration, and reliability diagram bins."""
    y_test = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]
    y_cal = [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids]

    calibrator_order = (
        "uncalibrated",
        "temperature_scaling",
        "vector_scaling",
        "matrix_scaling",
        "dirichlet_calibration",
        "platt_ovr",
        "isotonic_ovr",
        "scaling_binning",
    )
    cal_rows: List[Dict[str, Any]] = []
    cal_details: Dict[str, Any] = {}
    cached_probs: Dict[str, Dict[str, Tuple[Optional[List[List[float]]], Optional[List[List[float]]]]]] = {}
    cached_temps: Dict[str, Optional[float]] = {}

    for m_name in sorted(model_preds.keys()):
        preds_map = model_preds[m_name]
        if any(u not in preds_map for u in test_uids):
            continue
        has_test_logits = all(preds_map[u].get("logits") is not None for u in test_uids)
        has_cal_logits = len(cal_uids) > 0 and all(u in preds_map and preds_map[u].get("logits") is not None for u in cal_uids)
        has_test_probs = all(preds_map[u].get("probs") is not None for u in test_uids)
        has_cal_probs = len(cal_uids) > 0 and all(u in preds_map and preds_map[u].get("probs") is not None for u in cal_uids)

        if not (has_test_logits or has_test_probs):
            continue

        cal_logits: Optional[List[List[float]]] = (
            [[float(x) for x in preds_map[u]["logits"]] for u in cal_uids] if has_cal_logits else None
        )
        test_logits: Optional[List[List[float]]] = (
            [[float(x) for x in preds_map[u]["logits"]] for u in test_uids] if has_test_logits else None
        )
        raw_cal_probs: Optional[List[List[float]]] = None
        if has_cal_logits and cal_logits is not None:
            raw_cal_probs = [list(softmax_temperature(lg, 1.0)) for lg in cal_logits]
        elif has_cal_probs:
            raw_cal_probs = [[float(x) for x in preds_map[u]["probs"]] for u in cal_uids]

        raw_test_probs: List[List[float]]
        if has_test_logits and test_logits is not None:
            raw_test_probs = [list(softmax_temperature(lg, 1.0)) for lg in test_logits]
        else:
            raw_test_probs = [[float(x) for x in preds_map[u]["probs"]] for u in test_uids]

        model_det: Dict[str, Any] = {}
        cached_probs[m_name] = {}
        cached_temps[m_name] = None

        for cname in calibrator_order:
            def _skipped(reason: str) -> Dict[str, Any]:
                return {
                    "model": m_name,
                    "calibrator": cname,
                    "status": "skipped",
                    "skip_reason": reason,
                    "n_cal": len(cal_uids),
                    "n_test": len(test_uids),
                    "nll": None,
                    "brier": None,
                    "ece": None,
                    "ace_top1": None,
                    "classwise_ece_sce": None,
                    "debiased_ece_l2": None,
                    "mce": None,
                    "aurc": None,
                    "excess_aurc": None,
                    "val_nll_before": None,
                    "val_nll_after": None,
                    "converged": None,
                    "iterations": None,
                }

            if cname == "uncalibrated":
                pm = _compute_prob_metrics(raw_test_probs, y_test, n_bins=n_bins)
                val_nll = pc.nll(raw_cal_probs, y_cal, from_logits=False) if raw_cal_probs is not None else None
                cal_rows.append(
                    {
                        "model": m_name,
                        "calibrator": cname,
                        "status": "ok",
                        "skip_reason": "",
                        "n_cal": len(cal_uids) if raw_cal_probs is not None else 0,
                        "n_test": len(test_uids),
                        **{k: _fmt_round(v, 4) for k, v in pm.items()},
                        "val_nll_before": _fmt_round(val_nll, 4),
                        "val_nll_after": _fmt_round(val_nll, 4),
                        "converged": None,
                        "iterations": None,
                    }
                )
                model_det[cname] = {"status": "ok", "val_nll_before": val_nll, "val_nll_after": val_nll}
                cached_probs[m_name][cname] = (raw_cal_probs, raw_test_probs)
                continue

            needs_logits = cname in ("temperature_scaling", "vector_scaling", "matrix_scaling", "platt_ovr", "scaling_binning")
            if needs_logits:
                if not (has_cal_logits and has_test_logits and cal_logits is not None and test_logits is not None):
                    reason = "requires logits; only probabilities available" if not has_test_logits else "missing calibration split logits"
                    cal_rows.append(_skipped(reason))
                    model_det[cname] = {"status": "skipped", "skip_reason": reason}
                    continue
                if cname == "temperature_scaling":
                    fitted: Any = pc.fit_temperature_scaling(cal_logits, y_cal)
                    val_nll_b = float(fitted.val_nll_before)
                    val_nll_a = float(fitted.val_nll_after)
                    conv: Optional[bool] = bool(fitted.converged)
                    iters: Optional[int] = int(fitted.iterations)
                    cached_temps[m_name] = float(fitted.temperature)
                    extra = {"temperature": float(fitted.temperature)}
                elif cname == "vector_scaling":
                    fitted = pc.fit_vector_scaling(cal_logits, y_cal, l2_reg=1e-2)
                    val_nll_b = float(fitted["val_nll_before"])
                    val_nll_a = float(fitted["val_nll_after"])
                    conv = bool(fitted["converged"])
                    iters = int(fitted["iterations"])
                    extra = {"scales": fitted["scales"], "biases": fitted["biases"]}
                elif cname == "matrix_scaling":
                    fitted = pc.fit_matrix_scaling(cal_logits, y_cal, l2_offdiag=1e-1, l2_bias=1e-2)
                    val_nll_b = float(fitted["val_nll_before"])
                    val_nll_a = float(fitted["val_nll_after"])
                    conv = bool(fitted["converged"])
                    iters = int(fitted["iterations"])
                    extra = {"l2_offdiag": fitted["l2_offdiag"], "l2_bias": fitted["l2_bias"]}
                elif cname == "platt_ovr":
                    fitted = pc.fit_platt_ovr(cal_logits, y_cal)
                    val_nll_b = float(fitted["val_nll_before"])
                    val_nll_a = float(fitted["val_nll_after"])
                    conv = bool(fitted["converged"])
                    iters = int(fitted["iterations"])
                    extra = {"n_zero_rows": int(fitted.get("n_zero_rows", 0))}
                else:
                    fitted = pc.fit_scaling_binning(cal_logits, y_cal, n_bins=n_bins)
                    val_nll_b = float(fitted["val_nll_before"])
                    val_nll_a = float(fitted["val_nll_after"])
                    conv = bool(fitted["converged"])
                    iters = int(fitted["iterations"])
                    extra = {
                        "temperature": float(fitted["temperature"]),
                        "n_bins_effective": int(fitted.get("n_bins_effective", n_bins)),
                    }
                cal_out = pc.apply_calibrator(fitted, cal_logits)
                test_out = pc.apply_calibrator(fitted, test_logits)
            else:
                if raw_cal_probs is None:
                    reason = "missing calibration split probabilities"
                    cal_rows.append(_skipped(reason))
                    model_det[cname] = {"status": "skipped", "skip_reason": reason}
                    continue
                if cname == "dirichlet_calibration":
                    fitted = pc.fit_dirichlet_calibration(raw_cal_probs, y_cal, l2_offdiag=1e-2, l2_bias=1e-2)
                    extra = {"l2_offdiag": fitted["l2_offdiag"], "l2_bias": fitted["l2_bias"]}
                else:
                    fitted = pc.fit_isotonic_ovr(raw_cal_probs, y_cal)
                    extra = {"input_kind": fitted.get("input_kind"), "n_zero_rows": int(fitted.get("n_zero_rows", 0))}
                val_nll_b = float(fitted["val_nll_before"])
                val_nll_a = float(fitted["val_nll_after"])
                conv = bool(fitted["converged"])
                iters = int(fitted["iterations"])
                cal_out = pc.apply_calibrator(fitted, raw_cal_probs)
                test_out = pc.apply_calibrator(fitted, raw_test_probs)

            pm = _compute_prob_metrics(test_out, y_test, n_bins=n_bins)
            cal_rows.append(
                {
                    "model": m_name,
                    "calibrator": cname,
                    "status": "ok",
                    "skip_reason": "",
                    "n_cal": len(cal_uids),
                    "n_test": len(test_uids),
                    **{k: _fmt_round(v, 4) for k, v in pm.items()},
                    "val_nll_before": _fmt_round(val_nll_b, 4),
                    "val_nll_after": _fmt_round(val_nll_a, 4),
                    "converged": conv,
                    "iterations": iters,
                }
            )
            model_det[cname] = {
                "status": "ok",
                "val_nll_before": val_nll_b,
                "val_nll_after": val_nll_a,
                "converged": conv,
                "iterations": iters,
                **extra,
            }
            cached_probs[m_name][cname] = (cal_out, test_out)

        cal_details[m_name] = model_det

    # Choose primary model for stratified calibration & reliability bins.
    primary_model: Optional[str] = None
    ordered_cached = sorted(cached_probs.keys())
    for cand in ("tier1", "01_tier1"):
        if cand in cached_probs and cached_temps.get(cand) is not None:
            primary_model = cand
            break
    if primary_model is None:
        for name in ordered_cached:
            if "tier1" in name.lower() and cached_temps.get(name) is not None:
                primary_model = name
                break
    if primary_model is None and ordered_cached:
        for name in ordered_cached:
            if cached_temps.get(name) is not None:
                primary_model = name
                break
    if primary_model is None and ordered_cached:
        primary_model = ordered_cached[0]

    strat_rows: List[Dict[str, Any]] = []
    reliability_payload: Optional[Dict[str, Any]] = None

    if primary_model is not None:
        p_raw_test = cached_probs[primary_model]["uncalibrated"][1]
        ts_pair = cached_probs[primary_model].get("temperature_scaling")
        p_cal_test = ts_pair[1] if ts_pair is not None else None
        assert p_raw_test is not None

        variants: List[Tuple[str, List[List[float]]]] = [("uncalibrated", p_raw_test)]
        if p_cal_test is not None:
            variants.append(("temperature_scaling", p_cal_test))

        for st_type in ("lang", "extraction_status"):
            idxs = [
                i
                for i, u in enumerate(test_uids)
                if gold_by_uid[u].get(st_type) is not None and str(gold_by_uid[u].get(st_type)).strip() != ""
            ]
            if not idxs:
                continue
            sub_y = [y_test[i] for i in idxs]
            sub_strata = [str(gold_by_uid[test_uids[i]][st_type]).strip() for i in idxs]
            for cal_lbl, probs_full in variants:
                sub_p = [probs_full[i] for i in idxs]
                rep = pc.stratified_calibration_report(sub_p, sub_y, sub_strata, n_bins=n_bins)
                for st_val, mdict in rep.items():
                    strat_rows.append(
                        {
                            "model": primary_model,
                            "calibrator": cal_lbl,
                            "stratum_type": st_type,
                            "stratum": str(st_val),
                            "n": int(mdict["n"]),
                            "nll": _fmt_round(mdict["nll"], 4),
                            "brier": _fmt_round(mdict["brier"], 4),
                            "ece": _fmt_round(mdict["ece"], 4),
                            "adaptive_ece": _fmt_round(mdict["adaptive_ece"], 4),
                            "classwise_ece": _fmt_round(mdict["classwise_ece"], 4),
                            "mce": _fmt_round(mdict["mce"], 4),
                            "aurc": _fmt_round(mdict["aurc"], 4),
                            "excess_aurc": _fmt_round(mdict["excess_aurc"], 4),
                        }
                    )

        overall_raw_bins = pc.reliability_diagram_bins(p_raw_test, y_test, n_bins=n_bins, adaptive=False)
        overall_cal_bins = (
            pc.reliability_diagram_bins(p_cal_test, y_test, n_bins=n_bins, adaptive=False)
            if p_cal_test is not None
            else None
        )
        by_lang: Dict[str, Dict[str, Any]] = {}
        langs_present = sorted(
            {
                str(gold_by_uid[u].get("lang")).strip()
                for u in test_uids
                if gold_by_uid[u].get("lang") is not None and str(gold_by_uid[u].get("lang")).strip() != ""
            }
        )
        for lg_code in langs_present:
            idxs = [i for i, u in enumerate(test_uids) if str(gold_by_uid[u].get("lang") or "").strip() == lg_code]
            if not idxs:
                continue
            ly = [y_test[i] for i in idxs]
            by_lang[lg_code] = {
                "n": len(idxs),
                "raw": pc.reliability_diagram_bins([p_raw_test[i] for i in idxs], ly, n_bins=n_bins, adaptive=False),
                "calibrated": (
                    pc.reliability_diagram_bins([p_cal_test[i] for i in idxs], ly, n_bins=n_bins, adaptive=False)
                    if p_cal_test is not None
                    else None
                ),
            }

        reliability_payload = {
            "model": primary_model,
            "temperature_t": cached_temps.get(primary_model),
            "n_bins": n_bins,
            "adaptive": False,
            "overall": {
                "raw": overall_raw_bins,
                "calibrated": overall_cal_bins,
            },
            "by_lang": by_lang,
        }

    return cal_rows, {"models": cal_details, "primary_model": primary_model}, strat_rows, reliability_payload


def _evaluate_risk_control(
    *,
    gold_by_uid: Dict[str, Dict[str, Any]],
    cal_uids: Sequence[str],
    test_uids: Sequence[str],
    model_preds: Dict[str, Dict[str, Dict[str, Any]]],
    primary_model: str,
    temperature_t: Optional[float],
    alphas: Sequence[float] = DEFAULT_RISK_ALPHAS,
    delta: float = DEFAULT_LTT_DELTA,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
    """Fit CRC (marginal) and LTT (conditional) thresholds strictly on cal; evaluate on test."""
    preds_map = model_preds[primary_model]
    y_cal = [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids]
    y_test = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]

    has_cal_logits = len(cal_uids) > 0 and all(u in preds_map and preds_map[u].get("logits") is not None for u in cal_uids)
    has_test_logits = all(preds_map[u].get("logits") is not None for u in test_uids)

    cal_logits: Optional[List[List[float]]] = None
    test_logits: Optional[List[List[float]]] = None
    if has_cal_logits and has_test_logits:
        cal_logits = [[float(x) for x in preds_map[u]["logits"]] for u in cal_uids]
        test_logits = [[float(x) for x in preds_map[u]["logits"]] for u in test_uids]
        t_use = float(temperature_t) if (temperature_t is not None and math.isfinite(temperature_t) and temperature_t > 0) else 1.0
        cal_probs = [list(softmax_temperature(lg, t_use)) for lg in cal_logits]
        test_probs = [list(softmax_temperature(lg, t_use)) for lg in test_logits]
        score_name = "calibrated_msp"
    else:
        cal_probs = [[float(x) for x in preds_map[u]["probs"]] for u in cal_uids]
        test_probs = [[float(x) for x in preds_map[u]["probs"]] for u in test_uids]
        t_use = None
        score_name = "raw_msp"

    cal_pred = [max(range(len(p)), key=lambda c: (p[c], -c)) for p in cal_probs]
    test_pred = [max(range(len(p)), key=lambda c: (p[c], -c)) for p in test_probs]
    cal_scores = [max(p) for p in cal_probs]
    test_scores = [max(p) for p in test_probs]
    cal_errors = [1 if p != y else 0 for p, y in zip(cal_pred, y_cal)]
    test_errors = [1 if p != y else 0 for p, y in zip(test_pred, y_test)]
    test_correct = [bool(p == y) for p, y in zip(test_pred, y_test)]

    n_test = len(test_uids)

    def _eval_test(tau: float) -> Tuple[int, float, float, Optional[float]]:
        if not math.isfinite(tau):
            return 0, 0.0, 0.0, None
        acc_idxs = [i for i in range(n_test) if test_scores[i] >= tau]
        n_acc = len(acc_idxs)
        err_sum = sum(test_errors[i] for i in acc_idxs)
        return (
            n_acc,
            n_acc / n_test,
            err_sum / n_test,
            (err_sum / n_acc) if n_acc > 0 else None,
        )

    rows: List[Dict[str, Any]] = []
    crc_details: List[Dict[str, Any]] = []
    ltt_details: List[Dict[str, Any]] = []
    crc_markers: List[Dict[str, Any]] = []
    ltt_markers: List[Dict[str, Any]] = []

    for alpha in alphas:
        crc = pc.fit_crc_threshold(cal_scores, cal_errors, float(alpha), loss_bound=1.0)
        tau_c = float(crc["threshold"])
        t_nacc, t_cov, t_marg, t_cond = _eval_test(tau_c)
        tau_c_json = round(tau_c, 6) if math.isfinite(tau_c) else None
        tau_c_disp = f"{tau_c:.4f}" if math.isfinite(tau_c) else "inf"
        crc_entry = {
            "model": primary_model,
            "score_name": score_name,
            "method": "crc_marginal_abstention",
            "target_alpha": round(float(alpha), 4),
            "delta": None,
            "feasible": bool(crc["feasible"]),
            "threshold": tau_c_json,
            "threshold_is_inf": not math.isfinite(tau_c),
            "threshold_display": tau_c_disp,
            "n_cal": int(crc["n_cal"]),
            "cal_n_accepted": int(crc["n_accepted"]),
            "cal_coverage": _fmt_round(crc["coverage"], 4),
            "cal_marginal_risk": _fmt_round(crc["empirical_marginal_risk"], 4),
            "cal_upper_bound": _fmt_round(crc["crc_upper_risk"], 4),
            "cal_conditional_risk": _fmt_round(crc["empirical_conditional_risk"], 4),
            "n_test": n_test,
            "test_n_accepted": t_nacc,
            "test_coverage": _fmt_round(t_cov, 4),
            "test_marginal_risk": _fmt_round(t_marg, 4),
            "test_conditional_risk": _fmt_round(t_cond, 4),
            "n_min": None,
            "n_tested": None,
        }
        rows.append(crc_entry)
        crc_details.append({**crc_entry, "note": crc.get("note", "")})
        if crc["feasible"] and t_nacc > 0 and t_cond is not None:
            crc_markers.append(
                {
                    "alpha": float(alpha),
                    "coverage": t_cov,
                    "risk": t_cond,
                    "marginal_risk": t_marg,
                    "label_prefix": f"CRC (α_marg={alpha:.2f})",
                    "threshold": tau_c_json,
                }
            )

        ltt = pc.fit_ltt_conditional_risk_threshold(cal_scores, cal_errors, float(alpha), delta=delta)
        tau_l = float(ltt["threshold"])
        l_nacc, l_cov, l_marg, l_cond = _eval_test(tau_l)
        tau_l_json = round(tau_l, 6) if math.isfinite(tau_l) else None
        tau_l_disp = f"{tau_l:.4f}" if math.isfinite(tau_l) else "inf"
        ltt_entry = {
            "model": primary_model,
            "score_name": score_name,
            "method": "ltt_fst_conditional_risk",
            "target_alpha": round(float(alpha), 4),
            "delta": round(float(delta), 4),
            "feasible": bool(ltt["feasible"]),
            "threshold": tau_l_json,
            "threshold_is_inf": not math.isfinite(tau_l),
            "threshold_display": tau_l_disp,
            "n_cal": int(ltt["n_cal"]),
            "cal_n_accepted": int(ltt["n_accepted"]),
            "cal_coverage": _fmt_round(ltt["coverage"], 4),
            "cal_marginal_risk": None,
            "cal_upper_bound": _fmt_round(ltt["ucb_risk"], 4),
            "cal_conditional_risk": _fmt_round(ltt["empirical_conditional_risk"], 4),
            "n_test": n_test,
            "test_n_accepted": l_nacc,
            "test_coverage": _fmt_round(l_cov, 4),
            "test_marginal_risk": _fmt_round(l_marg, 4),
            "test_conditional_risk": _fmt_round(l_cond, 4),
            "n_min": int(ltt["n_min"]),
            "n_tested": int(ltt["n_tested"]),
        }
        rows.append(ltt_entry)
        ltt_details.append(ltt_entry)
        if ltt["feasible"] and l_nacc > 0 and l_cond is not None:
            ltt_markers.append({"alpha": float(alpha), "delta": float(delta), "coverage": l_cov, "risk": l_cond, "threshold": tau_l_json})

    # Compute raw & calibrated risk-coverage curves for msp/margin/entropy/energy.
    curves: Dict[str, Any] = {}
    if test_logits is not None:
        raw_probs_t = [list(softmax_temperature(lg, 1.0)) for lg in test_logits]
        t_use_val = t_use if t_use is not None else 1.0
        cal_probs_t = [list(softmax_temperature(lg, t_use_val)) for lg in test_logits]
        for method in VALID_UNCERTAINTY_METHODS:
            if method == "energy":
                raw_s = [energy_score(lg, temperature=1.0) for lg in test_logits]
                cal_s = [energy_score(lg, temperature=t_use_val) for lg in test_logits]
            else:
                raw_s = [uncertainty_score(p, method) for p in raw_probs_t]
                cal_s = [uncertainty_score(p, method) for p in cal_probs_t]
            raw_rc = pc.risk_coverage_curve(raw_s, test_correct)
            cal_rc = pc.risk_coverage_curve(cal_s, test_correct)
            curves[f"raw_{method}"] = {
                "coverages": raw_rc["coverages"],
                "risks": raw_rc["risks"],
                "aurc": raw_rc["aurc"],
                "excess_aurc": raw_rc["excess_aurc"],
            }
            curves[f"calibrated_{method}"] = {
                "coverages": cal_rc["coverages"],
                "risks": cal_rc["risks"],
                "aurc": cal_rc["aurc"],
                "excess_aurc": cal_rc["excess_aurc"],
            }
    else:
        for method in ("msp", "margin", "entropy"):
            raw_s = [uncertainty_score(p, method) for p in test_probs]
            raw_rc = pc.risk_coverage_curve(raw_s, test_correct)
            curves[f"raw_{method}"] = {
                "coverages": raw_rc["coverages"],
                "risks": raw_rc["risks"],
                "aurc": raw_rc["aurc"],
                "excess_aurc": raw_rc["excess_aurc"],
            }

    rc_curves_payload = {
        "model": primary_model,
        "temperature_t": t_use,
        "curves": curves,
        "crc_markers": crc_markers,
        "ltt_markers": ltt_markers,
    }
    risk_details = {
        "model": primary_model,
        "score_name": score_name,
        "temperature_t_used": t_use,
        "alphas": [float(a) for a in alphas],
        "ltt_delta": float(delta),
        "assumption": (
            "Requires exchangeability between cal and test splits; finite-sample "
            "guarantees are NOT valid under temporal or domain shift. "
            "Two additional caveats apply: (a) mild coupling is introduced when the "
            "scalar temperature T is fit on cal before fitting CRC/LTT on the same "
            "cal split; (b) LTT scans realized cal score order statistics rather "
            "than a pre-specified data-independent threshold grid."
        ),
        "crc": crc_details,
        "ltt": ltt_details,
    }
    return rows, risk_details, rc_curves_payload


def _fit_tier0_priors_from_cal(routing_bundle: Mapping[str, Any]) -> Dict[str, float]:
    """Fit Beta-smoothed Tier-0 rule precision priors strictly on cal_uids (never test)."""
    cal_labels = routing_bundle.get("cal_labels")
    cal_t0 = routing_bundle.get("tier0_cal_signals")
    if not cal_labels or not cal_t0 or len(cal_labels) != len(cal_t0):
        return {}
    rule_hits: List[Optional[str]] = []
    val_correct: List[bool] = []
    for y_true, sig in zip(cal_labels, cal_t0):
        if not isinstance(sig, dict):
            continue
        if sig.get("matched") is False:
            continue
        raw_lbl = sig.get("label")
        if raw_lbl is None:
            continue
        rule_key: Optional[str] = None
        for k in ("rule_key", "rule_id", "domain"):
            v = sig.get(k)
            if isinstance(v, str) and v.strip():
                rule_key = v.strip()
                break
        if rule_key is None:
            continue
        rule_hits.append(rule_key)
        val_correct.append(bool(_label_to_id(raw_lbl) == int(y_true)))
    if not rule_hits:
        return {}
    return pc.fit_tier0_rule_priors(rule_hits, val_correct, alpha=2.0, beta=2.0)


def _evaluate_cascade_gain_curve(
    *,
    routing_bundle: Mapping[str, Any],
    cfg: RoutingCalibrationConfig,
    budgets: Sequence[float],
    ref_point: Tuple[float, float],
    t0_latency_ms: float = 0.05,
    t1_latency_ms: float = 5.0,
    t2_latency_ms: float = 100.0,
) -> Optional[Dict[str, Any]]:
    cal_labels = routing_bundle.get("cal_labels")
    cal_t1_logits = routing_bundle.get("cal_t1_logits")
    cal_t2_preds = routing_bundle.get("cal_t2_preds")
    if not (cal_labels and cal_t1_logits and cal_t2_preds):
        return None
    if not (len(cal_labels) == len(cal_t1_logits) == len(cal_t2_preds)):
        return None

    n_classes = len(cal_t1_logits[0])
    cal_probs = [softmax_temperature(lg, cfg.temperature_t1) for lg in cal_t1_logits]
    cal_scores = [max(p) for p in cal_probs]
    cal_t1_preds = [max(range(n_classes), key=lambda c: (p[c], -c)) for p in cal_probs]
    cal_t1_ok = [bool(p == y) for p, y in zip(cal_t1_preds, cal_labels)]
    cal_t2_ok = [bool(p == y) for p, y in zip(cal_t2_preds, cal_labels)]
    gain_model = pc.fit_cascade_router_gain(cal_scores, cal_t1_ok, cal_t2_ok, n_bins=10)

    test_y = list(routing_bundle["labels"])
    test_logits = routing_bundle["t1_logits"]
    test_t2 = list(routing_bundle["t2_preds"])
    t0_sigs = routing_bundle.get("tier0_signals")
    n_test = len(test_y)
    test_probs = [softmax_temperature(lg, cfg.temperature_t1) for lg in test_logits]
    test_scores = [max(p) for p in test_probs]
    test_t1_preds = [max(range(n_classes), key=lambda c: (p[c], -c)) for p in test_probs]
    pred_gains = [pc.predict_cascade_gain(gain_model, s, metric="net_gain") for s in test_scores]
    label_ids = sorted(set(test_y) | set(test_t1_preds) | set(test_t2))

    parsed_t0: List[Tuple[Optional[int], Optional[float], bool]] = []
    if t0_sigs is None:
        parsed_t0 = [(None, None, False)] * n_test
    else:
        for sig in t0_sigs:
            if not isinstance(sig, dict) or sig.get("matched") is False:
                parsed_t0.append((None, None, False))
                continue
            conflict = bool(sig.get("conflict", False))
            raw_lbl = sig.get("label")
            lbl_idx = _label_to_id(raw_lbl) if raw_lbl is not None else None
            rk = None
            for k in ("rule_key", "rule_id", "domain"):
                v = sig.get(k)
                if isinstance(v, str) and v.strip():
                    rk = v.strip()
                    break
            prior = cfg.domain_rule_priors.get(rk) if rk is not None else None
            if prior is None:
                for pk in ("prior", "precision", "confidence"):
                    if sig.get(pk) is not None:
                        prior = float(sig[pk])
                        break
            parsed_t0.append((lbl_idx, prior, conflict))

    curve: List[Dict[str, Any]] = []
    for b in budgets:
        budget_k = int(round(float(b) * n_test))
        preds_c: List[int] = []
        tiers_c: List[str] = []
        lats_c: List[float] = []
        cands: List[int] = []
        for i, (lbl, prior, conflict) in enumerate(parsed_t0):
            accept_t0 = (
                lbl is not None
                and not (conflict and cfg.tier0_conflict_escalate)
                and prior is not None
                and prior >= cfg.tau_rule_accept
            )
            if accept_t0:
                preds_c.append(lbl)
                tiers_c.append("tier0")
                lats_c.append(t0_latency_ms)
            else:
                preds_c.append(test_t1_preds[i])
                tiers_c.append("tier1")
                lats_c.append((t0_latency_ms + t1_latency_ms) if t0_sigs is not None else t1_latency_ms)
                cands.append(i)
        esc_cnt = min(budget_k, len(cands))
        esc_idx = sorted(cands, key=lambda i: (-pred_gains[i], test_scores[i], i))[:esc_cnt]
        for i in esc_idx:
            preds_c[i] = test_t2[i]
            tiers_c[i] = "tier2"
            lats_c[i] += t2_latency_ms
        curve.append(
            {
                "policy": "cascade_router_gain",
                "target_budget": float(b),
                "accuracy": pc.accuracy(test_y, preds_c),
                "macro_f1": pc.macro_f1(test_y, preds_c, labels=label_ids),
                "mean_latency_ms": math.fsum(lats_c) / n_test,
                "t0_rate": sum(1 for t in tiers_c if t == "tier0") / n_test,
                "t1_rate": sum(1 for t in tiers_c if t == "tier1") / n_test,
                "t2_rate": sum(1 for t in tiers_c if t == "tier2") / n_test,
                "abstain_rate": 0.0,
            }
        )

    frontier = pc.extract_pareto_frontier(curve, latency_key="mean_latency_ms", quality_key="macro_f1")
    hv = pc.pareto_hypervolume_2d(curve, ref_point, latency_key="mean_latency_ms", quality_key="macro_f1")
    return {
        "model": gain_model,
        "curve": curve,
        "pareto_frontier": frontier,
        "hypervolume": hv,
        "ref_point": list(ref_point),
    }


def _delta_ibc_with_reason(
    method_perf: Optional[float],
    method_cost: Optional[float],
    weak_perf: Optional[float],
    weak_cost: Optional[float],
    strong_perf: Optional[float],
    strong_cost: Optional[float],
) -> Tuple[Optional[float], Optional[str]]:
    val = _finite_or_none(
        pc.delta_ibc(method_perf, method_cost, weak_perf, weak_cost, strong_perf, strong_cost)
    )
    if val is not None:
        return val, None
    if None in (method_perf, method_cost, weak_perf, weak_cost, strong_perf, strong_cost):
        return None, "missing_or_nonfinite_input"
    assert (
        method_perf is not None
        and method_cost is not None
        and weak_perf is not None
        and weak_cost is not None
        and strong_perf is not None
        and strong_cost is not None
    )
    reasons: List[str] = []
    if strong_cost <= weak_cost:
        reasons.append("strong_cost_le_weak_cost")
    if strong_perf <= weak_perf:
        reasons.append("strong_perf_le_weak_perf")
    if method_cost <= weak_cost:
        reasons.append("method_cost_le_weak_cost")
    return None, ";".join(reasons) if reasons else "undefined_delta_ibc"


def _compute_routing_efficiency_diagnostics(
    curves_by_policy: Mapping[str, Sequence[Mapping[str, Any]]],
    operating_policies: Mapping[str, Mapping[str, Any]],
    *,
    quality_key: str = "macro_f1",
    operating_budget_frac: float = 0.2,
    cpt_targets: Sequence[float] = DEFAULT_CPT_TARGETS,
    gain_res: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute RouteLLM (APGR, CPT) and AutoMix (Delta_IBC) diagnostics with strict None semantics."""
    all_curves: Dict[str, Sequence[Mapping[str, Any]]] = {
        pol: list(pts) for pol, pts in curves_by_policy.items()
    }
    all_operating: Dict[str, Mapping[str, Any]] = dict(operating_policies)
    if isinstance(gain_res, Mapping) and isinstance(gain_res.get("curve"), Sequence):
        g_curve = list(gain_res["curve"])
        all_curves["cascade_router_gain"] = g_curve
        g_op = next(
            (p for p in g_curve if abs(float(p["target_budget"]) - operating_budget_frac) < 1e-6),
            None,
        )
        if g_op is not None:
            all_operating["cascade_router_gain"] = g_op

    metric_keys: List[str] = [quality_key]
    if "accuracy" not in metric_keys:
        metric_keys.append("accuracy")

    per_metric: Dict[str, Any] = {}
    for mkey in metric_keys:
        weak_pts = all_curves.get("tier1_only") or []
        strong_pts = all_curves.get("tier2_only") or []
        weak_op = all_operating.get("tier1_only")
        strong_op = all_operating.get("tier2_only")

        weak_perf = _finite_or_none(
            weak_op.get(mkey) if isinstance(weak_op, Mapping) else (weak_pts[0].get(mkey) if weak_pts else None)
        )
        weak_cost = _finite_or_none(
            weak_op.get("mean_latency_ms")
            if isinstance(weak_op, Mapping)
            else (weak_pts[0].get("mean_latency_ms") if weak_pts else None)
        )
        strong_perf = _finite_or_none(
            strong_op.get(mkey) if isinstance(strong_op, Mapping) else (strong_pts[0].get(mkey) if strong_pts else None)
        )
        strong_cost = _finite_or_none(
            strong_op.get("mean_latency_ms")
            if isinstance(strong_op, Mapping)
            else (strong_pts[0].get("mean_latency_ms") if strong_pts else None)
        )

        apgr_map: Dict[str, Optional[float]] = {}
        apgr_none_reasons: Dict[str, Optional[str]] = {}
        cpt_map: Dict[str, Dict[str, Optional[float]]] = {}
        cost_span_map: Dict[str, Optional[List[float]]] = {}
        op_ibc_map: Dict[str, Optional[float]] = {}
        op_ibc_reasons: Dict[str, Optional[str]] = {}
        sweep_ibc_map: Dict[str, List[Dict[str, Any]]] = {}

        for pol in sorted(all_curves.keys()):
            pts = all_curves[pol]
            cost_fracs = [_finite_or_none(p.get("t2_rate")) for p in pts]
            perfs = [_finite_or_none(p.get(mkey)) for p in pts]
            valid_pairs = [(c, r) for c, r in zip(cost_fracs, perfs) if c is not None and r is not None]
            distinct_costs = sorted({c for c, _ in valid_pairs})
            cost_span_map[pol] = [distinct_costs[0], distinct_costs[-1]] if distinct_costs else None

            apgr_val = _finite_or_none(pc.apgr(cost_fracs, perfs, weak_perf, strong_perf))
            apgr_map[pol] = apgr_val
            if apgr_val is not None:
                apgr_none_reasons[pol] = None
            elif weak_perf is None or strong_perf is None:
                apgr_none_reasons[pol] = "missing_or_nonfinite_baseline"
            elif strong_perf <= weak_perf:
                apgr_none_reasons[pol] = "strong_perf_le_weak_perf"
            elif len(distinct_costs) < 2:
                apgr_none_reasons[pol] = "fewer_than_two_distinct_t2_rates"
            else:
                apgr_none_reasons[pol] = "undefined_apgr"

            cpt_map[pol] = {
                f"{float(t):g}": _finite_or_none(pc.cpt(cost_fracs, perfs, weak_perf, strong_perf, target_pgr=float(t)))
                for t in cpt_targets
            }

            op_pt = all_operating.get(pol)
            op_perf = _finite_or_none(op_pt.get(mkey)) if isinstance(op_pt, Mapping) else None
            op_cost = _finite_or_none(op_pt.get("mean_latency_ms")) if isinstance(op_pt, Mapping) else None
            op_ibc, op_reason = _delta_ibc_with_reason(
                op_perf, op_cost, weak_perf, weak_cost, strong_perf, strong_cost
            )
            op_ibc_map[pol] = op_ibc
            op_ibc_reasons[pol] = op_reason

            sweep_entries: List[Dict[str, Any]] = []
            for p, c_frac, p_val in zip(pts, cost_fracs, perfs):
                m_cost = _finite_or_none(p.get("mean_latency_ms"))
                d_ibc, d_reason = _delta_ibc_with_reason(
                    p_val, m_cost, weak_perf, weak_cost, strong_perf, strong_cost
                )
                sweep_entries.append(
                    {
                        "target_budget": _finite_or_none(p.get("target_budget")),
                        "t2_rate": c_frac,
                        "mean_latency_ms": m_cost,
                        mkey: p_val,
                        "delta_ibc_pct": d_ibc,
                        "none_reason": d_reason,
                    }
                )
            sweep_ibc_map[pol] = sweep_entries

        per_metric[mkey] = {
            "weak_perf": weak_perf,
            "strong_perf": strong_perf,
            "weak_cost_ms": weak_cost,
            "strong_cost_ms": strong_cost,
            "apgr_by_policy": apgr_map,
            "apgr_none_reasons": apgr_none_reasons,
            "cpt_by_policy": cpt_map,
            "cost_span_by_policy": cost_span_map,
            "delta_ibc_by_policy": op_ibc_map,
            "delta_ibc_none_reasons": op_ibc_reasons,
            "delta_ibc_by_budget": sweep_ibc_map,
        }

    primary = per_metric[quality_key]
    return {
        "weak_policy": "tier1_only",
        "strong_policy": "tier2_only",
        "quality_key": quality_key,
        "cost_frac_source": "realized_t2_rate",
        "operating_budget_frac": float(operating_budget_frac),
        "cpt_targets": [float(t) for t in cpt_targets],
        "weak_perf": primary["weak_perf"],
        "strong_perf": primary["strong_perf"],
        "weak_cost_ms": primary["weak_cost_ms"],
        "strong_cost_ms": primary["strong_cost_ms"],
        "apgr_by_policy": primary["apgr_by_policy"],
        "apgr_none_reasons": primary["apgr_none_reasons"],
        "cpt_by_policy": primary["cpt_by_policy"],
        "cost_span_by_policy": primary["cost_span_by_policy"],
        "delta_ibc_by_policy": primary["delta_ibc_by_policy"],
        "delta_ibc_none_reasons": primary["delta_ibc_none_reasons"],
        "delta_ibc_by_budget": primary["delta_ibc_by_budget"],
        "by_metric": per_metric,
        "honesty_note": (
            "APGR and CPT (RouteLLM; Ong et al., ICLR 2025) use realized strong-model call fraction "
            "(t2_rate) without extrapolating beyond each policy's observed cost span; single-tier "
            "policies with <2 distinct t2_rate values yield None for APGR, and unreachable target_pgr "
            "values yield None for CPT. Delta_IBC (AutoMix; Aggarwal et al., NeurIPS 2024) uses "
            "mean_latency_ms as cost relative to weak=tier1_only and strong=tier2_only; it returns "
            "None (never 0.0) when method_cost <= weak_cost (e.g., Tier-0 early exits lowering mean "
            "latency below tier1_only), strong_cost <= weak_cost, or strong_perf <= weak_perf "
            "(zero/inverted baseline gap)."
        ),
    }


def _evaluate_routing(
    routing_bundle: Dict[str, Any],
    seed: int,
    *,
    temperature_t1: float = 1.0,
    source_model: Optional[str] = None,
    smoke_mode: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    safe_t1 = (
        float(temperature_t1)
        if (isinstance(temperature_t1, (int, float)) and not isinstance(temperature_t1, bool) and math.isfinite(temperature_t1) and temperature_t1 > 0)
        else 1.0
    )
    fitted_priors = _fit_tier0_priors_from_cal(routing_bundle)
    cfg = RoutingCalibrationConfig(
        temperature_t1=safe_t1,
        tau_rule_accept=0.82,
        tau_t1_accept=0.72,
        domain_rule_priors=fitted_priors,
        experimental=True,
    )
    n_seeds = 50 if smoke_mode else 200
    res = pc.evaluate_routing_policies(
        routing_bundle["labels"],
        routing_bundle["t1_logits"],
        routing_bundle["t2_preds"],
        tier0_signals=routing_bundle.get("tier0_signals"),
        config=cfg,
        t2_budget_frac=0.2,
        random_seeds=n_seeds,
        base_seed=seed,
        return_per_item=True,
    )

    # Paired McNemar tests across policies at the operating budget (0.2).
    mcnemar_pairs: List[Tuple[str, str]] = []
    if "naive_confidence" in res and res["naive_confidence"].get("per_item"):
        for pol in sorted(res.keys()):
            if pol in ("naive_confidence", "random", "oracle"):
                continue
            if res[pol].get("per_item"):
                mcnemar_pairs.append((pol, "naive_confidence"))
    if "calibrated_energy" in res and "raw_energy" in res:
        if res["calibrated_energy"].get("per_item") and res["raw_energy"].get("per_item"):
            mcnemar_pairs.append(("calibrated_energy", "raw_energy"))

    mcnemar_records: List[Dict[str, Any]] = []
    raw_ps: List[float] = []
    for pol_a, pol_b in mcnemar_pairs:
        corr_a = [bool(it["correct"]) for it in res[pol_a]["per_item"]]
        corr_b = [bool(it["correct"]) for it in res[pol_b]["per_item"]]
        mc = _sanitize_mcnemar(ps.mcnemar_test(corr_a, corr_b))
        p_val = float(mc["p_value_exact"])
        raw_ps.append(p_val)
        mcnemar_records.append({"policy_a": pol_a, "policy_b": pol_b, **mc})
    if raw_ps:
        p_holms = ps.holm_bonferroni(raw_ps)
        q_bhs = ps.benjamini_hochberg(raw_ps)
        for rec, ph, qb in zip(mcnemar_records, p_holms, q_bhs):
            rec["p_holm"] = round(float(ph), 6)
            rec["q_bh"] = round(float(qb), 6)
            rec["sig"] = _sig_marker(float(ph))

    rows: List[Dict[str, Any]] = []
    frontier_input: List[Dict[str, Any]] = []
    for policy_name, info in res.items():
        if policy_name == "random":
            acc = info["accuracy_stats"]["mean"]
            mf1 = info["macro_f1_stats"]["mean"]
            lat = info["latency_stats"]["mean"]
            t2_frac = info.get("t2_rate")
        else:
            acc = info.get("accuracy")
            mf1 = info.get("macro_f1")
            lat = info.get("mean_latency_ms")
            t2_frac = info.get("t2_rate")
        abstain_frac = info.get("abstain_rate")
        if lat is not None and mf1 is not None:
            frontier_input.append({"policy": policy_name, "mean_latency_ms": float(lat), "macro_f1": float(mf1)})
        rows.append(
            {
                "policy": policy_name,
                "accuracy": _fmt_round(acc, 4),
                "macro_f1": _fmt_round(mf1, 4),
                "mean_latency_ms": _fmt_round(lat, 4),
                "t2_frac": _fmt_round(t2_frac, 4),
                "abstain_frac": _fmt_round(abstain_frac, 4),
            }
        )
    frontier = pc.extract_pareto_frontier(frontier_input, latency_key="mean_latency_ms", quality_key="macro_f1")

    # Full budget sweep Pareto + 2D hypervolume.
    sweep_res = pc.sweep_routing_budgets(
        routing_bundle["labels"],
        routing_bundle["t1_logits"],
        routing_bundle["t2_preds"],
        tier0_signals=routing_bundle.get("tier0_signals"),
        config=cfg,
        budgets=DEFAULT_SWEEP_BUDGETS,
        uncertainty_methods=VALID_UNCERTAINTY_METHODS,
        random_seeds=n_seeds,
        base_seed=seed,
    )
    ref_pt = (float(sweep_res["ref_point"][0]), float(sweep_res["ref_point"][1]))
    gain_res = _evaluate_cascade_gain_curve(
        routing_bundle=routing_bundle,
        cfg=cfg,
        budgets=DEFAULT_SWEEP_BUDGETS,
        ref_point=ref_pt,
    )
    eff_diag = _compute_routing_efficiency_diagnostics(
        sweep_res["curves_by_policy"],
        res,
        quality_key=str(sweep_res["quality_key"]),
        operating_budget_frac=0.2,
        cpt_targets=DEFAULT_CPT_TARGETS,
        gain_res=gain_res,
    )

    global_frontier_keys = {
        (p.get("policy"), round(float(p["mean_latency_ms"]), 6), round(float(p["macro_f1"]), 6))
        for p in sweep_res["global_pareto_frontier"]
    }
    pareto_rows: List[Dict[str, Any]] = []
    hv_map = sweep_res["hypervolume_by_policy"]
    global_hv = float(sweep_res["global_hypervolume"])

    for pol, pts in sweep_res["curves_by_policy"].items():
        pol_frontier_keys = {
            (round(float(p["mean_latency_ms"]), 6), round(float(p["macro_f1"]), 6))
            for p in sweep_res["pareto_frontiers_by_policy"].get(pol, [])
        }
        for pt in pts:
            lat_r = round(float(pt["mean_latency_ms"]), 6)
            f1_r = round(float(pt["macro_f1"]), 6)
            fs = pt.get("macro_f1_stats") if pol == "random" else None
            pareto_rows.append(
                {
                    "policy": pol,
                    "target_budget": _fmt_round(pt.get("target_budget"), 3),
                    "accuracy": _fmt_round(pt.get("accuracy"), 4),
                    "macro_f1": _fmt_round(pt.get("macro_f1"), 4),
                    "mean_latency_ms": _fmt_round(pt.get("mean_latency_ms"), 4),
                    "t0_rate": _fmt_round(pt.get("t0_rate"), 4),
                    "t1_rate": _fmt_round(pt.get("t1_rate"), 4),
                    "t2_rate": _fmt_round(pt.get("t2_rate"), 4),
                    "abstain_rate": _fmt_round(pt.get("abstain_rate"), 4),
                    "on_policy_frontier": (lat_r, f1_r) in pol_frontier_keys,
                    "on_global_frontier": (pol, lat_r, f1_r) in global_frontier_keys,
                    "policy_hypervolume": _fmt_round(hv_map.get(pol), 4),
                    "global_hypervolume": _fmt_round(global_hv, 4),
                    "random_f1_q25": _fmt_round(fs.get("q25"), 4) if isinstance(fs, dict) else None,
                    "random_f1_q75": _fmt_round(fs.get("q75"), 4) if isinstance(fs, dict) else None,
                }
            )

    if gain_res is not None:
        g_front_keys = {
            (round(float(p["mean_latency_ms"]), 6), round(float(p["macro_f1"]), 6))
            for p in gain_res["pareto_frontier"]
        }
        for pt in gain_res["curve"]:
            lat_r = round(float(pt["mean_latency_ms"]), 6)
            f1_r = round(float(pt["macro_f1"]), 6)
            pareto_rows.append(
                {
                    "policy": "cascade_router_gain",
                    "target_budget": _fmt_round(pt.get("target_budget"), 3),
                    "accuracy": _fmt_round(pt.get("accuracy"), 4),
                    "macro_f1": _fmt_round(pt.get("macro_f1"), 4),
                    "mean_latency_ms": _fmt_round(pt.get("mean_latency_ms"), 4),
                    "t0_rate": _fmt_round(pt.get("t0_rate"), 4),
                    "t1_rate": _fmt_round(pt.get("t1_rate"), 4),
                    "t2_rate": _fmt_round(pt.get("t2_rate"), 4),
                    "abstain_rate": _fmt_round(pt.get("abstain_rate"), 4),
                    "on_policy_frontier": (lat_r, f1_r) in g_front_keys,
                    "on_global_frontier": None,
                    "policy_hypervolume": _fmt_round(gain_res["hypervolume"], 4),
                    "global_hypervolume": _fmt_round(global_hv, 4),
                    "random_f1_q25": None,
                    "random_f1_q75": None,
                }
            )

    rt_details: Dict[str, Any] = {
        "temperature_t1_used": safe_t1,
        "temperature_t1_source_model": source_model,
        "domain_rule_priors_fitted": fitted_priors,
        "tier0_priors_source": "cal_split" if fitted_priors else "none",
        "operating_budget_frac": 0.2,
        "pairwise_mcnemar": mcnemar_records,
        "policies": res,
        "pareto_frontier": frontier,
        "delta_ibc_by_policy": eff_diag["delta_ibc_by_policy"],
        "delta_ibc_none_reasons": eff_diag["delta_ibc_none_reasons"],
        "apgr_by_policy": eff_diag["apgr_by_policy"],
        "cpt_by_policy": eff_diag["cpt_by_policy"],
        "efficiency_honesty_note": eff_diag["honesty_note"],
    }
    pareto_payload: Dict[str, Any] = {
        "budgets": list(sweep_res["budgets"]),
        "quality_key": sweep_res["quality_key"],
        "ref_point": list(ref_pt),
        "curves_by_policy": sweep_res["curves_by_policy"],
        "pareto_frontiers_by_policy": sweep_res["pareto_frontiers_by_policy"],
        "hypervolume_by_policy": hv_map,
        "global_pareto_frontier": sweep_res["global_pareto_frontier"],
        "global_hypervolume": global_hv,
        "cascade_router_gain": gain_res,
        "apgr_by_policy": eff_diag["apgr_by_policy"],
        "cpt_by_policy": eff_diag["cpt_by_policy"],
        "delta_ibc_by_policy": eff_diag["delta_ibc_by_policy"],
        "efficiency_diagnostics": eff_diag,
    }
    return rows, rt_details, pareto_rows, pareto_payload


def _per_query_metric_maps(
    runs: Mapping[str, Sequence[Any]],
    relevances: Mapping[str, Sequence[Any]],
    *,
    metric_keys: Sequence[str],
    graded_relevances: Optional[Mapping[str, Mapping[str, float]]] = None,
) -> Dict[str, Dict[str, Optional[float]]]:
    """Compute per-query IR metrics aligned by query ID; missing/dropped queries map to None."""
    sorted_qids = sorted(relevances.keys())
    out: Dict[str, Dict[str, Optional[float]]] = {mkey: {} for mkey in metric_keys}
    for mkey in metric_keys:
        m_name, k_str = mkey.split("@", 1)
        k_int = int(k_str)
        for qid in sorted_qids:
            if qid not in runs:
                out[mkey][qid] = None
                continue
            ret_q = runs[qid]
            rel_q = relevances[qid]
            if m_name == "ndcg":
                if graded_relevances is not None and qid in graded_relevances:
                    val = pre.ndcg_at_k(ret_q, graded_relevances[qid], k_int)
                else:
                    val = pre.ndcg_at_k(ret_q, {d: 1.0 for d in set(rel_q)}, k_int)
            elif m_name == "mrr":
                val = pre.mrr_at_k(ret_q, rel_q, k_int)
            elif m_name == "recall":
                val = pre.true_recall_at_k(ret_q, rel_q, k_int)
            elif m_name == "hit":
                val = pre.hit_at_k(ret_q, rel_q, k_int)
            elif m_name == "map":
                val = pre.ap_at_k(ret_q, rel_q, k_int)
            else:
                raise ValueError(f"Unsupported per-query diagnostic metric: {mkey!r}")
            out[mkey][qid] = _finite_or_none(val)
    return out


def _evaluate_cc_tmm_ablation(
    cc_cfg: Any,
    test_relevances: Mapping[str, Sequence[Any]],
    *,
    ks: Sequence[int] = (1, 5, 10),
    graded_relevances: Optional[Mapping[str, Mapping[str, float]]] = None,
) -> Tuple[Dict[str, Any], Optional[Dict[str, List[str]]]]:
    """Evaluate CC/TMM fusion when explicit theoretical_mins are supplied (never guesses bounds)."""
    sorted_qids = sorted(test_relevances.keys())
    if not isinstance(cc_cfg, dict):
        return (
            {
                "status": "skipped_missing_config",
                "eval": None,
                "n_queries_total": len(sorted_qids),
                "n_queries_evaluated": 0,
                "n_queries_skipped_empty_fusion": 0,
                "skipped_query_ids": [],
                "score_range_note": (
                    "Provide rrf_ablation.cc_tmm with test_score_maps, weights, and explicit "
                    "theoretical_mins (e.g. 0.0 for BM25 >= 0, -1.0 for cosine in [-1, 1]; negate "
                    "SQLite FTS5 bm25() scores before supplying m_t=0.0). Runner refuses to guess bounds."
                ),
            },
            None,
        )

    for req_key in ("test_score_maps", "weights", "theoretical_mins"):
        if req_key not in cc_cfg:
            raise ValueError(f"rrf_ablation.cc_tmm missing required key {req_key!r}")

    test_score_maps = cc_cfg["test_score_maps"]
    if not isinstance(test_score_maps, Mapping):
        raise ValueError("rrf_ablation.cc_tmm.test_score_maps must be a mapping of qid -> list of score maps")
    weights = list(cc_cfg["weights"])
    theoretical_mins = list(cc_cfg["theoretical_mins"])
    theoretical_maxs = list(cc_cfg["theoretical_maxs"]) if cc_cfg.get("theoretical_maxs") is not None else None
    missing_policy = str(cc_cfg.get("missing_policy", "zero"))
    retriever_names = list(cc_cfg["retriever_names"]) if cc_cfg.get("retriever_names") is not None else None

    cc_runs: Dict[str, List[str]] = {}
    skipped_empty_ids: List[str] = []
    missing_score_ids: List[str] = []
    for qid in sorted_qids:
        if qid not in test_score_maps:
            missing_score_ids.append(qid)
            continue
        fused = pre.fuse_cc_tmm(
            test_score_maps[qid],
            weights,
            theoretical_mins,
            theoretical_maxs=theoretical_maxs,
            missing_policy=missing_policy,
        )
        if not fused:
            skipped_empty_ids.append(qid)
            continue
        cc_runs[qid] = [str(d) for d, _ in fused]

    active_rels = {q: test_relevances[q] for q in sorted(cc_runs.keys())}
    cc_eval = (
        pre.evaluate_retrieval_run(cc_runs, active_rels, ks=ks, graded_relevances=graded_relevances)
        if active_rels
        else None
    )
    status = "ok" if cc_eval is not None else "empty_valid_queries"
    return (
        {
            "status": status,
            "retriever_names": retriever_names,
            "weights": weights,
            "theoretical_mins": theoretical_mins,
            "theoretical_maxs": theoretical_maxs,
            "missing_policy": missing_policy,
            "score_range_note": str(cc_cfg.get("score_range_note") or ""),
            "n_queries_total": len(sorted_qids),
            "n_queries_evaluated": len(active_rels),
            "n_queries_skipped_empty_fusion": len(skipped_empty_ids),
            "n_queries_missing_score_maps": len(missing_score_ids),
            "skipped_query_ids": skipped_empty_ids,
            "missing_score_map_query_ids": missing_score_ids,
            "eval": cc_eval,
        },
        cc_runs,
    )


def _compute_fusion_diagnostics(
    test_queries: Mapping[str, Sequence[Sequence[Any]]],
    test_relevances: Mapping[str, Sequence[Any]],
    fused_runs: Mapping[str, Optional[Mapping[str, Sequence[Any]]]],
    *,
    diag_metrics: Sequence[str] = ("ndcg@10", "mrr@10"),
    ks: Sequence[int] = (1, 5, 10),
    retriever_names: Optional[Sequence[str]] = None,
    graded_relevances: Optional[Mapping[str, Mapping[str, float]]] = None,
) -> Dict[str, Any]:
    """Compute fusion_tax_pct and per-query hurt_query_rate against component single retrievers."""
    sorted_qids = sorted(test_relevances.keys())
    if not sorted_qids:
        raise ValueError("test_relevances must be non-empty")

    n_ret: Optional[int] = None
    for qid in sorted_qids:
        if qid not in test_queries:
            raise ValueError(f"Query {qid!r} missing from test_queries")
        cur_len = len(test_queries[qid])
        if cur_len == 0:
            raise ValueError(f"test_queries[{qid!r}] must contain at least one retriever list")
        if n_ret is None:
            n_ret = cur_len
        elif cur_len != n_ret:
            raise ValueError(
                f"Inconsistent retriever count in test_queries[{qid!r}]: {cur_len} != {n_ret}"
            )
    assert n_ret is not None

    if retriever_names is not None:
        if len(retriever_names) != n_ret or len(set(retriever_names)) != n_ret:
            raise ValueError("retriever_names must be unique and match test_queries retriever count")
        single_names = [str(name) for name in retriever_names]
    else:
        single_names = [f"retriever_{i}" for i in range(n_ret)]

    single_runs: Dict[str, Dict[str, List[str]]] = {
        name: {qid: [str(d) for d in test_queries[qid][i]] for qid in sorted_qids}
        for i, name in enumerate(single_names)
    }
    single_evals: Dict[str, Dict[str, Any]] = {
        name: pre.evaluate_retrieval_run(single_runs[name], test_relevances, ks=ks, graded_relevances=graded_relevances)
        for name in single_names
    }
    single_per_q: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {
        name: _per_query_metric_maps(
            single_runs[name],
            test_relevances,
            metric_keys=diag_metrics,
            graded_relevances=graded_relevances,
        )
        for name in single_names
    }

    def _mean_over(values: Sequence[Optional[float]]) -> Optional[float]:
        valid = [float(v) for v in values if v is not None and math.isfinite(float(v))]
        if not valid:
            return None
        return math.fsum(valid) / len(valid)

    def _best_single_over(mkey: str, qids: Sequence[str]) -> Tuple[Optional[str], Optional[float]]:
        best_name: Optional[str] = None
        best_score: Optional[float] = None
        for name in single_names:
            sc = _mean_over([single_per_q[name][mkey][q] for q in qids])
            if sc is not None and (best_score is None or sc > best_score):
                best_name = name
                best_score = sc
        return best_name, best_score

    best_single_overall: Dict[str, Dict[str, Any]] = {}
    for mkey in diag_metrics:
        b_name, b_score = _best_single_over(mkey, sorted_qids)
        best_single_overall[mkey] = {"retriever": b_name, "score": b_score}

    single_summary: Dict[str, Any] = {}
    for name in single_names:
        entry: Dict[str, Any] = {"eval": single_evals[name]}
        for mkey in diag_metrics:
            _, k_str = mkey.split("@", 1)
            entry[mkey] = _finite_or_none(single_evals[name]["by_k"][int(k_str)][mkey])
        single_summary[name] = entry

    methods_out: Dict[str, Any] = {}
    for method_name, m_runs in fused_runs.items():
        if m_runs is None:
            methods_out[method_name] = None
            continue
        m_per_q = _per_query_metric_maps(
            m_runs,
            test_relevances,
            metric_keys=diag_metrics,
            graded_relevances=graded_relevances,
        )
        matched_qids = [q for q in sorted_qids if q in m_runs]
        method_metrics: Dict[str, Any] = {}
        for mkey in diag_metrics:
            fused_mean = _mean_over([m_per_q[mkey][q] for q in matched_qids]) if matched_qids else None
            best_s_name, best_s_mean = _best_single_over(mkey, matched_qids) if matched_qids else (None, None)
            tax_pct = _finite_or_none(pre.fusion_tax_pct(best_s_mean, fused_mean))
            hqr = pre.hurt_query_rate(
                m_per_q[mkey],
                {name: single_per_q[name][mkey] for name in single_names},
            )
            method_metrics[mkey] = {
                "fused_score": fused_mean,
                "best_single_retriever": best_s_name,
                "best_single_score": best_s_mean,
                "n_queries_matched_for_tax": len(matched_qids),
                "fusion_tax_pct": tax_pct,
                "hurt_query_rate": hqr,
            }
        methods_out[method_name] = method_metrics

    return {
        "metrics": list(diag_metrics),
        "retriever_names": single_names,
        "single_retrievers": single_summary,
        "best_single": best_single_overall,
        "methods": methods_out,
        "note": (
            "fusion_tax_pct = (best_single - fused) / best_single * 100 (>0 means fusion degraded "
            "relative to best single retriever mean; <0 means net gain; None when best_single <= 0 or "
            "missing). hurt_query_rate aligns fused(q) vs max_i single_i(q) per query ID "
            "(mean_delta = fused - best_single, opposite sign from fusion_tax_pct); missing or "
            "empty-fusion queries are counted in n_skipped without zero imputation."
        ),
    }


def _evaluate_retrieval(
    qrels_payload: Dict[str, Any],
    *,
    baseline_engine: str,
    seed: int,
    n_resamples: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], str, Optional[Dict[str, Any]]]:
    queries_meta: Dict[str, Dict[str, Any]] = qrels_payload["queries"]
    runs: Dict[str, Dict[str, List[str]]] = qrels_payload["runs"]
    docs_map: Dict[str, Dict[str, Any]] = qrels_payload.get("docs") or {}

    relevances = {qid: list(qmeta["relevant"]) for qid, qmeta in queries_meta.items()}
    graded = {
        qid: dict(qmeta["graded"])
        for qid, qmeta in queries_meta.items()
        if qmeta.get("graded")
    } or None

    cross_qids = [qid for qid, qmeta in queries_meta.items() if qmeta.get("is_cross_lingual")]
    overlap_findings: List[Dict[str, Any]] = []
    if docs_map:
        for qid in cross_qids:
            q_text = str(queries_meta[qid].get("query") or "")
            for doc_id in relevances[qid]:
                doc = docs_map.get(doc_id)
                if doc is None:
                    continue
                audit = pre.validate_zero_overlap(q_text, doc)
                if not audit["is_clean"]:
                    overlap_findings.append(
                        {"qid": qid, "doc_id": doc_id, "overlaps": audit["overlaps"]}
                    )

    engines = list(runs.keys())
    chosen_baseline = _select_baseline(
        engines,
        baseline_engine,
        ("fts", "bm25", "lexical", "00_lexical", "baseline"),
        "engine",
    )
    sorted_qids = sorted(relevances.keys())
    rows: List[Dict[str, Any]] = []
    details: Dict[str, Any] = {
        "baseline_engine_used": chosen_baseline,
        "overlap_audit_pairs_checked": sum(len(relevances[q]) for q in cross_qids if docs_map),
        "overlap_findings": overlap_findings,
        "engines": {},
    }

    per_q_r5: Dict[str, Dict[str, Optional[float]]] = {}
    per_q_mrr10: Dict[str, Dict[str, Optional[float]]] = {}
    per_q_ndcg10: Dict[str, Dict[str, Optional[float]]] = {}

    for eng in engines:
        ev = pre.evaluate_retrieval_run(runs[eng], relevances, ks=(1, 5, 10), graded_relevances=graded)
        by5 = ev["by_k"][5]
        by10 = ev["by_k"][10]

        q_r5_map: Dict[str, Optional[float]] = {}
        q_mrr_map: Dict[str, Optional[float]] = {}
        q_ndcg_map: Dict[str, Optional[float]] = {}
        for qid in sorted_qids:
            rel_q = relevances[qid]
            q_r5_map[qid] = pre.true_recall_at_k(runs[eng][qid], rel_q, 5)
            q_mrr_map[qid] = pre.mrr_at_k(runs[eng][qid], rel_q, 10)
            if graded is not None and qid in graded:
                q_ndcg_map[qid] = pre.ndcg_at_k(runs[eng][qid], graded[qid], 10)
            else:
                q_ndcg_map[qid] = pre.ndcg_at_k(runs[eng][qid], {d: 1.0 for d in set(rel_q)}, 10)
        per_q_r5[eng] = q_r5_map
        per_q_mrr10[eng] = q_mrr_map
        per_q_ndcg10[eng] = q_ndcg_map

        def _single_ci(qmap: Dict[str, Optional[float]], offset: int) -> Optional[Dict[str, Any]]:
            vals = [float(qmap[q]) for q in sorted_qids if qmap[q] is not None]
            if not vals:
                return None
            return ps.paired_bootstrap_ci(
                lambda s: math.fsum(s) / max(1, len(s)),
                vals,
                n_resamples=n_resamples,
                seed=seed + offset,
            )

        r5_ci = _single_ci(q_r5_map, 0)
        mrr_ci = _single_ci(q_mrr_map, 1)
        ndcg_ci = _single_ci(q_ndcg_map, 2)

        cross_r5: Optional[float] = None
        if cross_qids:
            cross_ev = pre.evaluate_retrieval_run(
                {q: runs[eng][q] for q in cross_qids},
                {q: relevances[q] for q in cross_qids},
                ks=(5,),
            )
            cross_r5 = cross_ev["by_k"][5]["recall@5"]

        rows.append(
            {
                "engine": eng,
                "n_queries": ev["n_queries"],
                "recall_at_5": _fmt_round(by5["recall@5"], 4),
                "recall_at_5_ci_low": _fmt_round(r5_ci["ci_low"], 4) if r5_ci else None,
                "recall_at_5_ci_high": _fmt_round(r5_ci["ci_high"], 4) if r5_ci else None,
                "hit_at_5": _fmt_round(by5["hit@5"], 4),
                "recall_at_10": _fmt_round(by10["recall@10"], 4),
                "hit_at_10": _fmt_round(by10["hit@10"], 4),
                "mrr_at_10": _fmt_round(by10["mrr@10"], 4),
                "mrr_at_10_ci_low": _fmt_round(mrr_ci["ci_low"], 4) if mrr_ci else None,
                "mrr_at_10_ci_high": _fmt_round(mrr_ci["ci_high"], 4) if mrr_ci else None,
                "ndcg_at_10": _fmt_round(by10["ndcg@10"], 4),
                "ndcg_at_10_ci_low": _fmt_round(ndcg_ci["ci_low"], 4) if ndcg_ci else None,
                "ndcg_at_10_ci_high": _fmt_round(ndcg_ci["ci_high"], 4) if ndcg_ci else None,
                "cross_lingual_recall_at_5": _fmt_round(cross_r5, 4),
                "vs_baseline": None,
                "p_raw": None,
                "p_holm": None,
                "q_bh": None,
                "p_raw_r5_wilcox": None,
                "p_raw_mrr10_wilcox": None,
                "p_holm_mrr10_wilcox": None,
                "q_bh_mrr10_wilcox": None,
                "p_raw_ndcg10_wilcox": None,
                "p_holm_ndcg10_wilcox": None,
                "q_bh_ndcg10_wilcox": None,
                "sig": "",
            }
        )
        details["engines"][eng] = {
            **ev,
            "recall_at_5_bootstrap": r5_ci,
            "mrr_at_10_bootstrap": mrr_ci,
            "ndcg_at_10_bootstrap": ndcg_ci,
        }

    def _paired_vecs(map_a: Dict[str, Optional[float]], map_b: Dict[str, Optional[float]]) -> Tuple[List[float], List[float]]:
        va: List[float] = []
        vb: List[float] = []
        for q in sorted_qids:
            xa, xb = map_a[q], map_b[q]
            if xa is not None and xb is not None:
                va.append(float(xa))
                vb.append(float(xb))
        return va, vb

    if len(engines) >= 2:
        p_r5_list: List[float] = []
        p_r5_idxs: List[int] = []
        p_mrr_list: List[float] = []
        p_mrr_idxs: List[int] = []
        p_ndcg_list: List[float] = []
        p_ndcg_idxs: List[int] = []

        for idx, row in enumerate(rows):
            eng = row["engine"]
            if eng == chosen_baseline:
                continue
            row["vs_baseline"] = f"vs {chosen_baseline}"

            # Recall@5: paired permutation + Wilcoxon signed-rank.
            a5, b5 = _paired_vecs(per_q_r5[eng], per_q_r5[chosen_baseline])
            if a5:
                perm = ps.paired_permutation_test(a5, b5, n_perm=min(n_resamples * 2, 5000), seed=seed)
                wx5 = ps.wilcoxon_signed_rank(a5, b5, zero_method="wilcox")
                p_val = float(perm["p_value"])
                row["p_raw"] = round(p_val, 6)
                row["p_raw_r5_wilcox"] = round(float(wx5["p_value"]), 6)
                p_r5_list.append(p_val)
                p_r5_idxs.append(idx)
                details["engines"][eng]["paired_perm_recall5_vs_baseline"] = perm
                details["engines"][eng]["wilcoxon_recall5_vs_baseline"] = wx5

            # MRR@10: Wilcoxon signed-rank + paired bootstrap delta CI.
            am, bm = _paired_vecs(per_q_mrr10[eng], per_q_mrr10[chosen_baseline])
            if am:
                wxm = ps.wilcoxon_signed_rank(am, bm, zero_method="wilcox")
                boot_m = ps.paired_bootstrap_ci(
                    lambda s: math.fsum(s) / max(1, len(s)),
                    am,
                    bm,
                    n_resamples=n_resamples,
                    seed=seed + 10,
                )
                row["p_raw_mrr10_wilcox"] = round(float(wxm["p_value"]), 6)
                p_mrr_list.append(float(wxm["p_value"]))
                p_mrr_idxs.append(idx)
                details["engines"][eng]["wilcoxon_mrr10_vs_baseline"] = wxm
                details["engines"][eng]["paired_bootstrap_delta_mrr10_vs_baseline"] = boot_m

            # nDCG@10: Wilcoxon signed-rank + paired bootstrap delta CI.
            an, bn = _paired_vecs(per_q_ndcg10[eng], per_q_ndcg10[chosen_baseline])
            if an:
                wxn = ps.wilcoxon_signed_rank(an, bn, zero_method="wilcox")
                boot_n = ps.paired_bootstrap_ci(
                    lambda s: math.fsum(s) / max(1, len(s)),
                    an,
                    bn,
                    n_resamples=n_resamples,
                    seed=seed + 20,
                )
                row["p_raw_ndcg10_wilcox"] = round(float(wxn["p_value"]), 6)
                p_ndcg_list.append(float(wxn["p_value"]))
                p_ndcg_idxs.append(idx)
                details["engines"][eng]["wilcoxon_ndcg10_vs_baseline"] = wxn
                details["engines"][eng]["paired_bootstrap_delta_ndcg10_vs_baseline"] = boot_n

        if p_r5_list:
            for idx, pa, qb in zip(p_r5_idxs, ps.holm_bonferroni(p_r5_list), ps.benjamini_hochberg(p_r5_list)):
                rows[idx]["p_holm"] = round(float(pa), 6)
                rows[idx]["q_bh"] = round(float(qb), 6)
                rows[idx]["sig"] = _sig_marker(float(pa))
        if p_mrr_list:
            for idx, pa, qb in zip(p_mrr_idxs, ps.holm_bonferroni(p_mrr_list), ps.benjamini_hochberg(p_mrr_list)):
                rows[idx]["p_holm_mrr10_wilcox"] = round(float(pa), 6)
                rows[idx]["q_bh_mrr10_wilcox"] = round(float(qb), 6)
        if p_ndcg_list:
            for idx, pa, qb in zip(p_ndcg_idxs, ps.holm_bonferroni(p_ndcg_list), ps.benjamini_hochberg(p_ndcg_list)):
                rows[idx]["p_holm_ndcg10_wilcox"] = round(float(pa), 6)
                rows[idx]["q_bh_ndcg10_wilcox"] = round(float(qb), 6)

    # Optional RRF + recency + linear-fusion ablation when provided in qrels_payload.
    rrf_ablation_out: Optional[Dict[str, Any]] = None
    rrf_cfg = qrels_payload.get("rrf_ablation")
    if isinstance(rrf_cfg, dict):
        metric_k = int(rrf_cfg.get("metric_k", 10))
        selection_metric = str(rrf_cfg.get("selection_metric", "ndcg"))
        ab_ks = tuple(sorted({1, 5, 10, metric_k}))
        test_graded = rrf_cfg.get("test_graded_relevances")
        ab = pre.ablate_rrf_grid(
            rrf_cfg["dev_queries"],
            rrf_cfg["dev_relevances"],
            rrf_cfg["test_queries"],
            rrf_cfg["test_relevances"],
            weights=rrf_cfg["weights"],
            dev_depth_priors=rrf_cfg.get("dev_depth_priors"),
            dev_curation_priors=rrf_cfg.get("dev_curation_priors"),
            dev_recency_priors=rrf_cfg.get("dev_recency_priors"),
            test_depth_priors=rrf_cfg.get("test_depth_priors"),
            test_curation_priors=rrf_cfg.get("test_curation_priors"),
            test_recency_priors=rrf_cfg.get("test_recency_priors"),
            k_grid=tuple(rrf_cfg.get("k_grid", (60.0,))),
            alpha_grid=tuple(rrf_cfg.get("alpha_grid", (0.0, 0.25, 0.5))),
            beta_grid=tuple(rrf_cfg.get("beta_grid", (0.0, 0.25, 0.5))),
            gamma_grid=tuple(rrf_cfg.get("gamma_grid", (0.0, 0.25))),
            mode=str(rrf_cfg.get("mode", "multiplicative")),
            metric_k=metric_k,
            selection_metric=selection_metric,
            dev_graded_relevances=rrf_cfg.get("dev_graded_relevances"),
            test_graded_relevances=test_graded,
            eval_ks=ab_ks,
        )

        # Reconstruct locked wRRF test ranked lists (base_rrf and full) for per-query diagnostics.
        bp = ab["best_params"]
        rrf_mode = str(bp.get("mode", "multiplicative"))
        rrf_base_runs: Dict[str, List[str]] = {}
        rrf_full_runs: Dict[str, List[str]] = {}
        test_dp = rrf_cfg.get("test_depth_priors")
        test_cp = rrf_cfg.get("test_curation_priors")
        test_rp = rrf_cfg.get("test_recency_priors")
        for qid in sorted(rrf_cfg["test_relevances"].keys()):
            fused_base = pre.compute_weighted_rrf(
                rrf_cfg["test_queries"][qid],
                rrf_cfg["weights"],
                k=bp["k"],
                alpha=0.0,
                beta=0.0,
                gamma=0.0,
                mode=rrf_mode,
            )
            fused_full = pre.compute_weighted_rrf(
                rrf_cfg["test_queries"][qid],
                rrf_cfg["weights"],
                k=bp["k"],
                depth_priors=(test_dp.get(qid) if test_dp is not None else None),
                curation_priors=(test_cp.get(qid) if test_cp is not None else None),
                recency_priors=(test_rp.get(qid) if test_rp is not None else None),
                alpha=bp["alpha"],
                beta=bp["beta"],
                gamma=bp["gamma"],
                mode=rrf_mode,
            )
            rrf_base_runs[qid] = [str(d) for d, _ in fused_base]
            rrf_full_runs[qid] = [str(d) for d, _ in fused_full]

        lin_summary: Optional[Dict[str, Any]] = None
        lin_runs: Optional[Dict[str, List[str]]] = None
        lin_cfg = rrf_cfg.get("linear_fusion")
        if isinstance(lin_cfg, dict):
            lin_runs = {}
            for qid, smaps in lin_cfg["test_score_maps"].items():
                fused = pre.compute_linear_fusion(
                    smaps,
                    lin_cfg["weights"],
                    norm=str(lin_cfg.get("norm", "minmax")),
                    comb_mode=str(lin_cfg.get("comb_mode", "sum")),
                )
                lin_runs[qid] = [str(d) for d, _ in fused]
            if test_graded is not None:
                lin_summary = pre.evaluate_retrieval_run(
                    lin_runs, rrf_cfg["test_relevances"], ks=ab_ks, graded_relevances=test_graded
                )
            else:
                lin_summary = pre.evaluate_retrieval_run(lin_runs, rrf_cfg["test_relevances"], ks=(1, 5, 10))

        cc_tmm_info, cc_tmm_runs = _evaluate_cc_tmm_ablation(
            rrf_cfg.get("cc_tmm"),
            rrf_cfg["test_relevances"],
            ks=ab_ks,
            graded_relevances=test_graded,
        )

        diag_keys: List[str] = ["ndcg@10", "mrr@10"]
        sel_key = f"{selection_metric}@{metric_k}"
        if sel_key not in diag_keys:
            diag_keys.append(sel_key)
        fused_for_diag: Dict[str, Optional[Mapping[str, Sequence[Any]]]] = {
            "rrf_base": rrf_base_runs,
            "rrf_full": rrf_full_runs,
        }
        if lin_runs is not None:
            fused_for_diag["linear_fusion"] = lin_runs
        if cc_tmm_runs is not None:
            fused_for_diag["cc_tmm"] = cc_tmm_runs
        fusion_diagnostics = _compute_fusion_diagnostics(
            rrf_cfg["test_queries"],
            rrf_cfg["test_relevances"],
            fused_for_diag,
            diag_metrics=diag_keys,
            ks=ab_ks,
            retriever_names=rrf_cfg.get("retriever_names"),
            graded_relevances=test_graded,
        )

        rrf_ablation_out = {
            "best_params": ab["best_params"],
            "selection_metric": ab["selection_metric"],
            "best_dev_score": ab["best_dev_score"],
            "leave_one_prior_out": ab["leave_one_prior_out"],
            "linear_fusion_eval": lin_summary,
            "cc_tmm": cc_tmm_info,
            "fusion_diagnostics": fusion_diagnostics,
        }
        details["rrf_ablation"] = rrf_ablation_out

    return rows, details, chosen_baseline, rrf_ablation_out


def _build_synthetic_smoke_data(seed: int) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str], Dict[str, Dict[str, Dict[str, Any]]], Dict[str, Any], Dict[str, Any]]:
    """Build strictly synthetic fixture data for end-to-end pipeline verification ONLY."""
    rng = random.Random(seed)
    gold_by_uid: Dict[str, Dict[str, Any]] = {}
    cal_uids: List[str] = []
    test_uids: List[str] = []
    preds_t0: Dict[str, Dict[str, Any]] = {}
    preds_t1: Dict[str, Dict[str, Any]] = {}
    tier0_cal_signals: List[Dict[str, Any]] = []
    tier0_test_signals: List[Dict[str, Any]] = []
    cal_labels: List[int] = []
    t1_logits_cal: List[List[float]] = []
    t2_preds_cal: List[int] = []
    t1_logits_test: List[List[float]] = []
    t2_preds_test: List[int] = []
    y_test: List[int] = []

    n_cal, n_test = 63, 70
    for idx in range(n_cal + n_test):
        uid = f"syn_{idx:04d}"
        true_id = idx % len(CANONICAL_LABELS)
        status = "ok" if idx % 5 != 0 else ("boilerplate" if idx % 10 == 0 else "truncated")
        gold_by_uid[uid] = {
            "doc_uid": uid,
            "category": CANONICAL_ID2LABEL[true_id],
            "extraction_status": status,
            "lang": "zh" if idx % 2 == 0 else "en",
        }
        rule_bucket = true_id % 3
        rule_key = f"syn_rule_{rule_bucket}"
        # Make syn_rule_0 high precision so fitted Tier-0 priors visibly differentiate rules.
        base_rule_acc = 0.90 if rule_bucket == 0 else (0.58 if status == "ok" else 0.32)
        rule_ok = rng.random() < base_rule_acc
        rule_id = true_id if rule_ok else ((true_id + 1 + rng.randrange(len(CANONICAL_LABELS) - 1)) % len(CANONICAL_LABELS))
        preds_t0[uid] = {"pred": CANONICAL_ID2LABEL[rule_id]}
        sig = {
            "label": CANONICAL_ID2LABEL[rule_id],
            "rule_key": rule_key,
            "conflict": status != "ok" and idx % 4 == 0,
        }

        # Intentionally overconfident logits so temperature scaling yields T > 1.0 != 1.0.
        raw_logits = [-2.2 + rng.gauss(0.0, 0.5) for _ in range(len(CANONICAL_LABELS))]
        t1_ok = rng.random() < (0.80 if status == "ok" else 0.52)
        chosen = true_id if t1_ok else ((true_id + 1 + rng.randrange(len(CANONICAL_LABELS) - 1)) % len(CANONICAL_LABELS))
        raw_logits[chosen] += 5.4 if t1_ok else 4.2
        rounded_logits = [round(x, 5) for x in raw_logits]
        preds_t1[uid] = {"logits": rounded_logits}

        t2_ok = rng.random() < 0.92
        t2_id = true_id if t2_ok else ((true_id + 2) % len(CANONICAL_LABELS))

        if idx < n_cal:
            cal_uids.append(uid)
            cal_labels.append(true_id)
            t1_logits_cal.append(rounded_logits)
            t2_preds_cal.append(t2_id)
            tier0_cal_signals.append(sig)
        else:
            test_uids.append(uid)
            y_test.append(true_id)
            t1_logits_test.append(rounded_logits)
            t2_preds_test.append(t2_id)
            tier0_test_signals.append(sig)

    model_preds = {
        "00_rule_baseline_syn": preds_t0,
        "01_tier1_classifier_syn": preds_t1,
    }

    routing_bundle = {
        "labels": y_test,
        "t1_logits": t1_logits_test,
        "t2_preds": t2_preds_test,
        "tier0_signals": tier0_test_signals,
        "cal_labels": cal_labels,
        "cal_t1_logits": t1_logits_cal,
        "cal_t2_preds": t2_preds_cal,
        "tier0_cal_signals": tier0_cal_signals,
    }

    base_ts = 1_795_000_000_000.0
    docs = {
        f"sdoc_{i}": {
            "title": f"Synthetic Doc {i} Alpha" if i % 2 == 0 else f"合成文档 {i} 测试",
            "text": f"Synthetic abstract body token{i}",
            "url": f"https://synthetic.example.org/doc/{i}",
            "ts_ms": base_ts - i * 5.0 * 86_400_000.0,
        }
        for i in range(10)
    }
    queries = {
        f"sq_{i}": {
            "query": f"query_zh_{i}" if i % 2 == 0 else f"query_en_{i}",
            "relevant": [f"sdoc_{i}", f"sdoc_{(i + 1) % 10}"] if i in (0, 3) else [f"sdoc_{i}"],
            "is_cross_lingual": i % 2 == 0,
        }
        for i in range(8)
    }
    recency_priors = {
        qid: {
            did: pre.compute_temporal_decay_prior(docs[did]["ts_ms"], base_ts, half_life_days=30.0)
            for did in docs
        }
        for qid in queries
    }
    dev_qids = [f"sq_{i}" for i in range(4)]
    test_qids = [f"sq_{i}" for i in range(4, 8)]
    lex_run = {
        f"sq_{i}": [f"sdoc_{(i + 2) % 10}", f"sdoc_{i}", f"sdoc_{(i + 3) % 10}"]
        if i % 2 == 1
        else [f"sdoc_{(i + 4) % 10}", f"sdoc_{(i + 5) % 10}"]
        for i in range(8)
    }
    hyb_run = {
        f"sq_{i}": [f"sdoc_{i}", f"sdoc_{(i + 1) % 10}", f"sdoc_{(i + 2) % 10}"]
        for i in range(8)
    }
    qrels = {
        "docs": docs,
        "queries": queries,
        "runs": {
            "00_lexical_syn": lex_run,
            "01_hybrid_syn": hyb_run,
        },
        "rrf_ablation": {
            "dev_queries": {q: [lex_run[q], hyb_run[q]] for q in dev_qids},
            "dev_relevances": {q: queries[q]["relevant"] for q in dev_qids},
            "test_queries": {q: [lex_run[q], hyb_run[q]] for q in test_qids},
            "test_relevances": {q: queries[q]["relevant"] for q in test_qids},
            "weights": [0.4, 0.6],
            "dev_recency_priors": {q: recency_priors[q] for q in dev_qids},
            "test_recency_priors": {q: recency_priors[q] for q in test_qids},
            "k_grid": [60.0],
            "alpha_grid": [0.0],
            "beta_grid": [0.0],
            "gamma_grid": [0.0, 0.25],
            "retriever_names": ["00_lexical_syn", "01_hybrid_syn"],
            "linear_fusion": {
                "weights": [0.4, 0.6],
                "norm": "minmax",
                "comb_mode": "sum",
                "test_score_maps": {
                    q: [
                        {d: float(len(lex_run[q]) - r) for r, d in enumerate(lex_run[q])},
                        {d: float(len(hyb_run[q]) - r) for r, d in enumerate(hyb_run[q])},
                    ]
                    for q in test_qids
                },
            },
            "cc_tmm": {
                "retriever_names": ["00_lexical_syn", "01_hybrid_syn"],
                "weights": [0.4, 0.6],
                "theoretical_mins": [0.0, -1.0],
                "missing_policy": "zero",
                "score_range_note": (
                    "SYNTHETIC_SMOKE_ONLY: synthetic non-negative BM25-scale scores (>= 0.0) and "
                    "synthetic cosine-scale scores ([-1.0, 1.0]); NOT real SQLite FTS5 or embedding scores."
                ),
                "test_score_maps": {
                    q: [
                        {d: [3.5, 2.1, 0.8][r] for r, d in enumerate(lex_run[q])},
                        {d: [0.82, 0.35, -0.15][r] for r, d in enumerate(hyb_run[q])},
                    ]
                    for q in test_qids
                },
            },
        },
    }
    return gold_by_uid, cal_uids, test_uids, model_preds, routing_bundle, qrels


def _list_tier_candidates(predictions_dir: Path, tier_prefix: str) -> List[Path]:
    prefix_underscore = f"{tier_prefix}_"
    return sorted(
        p
        for p in predictions_dir.glob("*.jsonl")
        if p.is_file() and (p.stem == tier_prefix or p.stem.startswith(prefix_underscore))
    )


def _resolve_explicit_tier_path(predictions_dir: Path, explicit: str, flag_name: str) -> Path:
    raw = explicit.strip()
    cand = Path(raw)
    if cand.is_absolute():
        if cand.is_file():
            return cand
        raise ValueError(f"Explicit {flag_name} not found: {cand}")
    in_dir = predictions_dir / cand
    if in_dir.is_file():
        return in_dir
    if cand.parent != Path(".") and cand.is_file():
        return cand
    checked = f"{in_dir} and {cand}" if cand.parent != Path(".") else str(in_dir)
    raise ValueError(f"Explicit {flag_name} not found: {raw!r} (checked {checked})")


def _select_tier_path(
    predictions_dir: Path,
    tier_prefix: str,
    *,
    explicit: str = "",
    flag_name: Optional[str] = None,
    candidates: Optional[Sequence[Path]] = None,
) -> Optional[Path]:
    if explicit.strip():
        return _resolve_explicit_tier_path(predictions_dir, explicit, flag_name or f"--{tier_prefix}-file")
    found = list(candidates) if candidates is not None else _list_tier_candidates(predictions_dir, tier_prefix)
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    names = ", ".join(p.name for p in found)
    hint = f" Pass {flag_name} to disambiguate." if flag_name else ""
    raise ValueError(
        f"Ambiguous {tier_prefix} prediction files in {predictions_dir}: [{names}]. "
        f"Refusing to guess.{hint}"
    )


def _load_routing_bundle(
    predictions_dir: Path,
    test_uids: Sequence[str],
    gold_by_uid: Dict[str, Dict[str, Any]],
    *,
    cal_uids: Sequence[str] = (),
    tier1_file: str = "",
    tier2_file: str = "",
) -> Optional[Dict[str, Any]]:
    t1_req = (tier1_file or "").strip()
    t2_req = (tier2_file or "").strip()
    explicit_mode = bool(t1_req or t2_req)

    t1_candidates = [] if t1_req else _list_tier_candidates(predictions_dir, "tier1")
    t2_candidates = [] if t2_req else _list_tier_candidates(predictions_dir, "tier2")

    if not explicit_mode and not (t1_candidates and t2_candidates):
        return None

    t1_path = _select_tier_path(
        predictions_dir,
        "tier1",
        explicit=t1_req,
        flag_name="--tier1-file",
        candidates=t1_candidates,
    )
    t2_path = _select_tier_path(
        predictions_dir,
        "tier2",
        explicit=t2_req,
        flag_name="--tier2-file",
        candidates=t2_candidates,
    )
    if t1_path is None or t2_path is None:
        if explicit_mode:
            missing_parts = []
            if t1_path is None:
                missing_parts.append(
                    f"tier1 (candidates in {predictions_dir}: {[p.name for p in t1_candidates]})"
                )
            if t2_path is None:
                missing_parts.append(
                    f"tier2 (candidates in {predictions_dir}: {[p.name for p in t2_candidates]})"
                )
            raise ValueError(
                "Explicit routing file flag provided, but matching file missing for: "
                + "; ".join(missing_parts)
            )
        return None

    t0_path = _select_tier_path(predictions_dir, "tier0")
    t1_map = {str(r["doc_uid"]): r for r in _read_jsonl(t1_path)}
    t2_map = {str(r["doc_uid"]): r for r in _read_jsonl(t2_path)}
    missing_t1 = [u for u in test_uids if u not in t1_map]
    missing_t2 = [u for u in test_uids if u not in t2_map]
    if missing_t1 or missing_t2:
        if explicit_mode:
            raise ValueError(
                f"Incomplete routing predictions for test split: "
                f"{t1_path.name} missing {len(missing_t1)}, {t2_path.name} missing {len(missing_t2)}"
            )
        return None

    labels = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]
    t1_logits: List[List[float]] = []
    for u in test_uids:
        raw_lg = t1_map[u].get("logits")
        if raw_lg is None:
            raise ValueError(f"Tier-1 routing file {t1_path.name} missing 'logits' for doc_uid={u!r}")
        t1_logits.append([float(x) for x in raw_lg])
    t2_preds = [
        _label_to_id(t2_map[u].get("pred") if t2_map[u].get("pred") is not None else t2_map[u].get("label"))
        for u in test_uids
    ]
    t0_map: Dict[str, Dict[str, Any]] = {}
    tier0_signals = None
    if t0_path is not None and t0_path.is_file():
        t0_map = {str(r["doc_uid"]): r for r in _read_jsonl(t0_path)}
        tier0_signals = [t0_map.get(u, {}).get("tier0_signal") for u in test_uids]

    bundle: Dict[str, Any] = {
        "labels": labels,
        "t1_logits": t1_logits,
        "t2_preds": t2_preds,
        "tier0_signals": tier0_signals,
        "tier1_model": t1_path.stem,
        "source_files": {
            "tier0": t0_path.name if t0_path is not None else None,
            "tier1": t1_path.name,
            "tier2": t2_path.name,
        },
        "source_paths": {
            "tier0": str(t0_path) if t0_path is not None else None,
            "tier1": str(t1_path),
            "tier2": str(t2_path),
        },
    }

    if cal_uids and all(u in t1_map and t1_map[u].get("logits") is not None and u in t2_map for u in cal_uids):
        bundle["cal_labels"] = [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids]
        bundle["cal_t1_logits"] = [[float(x) for x in t1_map[u]["logits"]] for u in cal_uids]
        bundle["cal_t2_preds"] = [
            _label_to_id(t2_map[u].get("pred") if t2_map[u].get("pred") is not None else t2_map[u].get("label"))
            for u in cal_uids
        ]
    if cal_uids and t0_map and all(u in t0_map for u in cal_uids):
        bundle.setdefault("cal_labels", [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids])
        bundle["tier0_cal_signals"] = [t0_map[u].get("tier0_signal") for u in cal_uids]
    return bundle


def run_experiments(args: argparse.Namespace) -> Dict[str, Any]:
    t0 = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    out_dir = Path(args.out_dir)
    tables_dir = out_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)

    if args.smoke_synthetic and (args.gold or args.splits or args.predictions_dir or args.tier1_file or args.tier2_file):
        raise ValueError("Do not mix --smoke-synthetic with --gold/--splits.")
    if not args.smoke_synthetic and not (args.gold and args.splits):
        raise ValueError("Provide either --smoke-synthetic OR both --gold and --splits.")
    if (args.tier1_file or args.tier2_file) and not args.predictions_dir:
        raise ValueError("--tier1-file and --tier2-file require --predictions-dir.")

    data_regime = SMOKE_STAMP if args.smoke_synthetic else FROZEN_STAMP
    smoke_only = data_regime == SMOKE_STAMP
    inputs_sha256: Dict[str, str] = {}
    n_resamples = int(args.n_resamples) if args.n_resamples is not None else (400 if smoke_only else 2000)

    gold_by_uid: Dict[str, Dict[str, Any]]
    cal_uids: List[str]
    test_uids: List[str]
    model_preds: Dict[str, Dict[str, Dict[str, Any]]] = {}
    routing_bundle: Optional[Dict[str, Any]] = None
    qrels_payload: Optional[Dict[str, Any]] = None

    if smoke_only:
        gold_by_uid, cal_uids, test_uids, model_preds, routing_bundle, qrels_payload = _build_synthetic_smoke_data(args.seed)
    else:
        gold_path = Path(args.gold)
        splits_path = Path(args.splits)
        inputs_sha256[str(gold_path)] = _sha256_file(gold_path)
        inputs_sha256[str(splits_path)] = _sha256_file(splits_path)

        gold_by_uid = {str(r["doc_uid"]): r for r in _read_jsonl(gold_path)}
        splits_obj = json.loads(splits_path.read_text(encoding="utf-8-sig"))
        if not isinstance(splits_obj, dict):
            raise ValueError(f"Splits file {splits_path} must contain a JSON object.")
        audit_present = "leakage_audit" in splits_obj and splits_obj["leakage_audit"] is not None
        cert_present = "leakage_certificate" in splits_obj and splits_obj["leakage_certificate"] is not None
        if audit_present:
            audit_obj = splits_obj["leakage_audit"]
            if not isinstance(audit_obj, dict) or audit_obj.get("all_checks_passed") is not True:
                raise ValueError(f"splits.json failed leakage_audit check: {audit_obj}")
        if cert_present:
            cert_obj = splits_obj["leakage_certificate"]
            if not isinstance(cert_obj, dict):
                raise ValueError(f"splits.json failed leakage_certificate check: {cert_obj}")
            if "passed" in cert_obj:
                cert_passed = cert_obj.get("passed") is True
            elif "all_checks_passed" in cert_obj:
                cert_passed = cert_obj.get("all_checks_passed") is True
            else:
                cert_passed = False
            if not cert_passed:
                raise ValueError(f"splits.json failed leakage_certificate check: {cert_obj}")
        expected_gold_sha = splits_obj.get("gold_sha256")
        if expected_gold_sha and str(expected_gold_sha).lower() != inputs_sha256[str(gold_path)].lower():
            raise ValueError(
                f"gold_sha256 mismatch: splits.json expects {expected_gold_sha}, got {inputs_sha256[str(gold_path)]}"
            )
        cal_uids = [str(u) for u in splits_obj["splits"]["cal"]]
        test_uids = [str(u) for u in splits_obj["splits"]["test"]]
        if len(cal_uids) != len(set(cal_uids)):
            raise ValueError("cal split contains duplicate doc_uid entries.")
        if len(test_uids) != len(set(test_uids)):
            raise ValueError("test split contains duplicate doc_uid entries.")
        if not set(cal_uids).isdisjoint(test_uids):
            overlap_sample = ", ".join(sorted(set(cal_uids) & set(test_uids))[:5])
            raise ValueError(f"cal and test splits must be disjoint; overlapping doc_uid(s): {overlap_sample}")
        if not audit_present and not cert_present:
            raise ValueError(
                "splits.json must contain a valid leakage certificate "
                "('leakage_audit' with all_checks_passed=True or 'leakage_certificate' with passed=True)."
            )

        if args.predictions_dir:
            pred_dir = Path(args.predictions_dir)
            if not pred_dir.is_dir():
                raise ValueError(f"--predictions-dir not found or not a directory: {pred_dir}")
            harness_prov_path = pred_dir / "harness_provenance.json"
            if harness_prov_path.is_file():
                inputs_sha256[str(harness_prov_path)] = _sha256_file(harness_prov_path)
                try:
                    harness_prov = json.loads(harness_prov_path.read_text(encoding="utf-8-sig"))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON in {harness_prov_path}: {exc}") from exc
                if not isinstance(harness_prov, dict):
                    raise ValueError(f"Expected JSON object in {harness_prov_path}")
                if (
                    harness_prov.get("smoke_only") is True
                    or harness_prov.get("data_regime") == SMOKE_STAMP
                ):
                    data_regime = SMOKE_STAMP
                    smoke_only = True
            pred_paths_by_stem: Dict[str, Path] = {}
            for pf_path in sorted(pred_dir.glob("*.jsonl")):
                inputs_sha256[str(pf_path)] = _sha256_file(pf_path)
                pred_paths_by_stem[pf_path.stem] = pf_path
                model_preds[pf_path.stem] = {str(r["doc_uid"]): r for r in _read_jsonl(pf_path)}
            routing_bundle = _load_routing_bundle(
                pred_dir,
                test_uids,
                gold_by_uid,
                cal_uids=cal_uids,
                tier1_file=args.tier1_file,
                tier2_file=args.tier2_file,
            )
            if routing_bundle is not None:
                for src_path_str in routing_bundle.get("source_paths", {}).values():
                    if not src_path_str:
                        continue
                    sp = Path(src_path_str)
                    if sp.stem in pred_paths_by_stem and pred_paths_by_stem[sp.stem].resolve() != sp.resolve():
                        raise ValueError(
                            f"Model name collision for {sp.stem!r}: {pred_paths_by_stem[sp.stem]} vs {sp}"
                        )
                    if str(sp) not in inputs_sha256:
                        inputs_sha256[str(sp)] = _sha256_file(sp)
                    if sp.stem not in model_preds:
                        pred_paths_by_stem[sp.stem] = sp
                        model_preds[sp.stem] = {str(r["doc_uid"]): r for r in _read_jsonl(sp)}

        if args.qrels:
            qrels_path = Path(args.qrels)
            inputs_sha256[str(qrels_path)] = _sha256_file(qrels_path)
            qrels_payload = json.loads(qrels_path.read_text(encoding="utf-8-sig"))

    if len(cal_uids) != len(set(cal_uids)):
        raise ValueError("cal split contains duplicate doc_uid entries.")
    if len(test_uids) != len(set(test_uids)):
        raise ValueError("test split contains duplicate doc_uid entries.")
    if not set(cal_uids).isdisjoint(test_uids):
        overlap_sample = ", ".join(sorted(set(cal_uids) & set(test_uids))[:5])
        raise ValueError(f"cal and test splits must be disjoint; overlapping doc_uid(s): {overlap_sample}")

    results: Dict[str, Any] = {
        "data_regime": data_regime,
        "smoke_only": smoke_only,
        "seed": int(args.seed),
        "n_resamples": n_resamples,
        "warning": (
            "SYNTHETIC_SMOKE_ONLY: generated strictly from synthetic smoke data; NEVER cite as real results."
            if smoke_only
            else "Evaluated on supplied frozen inputs; verify leakage_audit certificate before publication."
        ),
        "tables": {},
        "figures": {},
    }

    emitted_artifacts: List[Path] = []
    chosen_baseline_model: Optional[str] = None
    chosen_baseline_engine: Optional[str] = None
    primary_cal_model: Optional[str] = None
    fitted_t1_used: Optional[float] = None
    routing_source_files: Optional[Dict[str, Optional[str]]] = None

    if model_preds:
        cls_rows, cls_details, slice_rows, chosen_baseline_model = _evaluate_classification(
            gold_by_uid=gold_by_uid,
            cal_uids=cal_uids,
            test_uids=test_uids,
            model_preds=model_preds,
            baseline_model=args.baseline_model,
            seed=int(args.seed),
            n_resamples=n_resamples,
        )
        cls_cols = [
            "model", "n_test", "accuracy", "accuracy_ci_low", "accuracy_ci_high",
            "macro_f1", "macro_f1_ci_low", "macro_f1_ci_high", "temperature_t",
            "nll", "brier", "ece", "adaptive_ece", "mce", "aurc", "excess_aurc",
            "mcnemar_vs_baseline", "p_raw", "p_holm", "q_bh", "sig",
        ]
        cls_csv = tables_dir / "classification.csv"
        cls_tex = tables_dir / "classification.tex"
        _write_csv(cls_csv, cls_cols, cls_rows, data_regime)
        _write_booktabs_tex(
            cls_tex,
            caption="7-Category Classification & Calibration Metrics (95% Bootstrap CIs, Holm-Adjusted McNemar Significance)",
            label="tab:classification",
            col_spec="l c c c c c c c",
            headers=["Model", "Macro-F1 [95% CI]", "Accuracy", "T", "ECE", "Brier", "AURC", "p_Holm"],
            rows=[
                [
                    _latex_escape(r["model"]),
                    _fmt_ci(r["macro_f1"], r["macro_f1_ci_low"], r["macro_f1_ci_high"]) + r["sig"],
                    _fmt_float(r["accuracy"]),
                    _fmt_float(r["temperature_t"], 3),
                    _fmt_float(r["ece"]),
                    _fmt_float(r["brier"]),
                    _fmt_float(r["aurc"]),
                    _fmt_float(r["p_holm"], 4),
                ]
                for r in cls_rows
            ],
            data_regime=data_regime,
            note=(
                f"Significance vs. baseline {chosen_baseline_model} via exact McNemar test with "
                "Holm-Bonferroni (and BH q-values in CSV/JSON) correction (* p<0.05, ** p<0.01, *** p<0.001)."
            ),
        )
        emitted_artifacts.extend([cls_csv, cls_tex])
        results["classification"] = {
            "baseline_model_used": chosen_baseline_model,
            "summary": cls_rows,
            "details": cls_details,
            "extraction_slices": slice_rows,
        }
        results["tables"]["classification_csv"] = str(cls_csv)
        results["tables"]["classification_tex"] = str(cls_tex)

        if slice_rows:
            sl_csv = tables_dir / "extraction_slices.csv"
            sl_tex = tables_dir / "extraction_slices.tex"
            _write_csv(sl_csv, ["slice", "model", "n_items", "accuracy", "macro_f1"], slice_rows, data_regime)
            _write_booktabs_tex(
                sl_tex,
                caption="Extraction-Status Slice Breakdown (ok vs. Degraded Captures)",
                label="tab:extraction_slices",
                col_spec="l l r c c",
                headers=["Slice", "Model", "N", "Accuracy", "Macro-F1"],
                rows=[
                    [
                        _latex_escape(r["slice"]),
                        _latex_escape(r["model"]),
                        str(r["n_items"]),
                        _fmt_float(r["accuracy"]),
                        _fmt_float(r["macro_f1"]),
                    ]
                    for r in slice_rows
                ],
                data_regime=data_regime,
            )
            emitted_artifacts.extend([sl_csv, sl_tex])

        # Multi-calibrator benchmark, stratified calibration, and reliability bins.
        cal_rows, cal_details, strat_rows, rel_payload = _evaluate_calibrators(
            gold_by_uid=gold_by_uid,
            cal_uids=cal_uids,
            test_uids=test_uids,
            model_preds=model_preds,
            n_bins=15,
        )
        primary_cal_model = cal_details.get("primary_model")
        if cal_rows:
            cal_cols = [
                "model", "calibrator", "status", "skip_reason", "n_cal", "n_test",
                "nll", "brier", "ece", "ace_top1", "classwise_ece_sce", "debiased_ece_l2",
                "mce", "aurc", "excess_aurc", "val_nll_before", "val_nll_after",
                "converged", "iterations",
            ]
            cal_csv = tables_dir / "calibrators.csv"
            cal_tex = tables_dir / "calibrators.tex"
            _write_csv(cal_csv, cal_cols, cal_rows, data_regime)
            _write_booktabs_tex(
                cal_tex,
                caption="Post-Hoc Multi-Calibrator Benchmark (Strict Calibration-Split Fitting)",
                label="tab:calibrators",
                col_spec="l l c c c c c c c c",
                headers=["Model", "Calibrator", "NLL", "Brier", "ECE", "ACE_top1", "SCE", "Deb. L2", "AURC", "Conv."],
                rows=[
                    [
                        _latex_escape(r["model"]),
                        _latex_escape(r["calibrator"]),
                        _fmt_float(r["nll"]),
                        _fmt_float(r["brier"]),
                        _fmt_float(r["ece"]),
                        _fmt_float(r["ace_top1"]),
                        _fmt_float(r["classwise_ece_sce"]),
                        _fmt_float(r["debiased_ece_l2"]),
                        _fmt_float(r["aurc"]),
                        _fmt_bool(r["converged"]),
                    ]
                    for r in cal_rows
                ],
                data_regime=data_regime,
                note="SCE = Classwise Static Calibration Error; Deb. L2 = Debiased-ECE-L2 (Kumar et al., 2019). Skipped entries denote missing logits/cal split (--).",
            )
            emitted_artifacts.extend([cal_csv, cal_tex])
            results["calibrators"] = {"summary": cal_rows, "details": cal_details}
            results["tables"]["calibrators_csv"] = str(cal_csv)
            results["tables"]["calibrators_tex"] = str(cal_tex)

        if strat_rows:
            st_cols = [
                "model", "calibrator", "stratum_type", "stratum", "n",
                "nll", "brier", "ece", "adaptive_ece", "classwise_ece",
                "mce", "aurc", "excess_aurc",
            ]
            st_csv = tables_dir / "stratified_calibration.csv"
            st_tex = tables_dir / "stratified_calibration.tex"
            _write_csv(st_csv, st_cols, strat_rows, data_regime)
            _write_booktabs_tex(
                st_tex,
                caption="Stratified Calibration Report by Language and Extraction Status",
                label="tab:stratified_calibration",
                col_spec="l l l r c c c c c",
                headers=["Calibrator", "Type", "Stratum", "N", "NLL", "Brier", "ECE", "SCE", "AURC"],
                rows=[
                    [
                        _latex_escape(r["calibrator"]),
                        _latex_escape(r["stratum_type"]),
                        _latex_escape(r["stratum"]),
                        str(r["n"]),
                        _fmt_float(r["nll"]),
                        _fmt_float(r["brier"]),
                        _fmt_float(r["ece"]),
                        _fmt_float(r["classwise_ece"]),
                        _fmt_float(r["aurc"]),
                    ]
                    for r in strat_rows
                ],
                data_regime=data_regime,
                note=f"Evaluated on model {primary_cal_model} with 15 equal-width bins; missing stratum labels excluded.",
            )
            emitted_artifacts.extend([st_csv, st_tex])
            results["stratified_calibration"] = {"model": primary_cal_model, "summary": strat_rows}
            results["tables"]["stratified_calibration_csv"] = str(st_csv)
            results["tables"]["stratified_calibration_tex"] = str(st_tex)

        if rel_payload is not None:
            results["reliability_bins"] = rel_payload

        # CRC & LTT finite-sample risk control + risk-coverage curves.
        if primary_cal_model is not None and len(cal_uids) > 0:
            p_map = model_preds[primary_cal_model]
            cal_ok_for_rc = (
                all(u in p_map and p_map[u].get("logits") is not None for u in cal_uids)
                and all(p_map[u].get("logits") is not None for u in test_uids)
            ) or (
                all(u in p_map and p_map[u].get("probs") is not None for u in cal_uids)
                and all(p_map[u].get("probs") is not None for u in test_uids)
            )
            if cal_ok_for_rc:
                t_primary = cls_details.get(primary_cal_model, {}).get("temperature_t")
                rc_rows, rc_details, rc_curves = _evaluate_risk_control(
                    gold_by_uid=gold_by_uid,
                    cal_uids=cal_uids,
                    test_uids=test_uids,
                    model_preds=model_preds,
                    primary_model=primary_cal_model,
                    temperature_t=t_primary,
                    alphas=DEFAULT_RISK_ALPHAS,
                    delta=DEFAULT_LTT_DELTA,
                )
                rc_cols = [
                    "model", "score_name", "method", "target_alpha", "delta",
                    "feasible", "threshold", "threshold_display", "n_cal",
                    "cal_n_accepted", "cal_coverage", "cal_marginal_risk",
                    "cal_upper_bound", "cal_conditional_risk", "n_test",
                    "test_n_accepted", "test_coverage", "test_marginal_risk",
                    "test_conditional_risk", "n_min", "n_tested",
                ]
                rc_csv = tables_dir / "risk_control.csv"
                rc_tex = tables_dir / "risk_control.tex"
                _write_csv(rc_csv, rc_cols, rc_rows, data_regime)
                _write_booktabs_tex(
                    rc_tex,
                    caption="Conformal Risk Control (CRC) & Learn-Then-Test (LTT) Thresholds",
                    label="tab:risk_control",
                    col_spec="l c c c c c c c",
                    headers=["Method", "Alpha", "Feas.", "Tau", "Cal Cov", "Test Cov", "Test Marg.", "Test Cond."],
                    rows=[
                        [
                            _latex_escape("CRC" if "crc" in r["method"] else "LTT"),
                            _fmt_float(r["target_alpha"], 2),
                            _fmt_bool(r["feasible"]),
                            _latex_escape(r["threshold_display"]),
                            _fmt_float(r["cal_coverage"], 3),
                            _fmt_float(r["test_coverage"], 3),
                            _fmt_float(r["test_marginal_risk"], 3),
                            _fmt_float(r["test_conditional_risk"], 3),
                        ]
                        for r in rc_rows
                    ],
                    data_regime=data_regime,
                    note=(
                        f"Fit strictly on cal (n={len(cal_uids)}) with score={rc_details['score_name']} and LTT delta={DEFAULT_LTT_DELTA}. "
                        "CRC controls monotone marginal abstention risk; LTT controls conditional risk (note mild coupling if T is fit on cal and order-statistic grid scanning in LTT). "
                        "Requires exchangeability between cal and test splits; NOT guaranteed under shift."
                    ),
                )
                emitted_artifacts.extend([rc_csv, rc_tex])
                results["risk_control"] = {"summary": rc_rows, "details": rc_details}
                results["risk_coverage_curves"] = rc_curves
                results["tables"]["risk_control_csv"] = str(rc_csv)
                results["tables"]["risk_control_tex"] = str(rc_tex)

    if routing_bundle is not None:
        fitted_t1 = 1.0
        source_model: Optional[str] = None
        routing_source_files = routing_bundle.get("source_files")
        cls_details_map = results.get("classification", {}).get("details", {})
        if isinstance(cls_details_map, dict) and cls_details_map:
            source_model = _select_primary_tier1_model(
                list(cls_details_map.keys()),
                cls_details_map,
                preferred_model=routing_bundle.get("tier1_model"),
            )
            if source_model is not None and cls_details_map[source_model].get("temperature_t") is not None:
                fitted_t1 = float(cls_details_map[source_model]["temperature_t"])
        rt_rows, rt_details, pareto_rows, pareto_payload = _evaluate_routing(
            routing_bundle,
            seed=int(args.seed),
            temperature_t1=fitted_t1,
            source_model=source_model,
            smoke_mode=smoke_only,
        )
        rt_details["routing_source_files"] = routing_source_files
        fitted_t1_used = float(rt_details["temperature_t1_used"])
        rt_csv = tables_dir / "routing_policies.csv"
        rt_tex = tables_dir / "routing_policies.tex"
        _write_csv(rt_csv, ["policy", "accuracy", "macro_f1", "mean_latency_ms", "t2_frac", "abstain_frac"], rt_rows, data_regime)
        _write_booktabs_tex(
            rt_tex,
            caption="Adaptive Routing Policies vs. Single-Tier & Random Baselines (Operating Budget = 0.20)",
            label="tab:routing",
            col_spec="l c c c c c",
            headers=["Policy", "Macro-F1", "Accuracy", "Mean ms", "T2 Frac", "Abstain"],
            rows=[
                [
                    _latex_escape(r["policy"]),
                    _fmt_float(r["macro_f1"]),
                    _fmt_float(r["accuracy"]),
                    _fmt_float(r["mean_latency_ms"], 2),
                    _fmt_float(r["t2_frac"], 3),
                    _fmt_float(r["abstain_frac"], 3),
                ]
                for r in rt_rows
            ],
            data_regime=data_regime,
            note=f"Temperature T1={fitted_t1_used:.4f} (source: {source_model or 'default'}); Tier-0 priors source: {rt_details['tier0_priors_source']}.",
        )

        rp_cols = [
            "policy", "target_budget", "accuracy", "macro_f1", "mean_latency_ms",
            "t0_rate", "t1_rate", "t2_rate", "abstain_rate",
            "on_policy_frontier", "on_global_frontier", "policy_hypervolume",
            "global_hypervolume", "random_f1_q25", "random_f1_q75",
        ]
        rp_csv = tables_dir / "routing_pareto.csv"
        rp_tex = tables_dir / "routing_pareto.tex"
        _write_csv(rp_csv, rp_cols, pareto_rows, data_regime)
        # Compact summary table per policy for LaTeX (hypervolume + best Macro-F1 @ budget<=0.20 and 0.50).
        hv_summary_rows: List[Sequence[str]] = []
        pol_names = sorted(pareto_payload["hypervolume_by_policy"].keys())
        for pol in pol_names:
            curve = pareto_payload["curves_by_policy"].get(pol, [])
            b20 = next((p for p in curve if abs(float(p["target_budget"]) - 0.2) < 1e-6), None)
            b50 = next((p for p in curve if abs(float(p["target_budget"]) - 0.5) < 1e-6), None)
            hv_summary_rows.append(
                [
                    _latex_escape(pol),
                    _fmt_float(b20["macro_f1"] if b20 else None),
                    _fmt_float(b50["macro_f1"] if b50 else None),
                    _fmt_float(pareto_payload["hypervolume_by_policy"].get(pol), 4),
                    _fmt_float(pareto_payload["global_hypervolume"], 4),
                ]
            )
        if pareto_payload.get("cascade_router_gain") is not None:
            ginfo = pareto_payload["cascade_router_gain"]
            gcurve = ginfo["curve"]
            gb20 = next((p for p in gcurve if abs(float(p["target_budget"]) - 0.2) < 1e-6), None)
            gb50 = next((p for p in gcurve if abs(float(p["target_budget"]) - 0.5) < 1e-6), None)
            hv_summary_rows.append(
                [
                    _latex_escape("cascade_router_gain"),
                    _fmt_float(gb20["macro_f1"] if gb20 else None),
                    _fmt_float(gb50["macro_f1"] if gb50 else None),
                    _fmt_float(ginfo.get("hypervolume"), 4),
                    _fmt_float(pareto_payload["global_hypervolume"], 4),
                ]
            )
        _write_booktabs_tex(
            rp_tex,
            caption="Budget-Sweep Routing Pareto Summary & 2D Hypervolume",
            label="tab:routing_pareto",
            col_spec="l c c c c",
            headers=["Policy", "F1 @ b=0.20", "F1 @ b=0.50", "Policy HV", "Global HV"],
            rows=hv_summary_rows,
            data_regime=data_regime,
            note=f"Reference point (latency_ms, macro_f1) = ({pareto_payload['ref_point'][0]:.2f}, {pareto_payload['ref_point'][1]:.2f}); full sweep curve in routing_pareto.csv.",
        )

        emitted_artifacts.extend([rt_csv, rt_tex, rp_csv, rp_tex])
        results["routing"] = {"summary": rt_rows, "details": rt_details}
        results["routing_pareto"] = pareto_payload
        results["tables"]["routing_csv"] = str(rt_csv)
        results["tables"]["routing_tex"] = str(rt_tex)
        results["tables"]["routing_pareto_csv"] = str(rp_csv)
        results["tables"]["routing_pareto_tex"] = str(rp_tex)

    if qrels_payload is not None:
        ret_rows, ret_details, chosen_baseline_engine, rrf_ablation_out = _evaluate_retrieval(
            qrels_payload,
            baseline_engine=args.baseline_engine,
            seed=int(args.seed),
            n_resamples=n_resamples,
        )
        ret_cols = [
            "engine", "n_queries", "recall_at_5", "recall_at_5_ci_low", "recall_at_5_ci_high",
            "hit_at_5", "recall_at_10", "hit_at_10", "mrr_at_10", "mrr_at_10_ci_low",
            "mrr_at_10_ci_high", "ndcg_at_10", "ndcg_at_10_ci_low", "ndcg_at_10_ci_high",
            "cross_lingual_recall_at_5", "vs_baseline", "p_raw", "p_holm", "q_bh",
            "p_raw_r5_wilcox", "p_raw_mrr10_wilcox", "p_holm_mrr10_wilcox", "q_bh_mrr10_wilcox",
            "p_raw_ndcg10_wilcox", "p_holm_ndcg10_wilcox", "q_bh_ndcg10_wilcox", "sig",
        ]
        ret_csv = tables_dir / "retrieval.csv"
        ret_tex = tables_dir / "retrieval.tex"
        _write_csv(ret_csv, ret_cols, ret_rows, data_regime)
        _write_booktabs_tex(
            ret_tex,
            caption="Retrieval Evaluation (True Recall@k, MRR@10, nDCG@10, Holm & BH Adjusted Tests)",
            label="tab:retrieval",
            col_spec="l c c c c c c c",
            headers=["Engine", "Recall@5 [95% CI]", "Hit@5", "MRR@10", "nDCG@10", "X-Ling R@5", "p_Holm(R@5)", "p_Holm(nDCG)"],
            rows=[
                [
                    _latex_escape(r["engine"]),
                    _fmt_ci(r["recall_at_5"], r["recall_at_5_ci_low"], r["recall_at_5_ci_high"]) + r["sig"],
                    _fmt_float(r["hit_at_5"]),
                    _fmt_float(r["mrr_at_10"]),
                    _fmt_float(r["ndcg_at_10"]),
                    _fmt_float(r["cross_lingual_recall_at_5"]),
                    _fmt_float(r["p_holm"], 4),
                    _fmt_float(r["p_holm_ndcg10_wilcox"], 4),
                ]
                for r in ret_rows
            ],
            data_regime=data_regime,
            note=(
                f"Baseline engine: {chosen_baseline_engine}. Recall@5 uses paired permutation test; MRR@10 and nDCG@10 use "
                "Wilcoxon signed-rank + paired bootstrap delta CIs. Both Holm-Bonferroni p_Holm and Benjamini-Hochberg q_BH reported in CSV/JSON."
            ),
        )
        emitted_artifacts.extend([ret_csv, ret_tex])
        results["retrieval"] = {
            "baseline_engine_used": chosen_baseline_engine,
            "summary": ret_rows,
            "details": ret_details,
        }
        results["tables"]["retrieval_csv"] = str(ret_csv)
        results["tables"]["retrieval_tex"] = str(ret_tex)

        if rrf_ablation_out is not None:
            lopo_rows = []
            for cfg_name, info in rrf_ablation_out["leave_one_prior_out"].items():
                by10 = info["eval"]["by_k"][10]
                by5 = info["eval"]["by_k"][5]
                lopo_rows.append(
                    {
                        "config": cfg_name,
                        "k": info["k"],
                        "alpha": info["alpha"],
                        "beta": info["beta"],
                        "gamma": info["gamma"],
                        "recall_at_5": _fmt_round(by5["recall@5"], 4),
                        "mrr_at_10": _fmt_round(by10["mrr@10"], 4),
                        "ndcg_at_10": _fmt_round(by10["ndcg@10"], 4),
                    }
                )
            if rrf_ablation_out.get("linear_fusion_eval") is not None:
                l_ev = rrf_ablation_out["linear_fusion_eval"]
                lopo_rows.append(
                    {
                        "config": "linear_fusion_baseline",
                        "k": None,
                        "alpha": None,
                        "beta": None,
                        "gamma": None,
                        "recall_at_5": _fmt_round(l_ev["by_k"][5]["recall@5"], 4),
                        "mrr_at_10": _fmt_round(l_ev["by_k"][10]["mrr@10"], 4),
                        "ndcg_at_10": _fmt_round(l_ev["by_k"][10]["ndcg@10"], 4),
                    }
                )
            cc_info = rrf_ablation_out.get("cc_tmm")
            if isinstance(cc_info, dict) and cc_info.get("eval") is not None:
                c_ev = cc_info["eval"]
                lopo_rows.append(
                    {
                        "config": "cc_tmm_fusion",
                        "k": None,
                        "alpha": None,
                        "beta": None,
                        "gamma": None,
                        "recall_at_5": _fmt_round(c_ev["by_k"][5]["recall@5"], 4),
                        "mrr_at_10": _fmt_round(c_ev["by_k"][10]["mrr@10"], 4),
                        "ndcg_at_10": _fmt_round(c_ev["by_k"][10]["ndcg@10"], 4),
                    }
                )
            rrf_csv = tables_dir / "rrf_ablation.csv"
            rrf_tex = tables_dir / "rrf_ablation.tex"
            _write_csv(rrf_csv, ["config", "k", "alpha", "beta", "gamma", "recall_at_5", "mrr_at_10", "ndcg_at_10"], lopo_rows, data_regime)
            _write_booktabs_tex(
                rrf_tex,
                caption="Weighted-RRF Leave-One-Prior-Out Ablation & Linear Fusion Baseline",
                label="tab:rrf_ablation",
                col_spec="l c c c c c c c",
                headers=["Config", "k", "Alpha", "Beta", "Gamma", "R@5", "MRR@10", "nDCG@10"],
                rows=[
                    [
                        _latex_escape(r["config"]),
                        _fmt_float(r["k"], 1),
                        _fmt_float(r["alpha"], 2),
                        _fmt_float(r["beta"], 2),
                        _fmt_float(r["gamma"], 2),
                        _fmt_float(r["recall_at_5"]),
                        _fmt_float(r["mrr_at_10"]),
                        _fmt_float(r["ndcg_at_10"]),
                    ]
                    for r in lopo_rows
                ],
                data_regime=data_regime,
            )
            emitted_artifacts.extend([rrf_csv, rrf_tex])
            results["tables"]["rrf_ablation_csv"] = str(rrf_csv)
            results["tables"]["rrf_ablation_tex"] = str(rrf_tex)

    emit_figs = bool(args.emit_figures) or (smoke_only and not bool(args.no_figures))
    if emit_figs:
        figs_dir = out_dir / "figures"
        fig_paths = pf.generate_figures(results, figs_dir)
        emitted_artifacts.extend(fig_paths)
        results["figures"] = {p.name: str(p) for p in fig_paths}

    results_path = out_dir / "results.json"
    _write_json(results_path, results)
    emitted_artifacts.append(results_path)

    git_meta = _git_provenance()
    wall_sec = round(time.perf_counter() - t0, 4)
    provenance = {
        "data_regime": data_regime,
        "smoke_only": smoke_only,
        "banner": results["warning"],
        "started_at_utc": started_at,
        "wall_clock_sec": wall_sec,
        "seed": int(args.seed),
        "n_resamples": n_resamples,
        "baseline_model": chosen_baseline_model,
        "baseline_engine": chosen_baseline_engine,
        "primary_calibration_model": primary_cal_model,
        "temperature_t1_used": fitted_t1_used,
        "routing_source_files": routing_source_files,
        "git_sha": git_meta["git_sha"],
        "git_dirty": git_meta["git_dirty"],
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "numpy_version": _numpy_version(),
        "os": platform.platform(),
        "cpu": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "inputs_sha256": inputs_sha256,
        "artifacts_sha256": {str(p.relative_to(out_dir)).replace("\\", "/"): _sha256_file(p) for p in emitted_artifacts},
    }
    _write_json(out_dir / "provenance.json", provenance)
    print(f"[{data_regime}] Wrote {len(emitted_artifacts)} artifacts + provenance.json to {out_dir} ({wall_sec:.2f}s)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run reproducible Information Diet Manager paper experiments")
    parser.add_argument("--gold", default="", help="Frozen gold.jsonl path")
    parser.add_argument("--splits", default="", help="Zero-leakage splits.json path")
    parser.add_argument("--predictions-dir", default="", help="Directory of <model>.jsonl predictions")
    parser.add_argument(
        "--tier1-file",
        default="",
        help="Optional explicit Tier-1 prediction JSONL (filename in --predictions-dir or path) for routing; required when multiple tier1*.jsonl candidates exist",
    )
    parser.add_argument(
        "--tier2-file",
        default="",
        help="Optional explicit Tier-2 prediction JSONL (filename in --predictions-dir or path) for routing; required when multiple tier2*.jsonl candidates exist",
    )
    parser.add_argument("--qrels", default="", help="Retrieval qrels+runs JSON path")
    parser.add_argument("--baseline-model", default="", help="Explicit baseline model name for classification significance tests")
    parser.add_argument("--baseline-engine", default="", help="Explicit baseline engine name for retrieval significance tests")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n-resamples", type=int, default=None, help="Bootstrap/permutation resample count")
    parser.add_argument("--out-dir", required=True, help="Output directory for provenance.json, results.json, tables/, and figures/")
    parser.add_argument(
        "--emit-figures",
        action="store_true",
        help="Generate pure-stdlib SVG + TikZ publication figures into <out-dir>/figures/ (default True on --smoke-synthetic)",
    )
    parser.add_argument(
        "--no-figures",
        action="store_true",
        help="Disable figure generation (including on --smoke-synthetic)",
    )
    parser.add_argument(
        "--smoke-synthetic",
        action="store_true",
        help="Run deterministic synthetic smoke pipeline stamped SYNTHETIC_SMOKE_ONLY in every artifact",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    run_experiments(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
