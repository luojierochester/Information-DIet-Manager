"""Automated unit & smoke-pipeline tests for the Route B paper toolkit (synthetic only)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import pytest

from scripts import paper_annotation_tools as pat
from scripts import paper_figures as pf
from scripts import run_benchmarks as rb
from scripts import run_paper_experiments as rpe


def _make_synthetic_items() -> list[dict]:
    cats = ["Learning", "Entertainment", "News", "Social", "Shopping", "Tools", "Other"]
    items = []
    for i in range(18):
        cat = cats[i % len(cats)]
        lang = "zh" if i % 2 == 0 else "en"
        items.append(
            {
                "item_id": 100 + i,
                "url": f"https://sub{i % 3}.domain{i}.example/post/{i}?utm_source=feed",
                "title": f"Unique Synthetic Item Number {i} About Topic {cat} Alpha {i * 37}",
                "text": (
                    f"This is synthetic document body {i} discussing distinct concepts "
                    f"omega{i * 13} sigma{i * 29} lambda{i * 41} for category {cat} testing."
                ),
                "lang": lang,
                "ts": 1_795_000_000_000 + i * 86_400_000,
                # Deliberately leaked fields that export-blind MUST strip:
                "channel": "edu" if i % 2 == 0 else "ent",
                "rule_cat": cat,
                "onnx_pred": cat,
                "curation": {"category": cat},
                "nutrition": {"tier": "whole"},
                "label": cat,
                "label_provenance": "curated",
                "digestion_override": "deep",
                "active_dwell_ms": 95_000 + i * 1000,
                "max_scroll_pct": 80,
            }
        )
    # Add domain, URL-tracking, content-hash, and char-5gram near-dup leakage traps:
    items.append(
        {
            **items[0],
            "item_id": 200,
            "url": "https://www.sub0.domain0.example/post/0/?utm_campaign=repost",
            "title": "Mirror copy with tracking query stripped",
            "ts": 1_795_000_000_000 + 20 * 86_400_000,
        }
    )
    items.append(
        {
            **items[1],
            "item_id": 201,
            "url": "https://other.foo.co.uk/article/1",
            "title": items[1]["title"],
            "text": items[1]["text"],
            "ts": 1_795_000_000_000 + 21 * 86_400_000,
        }
    )
    items.append(
        {
            **items[2],
            "item_id": 202,
            "url": "https://shop.foo.co.uk/article/2",
            "title": items[2]["title"],
            "text": items[2]["text"] + "!",  # char-5gram Jaccard well above 0.70
            "ts": 1_795_000_000_000 + 22 * 86_400_000,
        }
    )
    return items


def test_export_blind_iaa_merge_and_zero_leakage_splits(tmp_path: Path):
    src_path = tmp_path / "source.jsonl"
    pat.write_jsonl(src_path, _make_synthetic_items())

    blind_dir = tmp_path / "blind"
    assert (
        pat.main(
            [
                "export-blind",
                "--input",
                str(src_path),
                "--seed",
                "42",
                "--overlap",
                "10",
                "--overlap-ways",
                "2",
                "--annotators",
                "a,b,c,d",
                "--hide-url",
                "--out-dir",
                str(blind_dir),
            ]
        )
        == 0
    )

    id_map = json.loads((blind_dir / "id_map.json").read_text(encoding="utf-8"))
    assert id_map["total_items"] == 21
    assert id_map["overlap_items"] == 10
    assert id_map["hide_url"] is True

    forbidden = pat.STRIPPED_FIELDS | pat.HIDE_URL_FIELDS | {"item_id", "url_hash", "content_hash"}
    ann_assignments: dict[str, list[dict]] = {}
    uid_counts: dict[str, int] = {}
    for ann in ("a", "b", "c", "d"):
        rows = pat.read_jsonl(blind_dir / f"{ann}.jsonl")
        assert rows
        for r in rows:
            assert r["doc_uid"].startswith("d_")
            assert not (forbidden & set(r.keys())), f"Leaked field(s) in {ann}.jsonl: {forbidden & set(r.keys())}"
            uid_counts[r["doc_uid"]] = uid_counts.get(r["doc_uid"], 0) + 1
        ann_assignments[ann] = rows

    assert sum(1 for c in uid_counts.values() if c >= 2) == 10
    assert len(uid_counts) == 21

    # Simulate annotator labels with 2 deliberate disagreements on overlap items.
    disagree_uids: list[str] = []
    seen_overlap_first: dict[str, str] = {}
    cats = list(pat.CATEGORIES)
    labeled_paths: list[Path] = []
    for ann in ("a", "b", "c", "d"):
        out_rows = []
        for idx, r in enumerate(ann_assignments[ann]):
            uid = r["doc_uid"]
            base_cat = cats[int(uid[2:4], 16) % len(cats)]
            if uid_counts[uid] >= 2 and uid in seen_overlap_first and len(disagree_uids) < 2:
                # Force deterministic disagreement on second rater for first 2 overlap items.
                chosen = cats[(cats.index(seen_overlap_first[uid]) + 1) % len(cats)]
                disagree_uids.append(uid)
            else:
                chosen = base_cat
                if uid_counts[uid] >= 2 and uid not in seen_overlap_first:
                    seen_overlap_first[uid] = chosen
            out_rows.append(
                {
                    **r,
                    "category": chosen,
                    "extraction_status": "ok",
                    "sentiment": "Neutral",
                }
            )
        p = tmp_path / f"{ann}.jsonl"
        pat.write_jsonl(p, out_rows)
        labeled_paths.append(p)

    iaa_dir = tmp_path / "iaa"
    assert (
        pat.main(
            [
                "iaa",
                "--inputs",
                *[str(p) for p in labeled_paths],
                "--out-dir",
                str(iaa_dir),
            ]
        )
        == 0
    )
    iaa_summary = json.loads((iaa_dir / "iaa_summary.json").read_text(encoding="utf-8"))
    assert iaa_summary["overlap_docs"] == 10
    assert iaa_summary["adjudicate_docs"] == 2
    assert iaa_summary["fleiss"]["category"]["fleiss_kappa"] is not None

    adj_rows = pat.read_jsonl(iaa_dir / "adjudicate.jsonl")
    assert len(adj_rows) == 2
    raw_adj_text = (iaa_dir / "adjudicate.jsonl").read_text(encoding="utf-8")
    assert '"annotator' not in raw_adj_text.lower()

    # Refuses merge-gold while disagreements remain unresolved.
    gold_path = tmp_path / "gold.jsonl"
    with pytest.raises(ValueError, match="Unresolved category disagreement"):
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--out",
                str(gold_path),
            ]
        )

    # Resolve disagreements and freeze immutable gold.jsonl.
    resolved_adj = tmp_path / "adjudicate_resolved.jsonl"
    for row in adj_rows:
        row["category"] = "Learning"
        row["extraction_status"] = "ok"
        row["sentiment"] = "Neutral"
    pat.write_jsonl(resolved_adj, adj_rows)

    assert (
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--adjudicated",
                str(resolved_adj),
                "--id-map",
                str(blind_dir / "id_map.json"),
                "--out",
                str(gold_path),
            ]
        )
        == 0
    )
    summary = json.loads((tmp_path / "gold.jsonl.summary.json").read_text(encoding="utf-8"))
    assert summary["frozen"] is True
    assert summary["total_items"] == 21
    assert summary["adjudicated_items"] == 2
    assert summary["gold_sha256"] == hashlib.sha256(gold_path.read_bytes()).hexdigest()

    # Immutability guard: refuses overwrite without --force.
    with pytest.raises(FileExistsError):
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--adjudicated",
                str(resolved_adj),
                "--out",
                str(gold_path),
            ]
        )

    # Zero-leakage group splits across all 3 modes.
    for mode in ("domain", "neardup", "temporal_group"):
        split_out = tmp_path / f"splits_{mode}.json"
        assert (
            pat.main(
                [
                    "group-split",
                    "--gold",
                    str(gold_path),
                    "--ratios",
                    "0.5,0.2,0.3",
                    "--mode",
                    mode,
                    "--seed",
                    "42",
                    "--out",
                    str(split_out),
                ]
            )
            == 0
        )
        split_obj = json.loads(split_out.read_text(encoding="utf-8"))
        audit = split_obj["leakage_audit"]
        assert audit["all_checks_passed"] is True
        assert split_obj["balance"]["cal"]["count"] > 0
        assert split_obj["balance"]["test"]["count"] > 0
        assert audit["doc_uid_cross_split_overlap"] == 0
        assert audit["canonical_url_hash_cross_split_overlap"] == 0
        assert audit["content_hash_cross_split_overlap"] == 0
        assert audit["neardup_component_cross_split_overlap"] == 0
        if mode in ("domain", "temporal_group"):
            assert audit["domain_group_cross_split_overlap"] == 0
        assert (audit["max_cross_split_char5gram_jaccard"] or 0.0) < 0.70


def test_merge_gold_rejects_invalid_category(tmp_path: Path):
    bad = tmp_path / "a.jsonl"
    pat.write_jsonl(bad, [{"doc_uid": "d_0001", "category": "NotACategory"}])
    with pytest.raises(ValueError, match="Invalid category"):
        pat.main(["merge-gold", "--base", str(bad), "--out", str(tmp_path / "gold.jsonl")])


def test_run_paper_experiments_smoke_synthetic_stamps_all_outputs(tmp_path: Path):
    out_dir = tmp_path / "smoke_out"
    assert (
        rpe.main(
            [
                "--smoke-synthetic",
                "--seed",
                "42",
                "--n-resamples",
                "100",
                "--out-dir",
                str(out_dir),
            ]
        )
        == 0
    )

    prov = json.loads((out_dir / "provenance.json").read_text(encoding="utf-8"))
    assert prov["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
    assert prov["python"]
    assert prov["sqlite"]
    assert prov["os"]
    assert prov["cpu"]
    assert prov["wall_clock_sec"] >= 0.0
    assert prov["artifacts_sha256"]

    results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    assert results["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
    assert results["smoke_only"] is True
    assert "classification" in results and "routing" in results and "retrieval" in results
    assert "calibrators" in results and "stratified_calibration" in results
    assert "reliability_bins" in results and "risk_control" in results and "routing_pareto" in results

    # Regression check for Round 2 silent bug: fitted T1 temperature MUST propagate into routing.
    t1_temp = results["classification"]["details"]["01_tier1_classifier_syn"]["temperature_t"]
    assert t1_temp is not None and t1_temp != 1.0
    assert results["routing"]["details"]["temperature_t1_used"] == pytest.approx(t1_temp, rel=1e-9)
    assert results["routing"]["details"]["temperature_t1_source_model"] == "01_tier1_classifier_syn"
    assert results["routing"]["details"]["tier0_priors_source"] == "cal_split"
    assert results["routing"]["details"]["domain_rule_priors_fitted"]
    assert results["routing"]["details"]["pairwise_mcnemar"]
    assert results["routing"]["details"]["policies"]["calibrated_energy"]["per_item"]

    # All 8 calibrators must execute on synthetic logits.
    cal_rows = results["calibrators"]["summary"]
    expected_cals = {
        "uncalibrated",
        "temperature_scaling",
        "vector_scaling",
        "matrix_scaling",
        "dirichlet_calibration",
        "platt_ovr",
        "isotonic_ovr",
        "scaling_binning",
    }
    assert {r["calibrator"] for r in cal_rows} == expected_cals
    assert all(r["status"] == "ok" for r in cal_rows)
    for r in cal_rows:
        for key in ("nll", "brier", "ece", "ace_top1", "classwise_ece_sce", "debiased_ece_l2", "mce", "aurc", "excess_aurc"):
            assert r[key] is not None

    # Stratified calibration + reliability bins.
    strat_rows = results["stratified_calibration"]["summary"]
    assert {r["stratum_type"] for r in strat_rows} == {"lang", "extraction_status"}
    assert {"zh", "en"}.issubset({r["stratum"] for r in strat_rows if r["stratum_type"] == "lang"})
    rel_bins = results["reliability_bins"]
    assert len(rel_bins["overall"]["raw"]) == 15
    assert len(rel_bins["overall"]["calibrated"]) == 15
    assert {"zh", "en"}.issubset(set(rel_bins["by_lang"].keys()))
    for b in rel_bins["overall"]["raw"]:
        if b["count"] == 0:
            assert b["mean_conf"] is None and b["mean_acc"] is None and b["gap"] is None

    # CRC & LTT risk control across 4 alpha targets.
    rc_rows = results["risk_control"]["summary"]
    crc_rows = [r for r in rc_rows if "crc" in r["method"]]
    ltt_rows = [r for r in rc_rows if "ltt" in r["method"]]
    assert [r["target_alpha"] for r in crc_rows] == [0.05, 0.1, 0.15, 0.2]
    assert [r["target_alpha"] for r in ltt_rows] == [0.05, 0.1, 0.15, 0.2]
    assert "exchangeability" in results["risk_control"]["details"]["assumption"].lower()
    assert "coupling" in results["risk_control"]["details"]["assumption"].lower()
    assert "order statistics" in results["risk_control"]["details"]["assumption"].lower()

    # CRC markers must plot realized conditional risk matching the curve y-axis.
    crc_markers = results["risk_coverage_curves"]["crc_markers"]
    assert crc_markers
    crc_by_alpha = {round(r["target_alpha"], 4): r for r in crc_rows}
    cal_msp_curve = results["risk_coverage_curves"]["curves"]["calibrated_msp"]
    for mk in crc_markers:
        row = crc_by_alpha[round(mk["alpha"], 4)]
        assert mk["risk"] == pytest.approx(row["test_conditional_risk"], abs=1e-4)
        assert mk["marginal_risk"] == pytest.approx(row["test_marginal_risk"], abs=1e-4)
        assert mk["label_prefix"] == f"CRC (α_marg={mk['alpha']:.2f})"
        # Find exact matching coverage point on calibrated_msp curve.
        exact_pts = [
            r for c, r in zip(cal_msp_curve["coverages"], cal_msp_curve["risks"])
            if abs(c - mk["coverage"]) < 1e-9
        ]
        if exact_pts:
            assert mk["risk"] == pytest.approx(exact_pts[0], abs=1e-9)

    # Budget-sweep Pareto & hypervolume + energy + Dekoninck cascade gain.
    rp = results["routing_pareto"]
    hv = rp["hypervolume_by_policy"]
    assert "raw_energy" in hv and "calibrated_energy" in hv
    assert rp["global_hypervolume"] > 0.0
    assert rp["cascade_router_gain"] is not None
    assert rp["cascade_router_gain"]["hypervolume"] > 0.0

    # Retrieval significance upgrades (Wilcoxon + BH + bootstrap CIs + RRF ablation).
    ret_summary = results["retrieval"]["summary"]
    non_base = [r for r in ret_summary if r["engine"] != results["retrieval"]["baseline_engine_used"]]
    assert non_base
    for r in non_base:
        assert r["mrr_at_10_ci_low"] is not None and r["ndcg_at_10_ci_high"] is not None
        assert r["p_raw_mrr10_wilcox"] is not None and r["q_bh_mrr10_wilcox"] is not None
        assert r["p_raw_ndcg10_wilcox"] is not None and r["q_bh_ndcg10_wilcox"] is not None
        assert r["q_bh"] is not None
    assert "rrf_ablation" in results["retrieval"]["details"]

    csv_files = list((out_dir / "tables").glob("*.csv"))
    tex_files = list((out_dir / "tables").glob("*.tex"))
    svg_files = list((out_dir / "figures").glob("*.svg"))
    fig_tex_files = list((out_dir / "figures").glob("*.tex"))
    assert len(csv_files) >= 7
    assert len(tex_files) >= 7
    assert {p.name for p in svg_files} == {
        "reliability_diagram.svg",
        "risk_coverage.svg",
        "routing_pareto.svg",
        "retrieval_ablation.svg",
    }
    assert {p.name for p in fig_tex_files} == {
        "reliability_diagram.tex",
        "risk_coverage.tex",
        "routing_pareto.tex",
        "retrieval_ablation.tex",
    }

    for cf in csv_files:
        text = cf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text
        data_lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")][1:]
        assert all(ln.startswith("SYNTHETIC_SMOKE_ONLY,") for ln in data_lines)

    for tf in tex_files:
        text = tf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text or r"SYNTHETIC\_SMOKE\_ONLY" in text
        assert r"\toprule" in text
        assert r"\midrule" in text
        assert r"\bottomrule" in text

    for sf in svg_files:
        text = sf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text
        root_el = ET.fromstring(text)
        assert root_el.tag.endswith("svg")
        rel_key = str(sf.relative_to(out_dir)).replace("\\", "/")
        assert rel_key in prov["artifacts_sha256"]

    for ftf in fig_tex_files:
        text = ftf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text or r"SYNTHETIC\_SMOKE\_ONLY" in text
        assert r"\begin{tikzpicture}" in text
        assert r"\caption{" in text
        rel_key = str(ftf.relative_to(out_dir)).replace("\\", "/")
        assert rel_key in prov["artifacts_sha256"]

    # Standalone CLI invocation of paper_figures.py.
    standalone_figs = tmp_path / "figs_cli"
    assert pf.main(["--results", str(out_dir / "results.json"), "--out-dir", str(standalone_figs)]) == 0
    assert len(list(standalone_figs.glob("*.svg"))) == 4
    assert len(list(standalone_figs.glob("*.tex"))) == 4

    cls_tex = (out_dir / "tables" / "classification.tex").read_text(encoding="utf-8")
    assert r"00\_rule\_baseline\_syn" in cls_tex
    rc_tex = (out_dir / "tables" / "risk_control.tex").read_text(encoding="utf-8")
    assert r"\label{tab:risk_control}" in rc_tex

    # Reliability diagram bottom histogram ticks must be integers (no "60.0").
    rel_svg = ET.fromstring((out_dir / "figures" / "reliability_diagram.svg").read_text(encoding="utf-8"))
    ns = {"svg": "http://www.w3.org/2000/svg"}
    for el in rel_svg.findall(".//svg:text", ns):
        txt = (el.text or "").strip()
        if el.attrib.get("text-anchor") == "end" and el.attrib.get("font-size") == "10":
            assert "." not in txt, f"Expected integer histogram tick, got {txt!r}"

    # Routing Pareto TikZ must use tightened LNCS width and explicit marks.
    rp_tex = (out_dir / "figures" / "routing_pareto.tex").read_text(encoding="utf-8")
    assert r"width=0.66\linewidth" in rp_tex
    assert "mark=square*" in rp_tex
    assert "mark=diamond*" in rp_tex
    assert "mark=triangle*" in rp_tex
    assert "mark=o" in rp_tex

    # Risk-coverage SVG CRC/LTT labels stay within plot bounds.
    rc_svg_txt = (out_dir / "figures" / "risk_coverage.svg").read_text(encoding="utf-8")
    rc_svg = ET.fromstring(rc_svg_txt)
    assert any(
        (el.text or "").strip() == "CRC (at cond. risk; α_m=target)"
        for el in rc_svg.findall(".//svg:text", ns)
    )
    plot_rect = rc_svg.find(".//svg:rect[@fill='#FAFCFE']", ns)
    assert plot_rect is not None
    px0 = float(plot_rect.attrib["x"])
    py0 = float(plot_rect.attrib["y"])
    px1 = px0 + float(plot_rect.attrib["width"])
    py1 = py0 + float(plot_rect.attrib["height"])
    for el in rc_svg.findall(".//svg:text", ns):
        txt = (el.text or "").strip()
        if txt.startswith("CRC α_m=") or txt.startswith("LTT α="):
            tx = float(el.attrib["x"])
            ty = float(el.attrib["y"])
            assert px0 <= tx <= px1, f"Marker label {txt!r} x={tx} outside [{px0}, {px1}]"
            assert py0 <= ty <= py1 - 4.0, f"Marker label {txt!r} y={ty} outside [{py0}, {py1 - 4.0}]"


def test_baseline_selection_probs_only_skip_and_temp_propagation(tmp_path: Path):
    cats = ["Entertainment", "Learning", "News", "Other", "Shopping", "Social", "Tools"]
    gold_rows = []
    cal_uids, test_uids = [], []
    alpha_neural_rows, zeta_rule_rows, beta_probs_rows, tier2_rows = [], [], [], []
    for i in range(42):
        uid = f"g_{i:03d}"
        cat = cats[i % len(cats)]
        gold_rows.append({"doc_uid": uid, "category": cat, "lang": "zh" if i % 2 == 0 else "en", "extraction_status": "ok"})
        if i < 21:
            cal_uids.append(uid)
        else:
            test_uids.append(uid)
        logits = [-3.0] * 7
        logits[i % 7] = 6.5  # Deliberately overconfident so fitted T > 1.0
        if i % 3 == 0:
            logits[(i + 1) % 7] = 7.2
        alpha_neural_rows.append({"doc_uid": uid, "logits": logits})
        zeta_rule_rows.append({"doc_uid": uid, "pred": cats[(i + 1) % 7] if i % 2 == 0 else cat})
        probs = [0.05] * 7
        probs[i % 7] = 0.70
        beta_probs_rows.append({"doc_uid": uid, "probs": probs})
        tier2_rows.append({"doc_uid": uid, "pred": cat})

    gold_path = tmp_path / "gold.jsonl"
    splits_path = tmp_path / "splits.json"
    pred_dir = tmp_path / "preds"
    pred_dir.mkdir()
    qrels_path = tmp_path / "qrels.json"
    pat.write_jsonl(gold_path, gold_rows)
    splits_path.write_text(json.dumps({"splits": {"cal": cal_uids, "test": test_uids}}), encoding="utf-8")
    pat.write_jsonl(pred_dir / "alpha_neural.jsonl", alpha_neural_rows)
    pat.write_jsonl(pred_dir / "zeta_rule.jsonl", zeta_rule_rows)
    pat.write_jsonl(pred_dir / "beta_probs.jsonl", beta_probs_rows)
    pat.write_jsonl(pred_dir / "tier1.jsonl", alpha_neural_rows)
    pat.write_jsonl(pred_dir / "tier2.jsonl", tier2_rows)
    qrels_path.write_text(
        json.dumps(
            {
                "queries": {
                    "q1": {"query": "a", "relevant": ["d1"]},
                    "q2": {"query": "b", "relevant": ["d2"]},
                },
                "runs": {
                    "alpha_dense": {"q1": ["d1", "d2"], "q2": ["d2", "d1"]},
                    "zeta_fts": {"q1": ["d2", "d1"], "q2": ["d1", "d2"]},
                },
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "real_out"
    assert (
        rpe.main(
            [
                "--gold", str(gold_path),
                "--splits", str(splits_path),
                "--predictions-dir", str(pred_dir),
                "--qrels", str(qrels_path),
                "--n-resamples", "50",
                "--out-dir", str(out_dir),
            ]
        )
        == 0
    )
    res = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    # Auto-selection prefers rule/fts baseline over alphabetically-earlier neural/dense.
    assert res["classification"]["baseline_model_used"] == "zeta_rule"
    assert res["retrieval"]["baseline_engine_used"] == "zeta_fts"
    # Fitted T from tier1 must propagate accurately and differ from 1.0.
    t_expected = res["classification"]["details"]["tier1"]["temperature_t"]
    assert t_expected is not None and t_expected != 1.0
    assert res["routing"]["details"]["temperature_t1_used"] == pytest.approx(t_expected, rel=1e-9)

    # Probs-only model skips logit-requiring calibrators gracefully with None + reason.
    beta_cals = {r["calibrator"]: r for r in res["calibrators"]["summary"] if r["model"] == "beta_probs"}
    assert beta_cals["uncalibrated"]["status"] == "ok"
    assert beta_cals["dirichlet_calibration"]["status"] == "ok"
    assert beta_cals["isotonic_ovr"]["status"] == "ok"
    for req_logits_cal in ("temperature_scaling", "vector_scaling", "matrix_scaling", "platt_ovr", "scaling_binning"):
        assert beta_cals[req_logits_cal]["status"] == "skipped"
        assert beta_cals[req_logits_cal]["ece"] is None
        assert beta_cals[req_logits_cal]["skip_reason"]

    # Explicit --baseline-model and --baseline-engine flags override auto-selection.
    out_override = tmp_path / "override_out"
    assert (
        rpe.main(
            [
                "--gold", str(gold_path),
                "--splits", str(splits_path),
                "--predictions-dir", str(pred_dir),
                "--qrels", str(qrels_path),
                "--baseline-model", "alpha_neural",
                "--baseline-engine", "alpha_dense",
                "--n-resamples", "50",
                "--out-dir", str(out_override),
            ]
        )
        == 0
    )
    res_ov = json.loads((out_override / "results.json").read_text(encoding="utf-8"))
    assert res_ov["classification"]["baseline_model_used"] == "alpha_neural"
    assert res_ov["retrieval"]["baseline_engine_used"] == "alpha_dense"


def test_paper_figures_escapes_xml_and_latex_special_chars(tmp_path: Path):
    payload = {
        "data_regime": "SYNTHETIC_SMOKE_ONLY",
        "smoke_only": True,
        "retrieval": {
            "summary": [
                {
                    "engine": "eng_<A&B>_100%$#\"'",
                    "n_queries": 10,
                    "recall_at_5": 0.5,
                    "recall_at_5_ci_low": 0.3,
                    "recall_at_5_ci_high": 0.7,
                    "mrr_at_10": None,
                    "mrr_at_10_ci_low": None,
                    "mrr_at_10_ci_high": None,
                    "ndcg_at_10": 0.6,
                    "ndcg_at_10_ci_low": 0.4,
                    "ndcg_at_10_ci_high": 0.8,
                }
            ]
        },
    }
    paths = pf.generate_figures(payload, tmp_path / "esc_figs")
    assert len(paths) == 2
    svg_txt = (tmp_path / "esc_figs" / "retrieval_ablation.svg").read_text(encoding="utf-8")
    tex_txt = (tmp_path / "esc_figs" / "retrieval_ablation.tex").read_text(encoding="utf-8")
    ET.fromstring(svg_txt)
    assert r"eng\_<A\&B>\_100\%\$\#" in tex_txt


def test_run_paper_experiments_rejects_mixed_mode(tmp_path: Path):
    with pytest.raises(ValueError, match="Do not mix --smoke-synthetic"):
        rpe.main(["--smoke-synthetic", "--gold", "g.jsonl", "--splits", "s.json", "--out-dir", str(tmp_path)])


def test_run_paper_experiments_rejects_cal_test_overlap_and_duplicates(tmp_path: Path):
    gold_path = tmp_path / "gold.jsonl"
    splits_path = tmp_path / "splits.json"
    pat.write_jsonl(
        gold_path,
        [
            {"doc_uid": "d1", "category": "Learning", "lang": "en", "extraction_status": "ok"},
            {"doc_uid": "d2", "category": "News", "lang": "en", "extraction_status": "ok"},
        ],
    )
    # Cross-split overlap.
    splits_path.write_text(json.dumps({"splits": {"cal": ["d1"], "test": ["d1", "d2"]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="disjoint"):
        rpe.main(["--gold", str(gold_path), "--splits", str(splits_path), "--out-dir", str(tmp_path / "o1")])

    # Duplicate inside cal.
    splits_path.write_text(json.dumps({"splits": {"cal": ["d1", "d1"], "test": ["d2"]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        rpe.main(["--gold", str(gold_path), "--splits", str(splits_path), "--out-dir", str(tmp_path / "o2")])

    # Duplicate inside test.
    splits_path.write_text(json.dumps({"splits": {"cal": ["d1"], "test": ["d2", "d2"]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        rpe.main(["--gold", str(gold_path), "--splits", str(splits_path), "--out-dir", str(tmp_path / "o3")])


def test_risk_coverage_svg_flips_right_edge_crc_and_bottom_edge_ltt(tmp_path: Path):
    payload = {
        "data_regime": "FROZEN_EVAL",
        "smoke_only": False,
        "risk_coverage_curves": {
            "model": "m1",
            "temperature_t": 1.2,
            "curves": {
                "calibrated_msp": {
                    "coverages": [0.2, 0.4, 0.8, 1.0],
                    "risks": [0.0, 0.0, 0.1, 0.25],
                    "aurc": 0.08,
                }
            },
            "crc_markers": [
                {"alpha": 0.20, "coverage": 0.96, "risk": 0.22, "marginal_risk": 0.21},
            ],
            "ltt_markers": [
                {"alpha": 0.15, "coverage": 0.40, "risk": 0.00},
                {"alpha": 0.20, "coverage": 0.40, "risk": 0.00},
            ],
        },
    }
    pf.generate_figures(payload, tmp_path / "rc_edge")
    svg_txt = (tmp_path / "rc_edge" / "risk_coverage.svg").read_text(encoding="utf-8")
    root = ET.fromstring(svg_txt)
    ns = {"svg": "http://www.w3.org/2000/svg"}
    plot_rect = root.find(".//svg:rect[@fill='#FAFCFE']", ns)
    assert plot_rect is not None
    px0 = float(plot_rect.attrib["x"])
    py0 = float(plot_rect.attrib["y"])
    px1 = px0 + float(plot_rect.attrib["width"])
    py1 = py0 + float(plot_rect.attrib["height"])

    crc_el = next(el for el in root.findall(".//svg:text", ns) if (el.text or "").startswith("CRC α_m="))
    assert crc_el.attrib.get("text-anchor") == "end"
    assert px0 < float(crc_el.attrib["x"]) < px1

    ltt_el = next(el for el in root.findall(".//svg:text", ns) if (el.text or "").startswith("LTT α="))
    # Placed above the marker on the y=0 line (strictly above bottom plot border py1).
    assert float(ltt_el.attrib["y"]) <= py1 - 7.0
    assert py0 < float(ltt_el.attrib["y"]) < py1

    tex_txt = (tmp_path / "rc_edge" / "risk_coverage.tex").read_text(encoding="utf-8")
    assert r"CRC (at cond.\ risk; $\alpha_m$=target)" in tex_txt


def test_run_benchmarks_true_recall_overlap_audit_and_provenance():
    report = rb.run_all_benchmarks(scale_items=120, query_iterations=8)
    env = report["environment"]
    for key in ("python", "sqlite", "numpy_version", "platform", "cpu", "scale_items", "query_iterations", "wal_mode"):
        assert key in env
    assert env["scale_items"] == 120
    assert env["query_iterations"] == 8
    assert env["wal_mode"] is True

    golden = report["golden"]
    assert golden["corpus_size"] == 48
    assert golden["category_counts"]["Other"] == 6
    assert golden["sentiment_counts"] == {"Neutral": 25, "Positive": 15, "Negative": 8}
    assert golden["chargram_v1_via_search_items"] is True

    overlap = golden["cross_lingual_overlap_audit"]
    assert overlap["validator"] == "scripts.paper_retrieval_eval.validate_zero_overlap"
    assert overlap["text_overlap_count"] == 0
    assert overlap["url_overlap_count"] == 2
    slugs = {item["slug"] for item in overlap["url_overlaps"]}
    assert slugs == {"coffee-pourover", "bauhaus-arch"}

    ret = golden["retrieval"]
    for mode in ("fts", "chargram-v1", "semantic", "hybrid"):
        assert ret[mode]["recall_at_5"] <= ret[mode]["hit_at_5"]
        assert ret[mode]["recall_at_10"] <= ret[mode]["hit_at_10"]
    # Because 2 monolingual queries have 2 relevant docs and semantic returns 1, true Recall@5 < Hit@5!
    assert ret["semantic"]["recall_at_5"] < ret["semantic"]["hit_at_5"]
