"""Reproducible Paper Experiment Runner & LaTeX Booktabs Table Generator.

Imports all calibration, selective routing, retrieval, and statistical-testing math
directly from Dept 1 modules (``src.hyh.adaptive_routing``, ``scripts.paper_calibration``,
``scripts.paper_stats``, ``scripts.paper_retrieval_eval``) — zero duplicated math.

Modes:
  1. Real evaluation: ``--gold <gold.jsonl> --splits <splits.json> [--predictions-dir <dir>] [--qrels <qrels.json>] --out-dir <dir>``
  2. End-to-end synthetic smoke test: ``--smoke-synthetic --out-dir <dir>``
     Strictly stamps ``SYNTHETIC_SMOKE_ONLY`` into EVERY emitted JSON, CSV, and TeX artifact.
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
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import paper_calibration as pc  # noqa: E402
from scripts import paper_retrieval_eval as pre  # noqa: E402
from scripts import paper_stats as ps  # noqa: E402
from src.hyh.adaptive_routing import (  # noqa: E402
    CANONICAL_ID2LABEL,
    CANONICAL_LABEL2ID,
    CANONICAL_LABELS,
    RoutingCalibrationConfig,
    softmax_temperature,
)

SMOKE_STAMP = "SYNTHETIC_SMOKE_ONLY"
FROZEN_STAMP = "FROZEN_EVAL"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_provenance() -> Dict[str, Any]:
    sha: Optional[str] = None
    dirty: Optional[bool] = None
    try:
        sha_res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if sha_res.returncode == 0 and sha_res.stdout.strip():
            sha = sha_res.stdout.strip()
        st_res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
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


def _fmt_ci(val: Optional[float], lo: Optional[float], hi: Optional[float], digits: int = 4) -> str:
    if val is None or not math.isfinite(val):
        return "--"
    if lo is None or hi is None or not (math.isfinite(lo) and math.isfinite(hi)):
        return f"{val:.{digits}f}"
    return f"{val:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
    lines = [
        f"% data_regime: {data_regime}",
        "% Auto-generated by scripts/run_paper_experiments.py (booktabs format)",
        r"\begin{table}[t]",
        r"\centering",
        r"\small",
        f"\\caption{{{stamp_prefix}{_latex_escape(caption)}}}",
        f"\\label{{{_latex_escape(label)}}}",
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
    with path.open("r", encoding="utf-8") as fh:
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


def _evaluate_classification(
    *,
    gold_by_uid: Dict[str, Dict[str, Any]],
    cal_uids: Sequence[str],
    test_uids: Sequence[str],
    model_preds: Dict[str, Dict[str, Dict[str, Any]]],
    seed: int,
    n_resamples: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[Dict[str, Any]]]:
    y_test = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]
    y_cal = [_label_to_id(gold_by_uid[u]["category"]) for u in cal_uids]
    all_label_ids = list(range(len(CANONICAL_LABELS)))

    summary_rows: List[Dict[str, Any]] = []
    raw_details: Dict[str, Any] = {}
    correct_vectors: Dict[str, List[bool]] = {}
    model_names = sorted(model_preds.keys())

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
        val_nll_before: Optional[float] = None
        val_nll_after: Optional[float] = None
        test_probs: Optional[List[List[float]]] = None
        pred_ids: List[int] = []

        if has_logits:
            cal_logits = [[float(x) for x in preds_map[u]["logits"]] for u in cal_uids]
            test_logits = [[float(x) for x in preds_map[u]["logits"]] for u in test_uids]
            ts_res = pc.fit_temperature_scaling(cal_logits, y_cal)
            temp_val = float(ts_res.temperature)
            val_nll_before = float(ts_res.val_nll_before)
            val_nll_after = float(ts_res.val_nll_after)
            test_probs = [list(softmax_temperature(lg, temperature=temp_val)) for lg in test_logits]
            pred_ids = [max(range(len(p)), key=lambda i: p[i]) for p in test_probs]
        elif has_probs:
            test_probs = [[float(x) for x in preds_map[u]["probs"]] for u in test_uids]
            pred_ids = [max(range(len(p)), key=lambda i: p[i]) for p in test_probs]
        else:
            pred_ids = [
                _label_to_id(preds_map[u].get("pred") if preds_map[u].get("pred") is not None else preds_map[u].get("label"))
                for u in test_uids
            ]

        acc = pc.accuracy(y_test, pred_ids)
        mf1 = pc.macro_f1(y_test, pred_ids, labels=all_label_ids)

        # Compute single-sample bootstrap CIs via packed (gold, pred) pairs.
        pairs = list(zip(y_test, pred_ids))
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
            nll_val = pc.nll(test_probs, y_test, from_logits=False)
            brier_val = pc.brier_score(test_probs, y_test)
            ece_val = pc.ece(test_probs, y_test, n_bins=15)
            aece_val = pc.adaptive_ece(test_probs, y_test, n_bins=15)
            mce_val = pc.mce(test_probs, y_test, n_bins=15)
            confs = [max(p) for p in test_probs]
            rc = pc.risk_coverage_curve(confs, correct_bools)
            aurc_val = float(rc["aurc"])
            excess_aurc_val = float(rc["excess_aurc"])

        row = {
            "model": m_name,
            "n_test": len(test_uids),
            "accuracy": round(acc, 4),
            "accuracy_ci_low": round(float(acc_ci["ci_low"]), 4),
            "accuracy_ci_high": round(float(acc_ci["ci_high"]), 4),
            "macro_f1": round(mf1, 4),
            "macro_f1_ci_low": round(float(f1_ci["ci_low"]), 4),
            "macro_f1_ci_high": round(float(f1_ci["ci_high"]), 4),
            "temperature_t": round(temp_val, 4) if temp_val is not None else None,
            "nll": round(nll_val, 4) if nll_val is not None else None,
            "brier": round(brier_val, 4) if brier_val is not None else None,
            "ece": round(ece_val, 4) if ece_val is not None else None,
            "adaptive_ece": round(aece_val, 4) if aece_val is not None else None,
            "mce": round(mce_val, 4) if mce_val is not None else None,
            "aurc": round(aurc_val, 4) if aurc_val is not None else None,
            "excess_aurc": round(excess_aurc_val, 4) if excess_aurc_val is not None else None,
            "mcnemar_vs_baseline": None,
            "p_raw": None,
            "p_holm": None,
            "sig": "",
        }
        summary_rows.append(row)
        raw_details[m_name] = {
            "per_class": pc.per_class_metrics(y_test, pred_ids, labels=all_label_ids),
            "val_nll_before": val_nll_before,
            "val_nll_after": val_nll_after,
            "f1_bootstrap": f1_ci,
            "accuracy_bootstrap": acc_ci,
        }

    # Pairwise McNemar significance vs first model (baseline) with Holm-Bonferroni correction.
    if len(model_names) >= 2:
        baseline = model_names[0]
        p_raw_list: List[float] = []
        compared_indices: List[int] = []
        for idx, row in enumerate(summary_rows):
            m_name = row["model"]
            if m_name == baseline:
                continue
            mc = ps.mcnemar_test(correct_vectors[m_name], correct_vectors[baseline])
            p_val = float(mc["p_value_exact"])
            row["mcnemar_vs_baseline"] = f"vs {baseline}"
            row["p_raw"] = round(p_val, 6)
            p_raw_list.append(p_val)
            compared_indices.append(idx)
            raw_details[m_name]["mcnemar_vs_baseline"] = mc
        p_adj_list = ps.holm_bonferroni(p_raw_list)
        for idx, p_adj in zip(compared_indices, p_adj_list):
            summary_rows[idx]["p_holm"] = round(float(p_adj), 6)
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
                        p_sub.append(max(range(len(lg)), key=lambda j: lg[j]))
                    elif rec.get("probs") is not None:
                        pr = [float(x) for x in rec["probs"]]
                        p_sub.append(max(range(len(pr)), key=lambda j: pr[j]))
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

    return summary_rows, raw_details, slice_rows


def _evaluate_retrieval(
    qrels_payload: Dict[str, Any],
    *,
    seed: int,
    n_resamples: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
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
    rows: List[Dict[str, Any]] = []
    details: Dict[str, Any] = {
        "overlap_audit_pairs_checked": sum(len(relevances[q]) for q in cross_qids if docs_map),
        "overlap_findings": overlap_findings,
        "engines": {},
    }
    per_q_r5: Dict[str, List[float]] = {}

    for eng in engines:
        ev = pre.evaluate_retrieval_run(runs[eng], relevances, ks=(1, 5, 10), graded_relevances=graded)
        by5 = ev["by_k"][5]
        by10 = ev["by_k"][10]

        q_r5 = [
            float(pre.true_recall_at_k(runs[eng][qid], relevances[qid], 5) or 0.0)
            for qid in sorted(relevances.keys())
        ]
        per_q_r5[eng] = q_r5
        r5_ci = ps.paired_bootstrap_ci(
            lambda s: math.fsum(s) / max(1, len(s)),
            q_r5,
            n_resamples=n_resamples,
            seed=seed,
        )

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
                "recall_at_5": round(float(by5["recall@5"]), 4) if by5["recall@5"] is not None else None,
                "recall_at_5_ci_low": round(float(r5_ci["ci_low"]), 4),
                "recall_at_5_ci_high": round(float(r5_ci["ci_high"]), 4),
                "hit_at_5": round(float(by5["hit@5"]), 4) if by5["hit@5"] is not None else None,
                "recall_at_10": round(float(by10["recall@10"]), 4) if by10["recall@10"] is not None else None,
                "hit_at_10": round(float(by10["hit@10"]), 4) if by10["hit@10"] is not None else None,
                "mrr_at_10": round(float(by10["mrr@10"]), 4) if by10["mrr@10"] is not None else None,
                "ndcg_at_10": round(float(by10["ndcg@10"]), 4) if by10["ndcg@10"] is not None else None,
                "cross_lingual_recall_at_5": round(float(cross_r5), 4) if cross_r5 is not None else None,
                "p_raw": None,
                "p_holm": None,
                "sig": "",
            }
        )
        details["engines"][eng] = ev

    if len(engines) >= 2:
        baseline = engines[0]
        p_raw_list: List[float] = []
        comp_idxs: List[int] = []
        for idx, row in enumerate(rows):
            eng = row["engine"]
            if eng == baseline:
                continue
            perm = ps.paired_permutation_test(per_q_r5[eng], per_q_r5[baseline], n_perm=min(n_resamples * 2, 5000), seed=seed)
            p_val = float(perm["p_value"])
            row["p_raw"] = round(p_val, 6)
            p_raw_list.append(p_val)
            comp_idxs.append(idx)
            details["engines"][eng]["paired_perm_recall5_vs_baseline"] = perm
        p_adj_list = ps.holm_bonferroni(p_raw_list)
        for idx, p_adj in zip(comp_idxs, p_adj_list):
            rows[idx]["p_holm"] = round(float(p_adj), 6)
            rows[idx]["sig"] = _sig_marker(float(p_adj))

    return rows, details


def _build_synthetic_smoke_data(seed: int) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str], Dict[str, Dict[str, Dict[str, Any]]], Dict[str, Any], Dict[str, Any]]:
    """Build strictly synthetic fixture data for end-to-end pipeline verification ONLY."""
    rng = random.Random(seed)
    gold_by_uid: Dict[str, Dict[str, Any]] = {}
    cal_uids: List[str] = []
    test_uids: List[str] = []
    preds_t0: Dict[str, Dict[str, Any]] = {}
    preds_t1: Dict[str, Dict[str, Any]] = {}
    tier0_signals: List[Dict[str, Any]] = []
    t1_logits_test: List[List[float]] = []
    t2_preds_test: List[int] = []
    y_test: List[int] = []

    n_cal, n_test = 42, 70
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
        # Baseline rule tier (noisier on degraded/ambiguous items)
        rule_ok = rng.random() < (0.68 if status == "ok" else 0.35)
        rule_id = true_id if rule_ok else ((true_id + 1 + rng.randrange(len(CANONICAL_LABELS) - 1)) % len(CANONICAL_LABELS))
        preds_t0[uid] = {"pred": CANONICAL_ID2LABEL[rule_id]}

        # Compact Tier-1 logits (intentionally uncalibrated high logits for smoke test of temp scaling)
        base = [-1.4 + rng.gauss(0.0, 0.5) for _ in range(len(CANONICAL_LABELS))]
        t1_ok = rng.random() < (0.82 if status == "ok" else 0.55)
        chosen = true_id if t1_ok else ((true_id + 1 + rng.randrange(len(CANONICAL_LABELS) - 1)) % len(CANONICAL_LABELS))
        base[chosen] += 3.2 if t1_ok else 1.8
        preds_t1[uid] = {"logits": [round(x, 5) for x in base]}

        if idx < n_cal:
            cal_uids.append(uid)
        else:
            test_uids.append(uid)
            y_test.append(true_id)
            t1_logits_test.append(base)
            t2_ok = rng.random() < 0.91
            t2_id = true_id if t2_ok else ((true_id + 2) % len(CANONICAL_LABELS))
            t2_preds_test.append(t2_id)
            tier0_signals.append(
                {
                    "label": CANONICAL_ID2LABEL[rule_id],
                    "rule_key": f"syn_rule_{true_id % 3}",
                    "prior": 0.85 if rule_id == true_id and idx % 3 == 0 else 0.55,
                    "conflict": status != "ok" and idx % 4 == 0,
                }
            )

    model_preds = {
        "00_rule_baseline_syn": preds_t0,
        "01_tier1_classifier_syn": preds_t1,
    }

    routing_bundle = {
        "labels": y_test,
        "t1_logits": t1_logits_test,
        "t2_preds": t2_preds_test,
        "tier0_signals": tier0_signals,
    }

    docs = {
        f"sdoc_{i}": {
            "title": f"Synthetic Doc {i} Alpha" if i % 2 == 0 else f"合成文档 {i} 测试",
            "text": f"Synthetic abstract body token{i}",
            "url": f"https://synthetic.example.org/doc/{i}",
        }
        for i in range(10)
    }
    qrels = {
        "docs": docs,
        "queries": {
            f"sq_{i}": {
                "query": f"query_zh_{i}" if i % 2 == 0 else f"query_en_{i}",
                "relevant": [f"sdoc_{i}", f"sdoc_{(i + 1) % 10}"] if i in (0, 3) else [f"sdoc_{i}"],
                "is_cross_lingual": i % 2 == 0,
            }
            for i in range(8)
        },
        "runs": {
            "00_lexical_syn": {
                f"sq_{i}": [f"sdoc_{(i + 2) % 10}", f"sdoc_{i}", f"sdoc_{(i + 3) % 10}"]
                if i % 2 == 1
                else [f"sdoc_{(i + 4) % 10}", f"sdoc_{(i + 5) % 10}"]
                for i in range(8)
            },
            "01_hybrid_syn": {
                f"sq_{i}": [f"sdoc_{i}", f"sdoc_{(i + 1) % 10}", f"sdoc_{(i + 2) % 10}"]
                for i in range(8)
            },
        },
    }
    return gold_by_uid, cal_uids, test_uids, model_preds, routing_bundle, qrels


def _load_routing_bundle(predictions_dir: Path, test_uids: Sequence[str], gold_by_uid: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    t1_path = predictions_dir / "tier1.jsonl"
    t2_path = predictions_dir / "tier2.jsonl"
    if not (t1_path.is_file() and t2_path.is_file()):
        return None
    t1_map = {str(r["doc_uid"]): r for r in _read_jsonl(t1_path)}
    t2_map = {str(r["doc_uid"]): r for r in _read_jsonl(t2_path)}
    if any(u not in t1_map or u not in t2_map for u in test_uids):
        return None
    labels = [_label_to_id(gold_by_uid[u]["category"]) for u in test_uids]
    t1_logits = [[float(x) for x in t1_map[u]["logits"]] for u in test_uids]
    t2_preds = [
        _label_to_id(t2_map[u].get("pred") if t2_map[u].get("pred") is not None else t2_map[u].get("label"))
        for u in test_uids
    ]
    t0_path = predictions_dir / "tier0.jsonl"
    tier0_signals = None
    if t0_path.is_file():
        t0_map = {str(r["doc_uid"]): r for r in _read_jsonl(t0_path)}
        tier0_signals = [t0_map.get(u, {}).get("tier0_signal") for u in test_uids]
    return {
        "labels": labels,
        "t1_logits": t1_logits,
        "t2_preds": t2_preds,
        "tier0_signals": tier0_signals,
    }


def _evaluate_routing(
    routing_bundle: Dict[str, Any],
    seed: int,
    *,
    temperature_t1: float = 1.0,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    safe_t1 = float(temperature_t1) if (isinstance(temperature_t1, (int, float)) and not isinstance(temperature_t1, bool) and math.isfinite(temperature_t1) and temperature_t1 > 0) else 1.0
    cfg = RoutingCalibrationConfig(temperature_t1=safe_t1, tau_rule_accept=0.82, tau_t1_accept=0.72, experimental=True)
    res = pc.evaluate_routing_policies(
        routing_bundle["labels"],
        routing_bundle["t1_logits"],
        routing_bundle["t2_preds"],
        tier0_signals=routing_bundle.get("tier0_signals"),
        config=cfg,
        t2_budget_frac=0.2,
        random_seeds=100,
        base_seed=seed,
    )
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
                "accuracy": round(float(acc), 4) if acc is not None else None,
                "macro_f1": round(float(mf1), 4) if mf1 is not None else None,
                "mean_latency_ms": round(float(lat), 4) if lat is not None else None,
                "t2_frac": round(float(t2_frac), 4) if t2_frac is not None else None,
                "abstain_frac": round(float(abstain_frac), 4) if abstain_frac is not None else None,
            }
        )
    frontier = pc.extract_pareto_frontier(frontier_input, latency_key="mean_latency_ms", quality_key="macro_f1")
    return rows, {"policies": res, "pareto_frontier": frontier}


def run_experiments(args: argparse.Namespace) -> Dict[str, Any]:
    t0 = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    out_dir = Path(args.out_dir)
    tables_dir = out_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)

    if args.smoke_synthetic and (args.gold or args.splits):
        raise ValueError("Do not mix --smoke-synthetic with --gold/--splits.")
    if not args.smoke_synthetic and not (args.gold and args.splits):
        raise ValueError("Provide either --smoke-synthetic OR both --gold and --splits.")

    data_regime = SMOKE_STAMP if args.smoke_synthetic else FROZEN_STAMP
    inputs_sha256: Dict[str, str] = {}
    n_resamples = int(args.n_resamples) if args.n_resamples is not None else (400 if args.smoke_synthetic else 2000)

    gold_by_uid: Dict[str, Dict[str, Any]]
    cal_uids: List[str]
    test_uids: List[str]
    model_preds: Dict[str, Dict[str, Dict[str, Any]]] = {}
    routing_bundle: Optional[Dict[str, Any]] = None
    qrels_payload: Optional[Dict[str, Any]] = None

    if args.smoke_synthetic:
        gold_by_uid, cal_uids, test_uids, model_preds, routing_bundle, qrels_payload = _build_synthetic_smoke_data(args.seed)
    else:
        gold_path = Path(args.gold)
        splits_path = Path(args.splits)
        inputs_sha256[str(gold_path)] = _sha256_file(gold_path)
        inputs_sha256[str(splits_path)] = _sha256_file(splits_path)

        gold_by_uid = {str(r["doc_uid"]): r for r in _read_jsonl(gold_path)}
        splits_obj = json.loads(splits_path.read_text(encoding="utf-8"))
        cal_uids = [str(u) for u in splits_obj["splits"]["cal"]]
        test_uids = [str(u) for u in splits_obj["splits"]["test"]]

        if args.predictions_dir:
            pred_dir = Path(args.predictions_dir)
            for pf in sorted(pred_dir.glob("*.jsonl")):
                inputs_sha256[str(pf)] = _sha256_file(pf)
                model_preds[pf.stem] = {str(r["doc_uid"]): r for r in _read_jsonl(pf)}
            routing_bundle = _load_routing_bundle(pred_dir, test_uids, gold_by_uid)

        if args.qrels:
            qrels_path = Path(args.qrels)
            inputs_sha256[str(qrels_path)] = _sha256_file(qrels_path)
            qrels_payload = json.loads(qrels_path.read_text(encoding="utf-8"))

    results: Dict[str, Any] = {
        "data_regime": data_regime,
        "seed": int(args.seed),
        "n_resamples": n_resamples,
        "warning": (
            "SYNTHETIC_SMOKE_ONLY: generated strictly from synthetic smoke data; NEVER cite as real results."
            if data_regime == SMOKE_STAMP
            else "Evaluated on supplied frozen inputs; verify leakage_audit certificate before publication."
        ),
        "tables": {},
    }

    emitted_artifacts: List[Path] = []

    if model_preds:
        cls_rows, cls_details, slice_rows = _evaluate_classification(
            gold_by_uid=gold_by_uid,
            cal_uids=cal_uids,
            test_uids=test_uids,
            model_preds=model_preds,
            seed=int(args.seed),
            n_resamples=n_resamples,
        )
        cls_cols = [
            "model", "n_test", "accuracy", "accuracy_ci_low", "accuracy_ci_high",
            "macro_f1", "macro_f1_ci_low", "macro_f1_ci_high", "temperature_t",
            "nll", "brier", "ece", "adaptive_ece", "mce", "aurc", "excess_aurc",
            "mcnemar_vs_baseline", "p_raw", "p_holm", "sig",
        ]
        cls_csv = tables_dir / "classification.csv"
        cls_tex = tables_dir / "classification.tex"
        _write_csv(cls_csv, cls_cols, cls_rows, data_regime)
        _write_booktabs_tex(
            cls_tex,
            caption="7-Category Classification & Calibration Metrics (95% Bootstrap CIs, Holm-Adjusted McNemar Significance)",
            label="tab:classification",
            col_spec="l c c c c c c",
            headers=["Model", "Macro-F1 [95% CI]", "Accuracy", "ECE", "Brier", "AURC", "p_Holm"],
            rows=[
                [
                    _latex_escape(r["model"]),
                    _fmt_ci(r["macro_f1"], r["macro_f1_ci_low"], r["macro_f1_ci_high"]) + r["sig"],
                    _fmt_float(r["accuracy"]),
                    _fmt_float(r["ece"]),
                    _fmt_float(r["brier"]),
                    _fmt_float(r["aurc"]),
                    _fmt_float(r["p_holm"], 4),
                ]
                for r in cls_rows
            ],
            data_regime=data_regime,
            note="Significance vs. first-listed baseline via exact McNemar test with Holm-Bonferroni correction (* p<0.05, ** p<0.01, *** p<0.001).",
        )
        emitted_artifacts.extend([cls_csv, cls_tex])
        results["classification"] = {"summary": cls_rows, "details": cls_details, "extraction_slices": slice_rows}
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

    if routing_bundle is not None:
        fitted_t1 = 1.0
        cls_details_map = results.get("classification", {}).get("details", {})
        if isinstance(cls_details_map, dict):
            for key in ("tier1", "01_tier1", *sorted(cls_details_map.keys())):
                entry = cls_details_map.get(key)
                if isinstance(entry, dict) and entry.get("temperature_t") is not None:
                    fitted_t1 = float(entry["temperature_t"])
                    break
        rt_rows, rt_details = _evaluate_routing(routing_bundle, seed=int(args.seed), temperature_t1=fitted_t1)
        rt_details["temperature_t1_used"] = fitted_t1
        rt_csv = tables_dir / "routing_policies.csv"
        rt_tex = tables_dir / "routing_policies.tex"
        _write_csv(rt_csv, ["policy", "accuracy", "macro_f1", "mean_latency_ms", "t2_frac", "abstain_frac"], rt_rows, data_regime)
        _write_booktabs_tex(
            rt_tex,
            caption="Adaptive Routing Policies vs. Single-Tier & Random Baselines",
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
            note="Evaluated via scripts.paper_calibration.evaluate_routing_policies with matched T2 budget where applicable.",
        )
        emitted_artifacts.extend([rt_csv, rt_tex])
        results["routing"] = {"summary": rt_rows, "details": rt_details}
        results["tables"]["routing_csv"] = str(rt_csv)
        results["tables"]["routing_tex"] = str(rt_tex)

    if qrels_payload is not None:
        ret_rows, ret_details = _evaluate_retrieval(qrels_payload, seed=int(args.seed), n_resamples=n_resamples)
        ret_cols = [
            "engine", "n_queries", "recall_at_5", "recall_at_5_ci_low", "recall_at_5_ci_high",
            "hit_at_5", "recall_at_10", "hit_at_10", "mrr_at_10", "ndcg_at_10",
            "cross_lingual_recall_at_5", "p_raw", "p_holm", "sig",
        ]
        ret_csv = tables_dir / "retrieval.csv"
        ret_tex = tables_dir / "retrieval.tex"
        _write_csv(ret_csv, ret_cols, ret_rows, data_regime)
        _write_booktabs_tex(
            ret_tex,
            caption="Retrieval Evaluation (True Recall@k vs. Hit@k, MRR@10, nDCG@10, Holm-Adjusted Permutation Tests)",
            label="tab:retrieval",
            col_spec="l c c c c c c",
            headers=["Engine", "Recall@5 [95% CI]", "Hit@5", "MRR@10", "nDCG@10", "X-Ling R@5", "p_Holm"],
            rows=[
                [
                    _latex_escape(r["engine"]),
                    _fmt_ci(r["recall_at_5"], r["recall_at_5_ci_low"], r["recall_at_5_ci_high"]) + r["sig"],
                    _fmt_float(r["hit_at_5"]),
                    _fmt_float(r["mrr_at_10"]),
                    _fmt_float(r["ndcg_at_10"]),
                    _fmt_float(r["cross_lingual_recall_at_5"]),
                    _fmt_float(r["p_holm"], 4),
                ]
                for r in ret_rows
            ],
            data_regime=data_regime,
            note="True Recall@k = |top_k cap rel| / |rel|; Hit@k = 1 if any relevant item in top_k. Holm-adjusted paired permutation test vs. first engine.",
        )
        emitted_artifacts.extend([ret_csv, ret_tex])
        results["retrieval"] = {"summary": ret_rows, "details": ret_details}
        results["tables"]["retrieval_csv"] = str(ret_csv)
        results["tables"]["retrieval_tex"] = str(ret_tex)

    results_path = out_dir / "results.json"
    _write_json(results_path, results)
    emitted_artifacts.append(results_path)

    git_meta = _git_provenance()
    wall_sec = round(time.perf_counter() - t0, 4)
    provenance = {
        "data_regime": data_regime,
        "banner": results["warning"],
        "started_at_utc": started_at,
        "wall_clock_sec": wall_sec,
        "seed": int(args.seed),
        "n_resamples": n_resamples,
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
    parser.add_argument("--qrels", default="", help="Retrieval qrels+runs JSON path")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n-resamples", type=int, default=None, help="Bootstrap/permutation resample count")
    parser.add_argument("--out-dir", required=True, help="Output directory for provenance.json, results.json, and tables/")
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
