"""Unit tests for paper_calibration.py, paper_stats.py, and paper_retrieval_eval.py."""
from __future__ import annotations

import itertools
import json
import math
import random
import numpy as np
import pytest

from src.hyh.adaptive_routing import RoutingCalibrationConfig, softmax_temperature
from scripts.paper_calibration import (
    _odir_linear_softmax_obj_grad,
    _vector_scaling_obj_grad_hess,
    adaptive_ece,
    accuracy,
    apgr,
    apply_calibrator,
    apply_extraction_conditioned_temperature_scaling,
    brier_score,
    classwise_ece,
    cpt,
    debiased_ece_l2,
    delta_ibc,
    ece,
    evaluate_routing_policies,
    extract_pareto_frontier,
    fit_cascade_router_gain,
    fit_crc_threshold,
    fit_dirichlet_calibration,
    fit_extraction_conditioned_temperature_scaling,
    fit_isotonic_ovr,
    fit_ltt_conditional_risk_threshold,
    fit_matrix_scaling,
    fit_platt_ovr,
    fit_scaling_binning,
    fit_temperature_scaling,
    fit_tier0_rule_priors,
    fit_vector_scaling,
    interpolate_at_budget,
    macro_f1,
    mce,
    nll,
    pareto_hypervolume_2d,
    per_class_metrics,
    performance_gap_recovered,
    predict_cascade_gain,
    reliability_diagram_bins,
    risk_coverage_curve,
    should_defer_cascade,
    stratified_calibration_report,
    sweep_routing_budgets,
)
from scripts.paper_stats import (
    benjamini_hochberg,
    clopper_pearson_upper,
    cohens_kappa,
    fleiss_kappa,
    holm_bonferroni,
    kappa_bootstrap_ci,
    mcnemar_test,
    paired_bootstrap_ci,
    paired_permutation_test,
    stratified_bootstrap_ci,
    wilcoxon_signed_rank,
)
from scripts.paper_retrieval_eval import (
    ablate_rrf_grid,
    ap_at_k,
    compute_curation_prior,
    compute_linear_fusion,
    compute_reading_depth_prior,
    compute_temporal_decay_prior,
    compute_weighted_rrf,
    evaluate_retrieval_run,
    fuse_cc_tmm,
    fusion_tax_pct,
    hit_at_k,
    hurt_query_rate,
    map_at_k,
    mrr_at_k,
    ndcg_at_k,
    normalize_tmm,
    true_recall_at_k,
    validate_zero_overlap,
)


# --- paper_calibration.py ---


def test_fit_temperature_scaling_recovers_overconfidence() -> None:
    rng = random.Random(123)
    true_temp = 2.5
    logits = []
    labels = []
    for _ in range(300):
        base = [rng.gauss(0.0, 1.0) for _ in range(4)]
        probs = softmax_temperature(base, temperature=1.0)
        u = rng.random()
        cum = 0.0
        y = 3
        for idx, p in enumerate(probs):
            cum += p
            if u <= cum:
                y = idx
                break
        # Multiply logits by true_temp so raw T=1.0 is overconfident.
        logits.append([x * true_temp for x in base])
        labels.append(y)

    temp, nll_before, nll_after, converged, iters = fit_temperature_scaling(logits, labels)
    assert converged is True
    assert iters >= 1
    assert nll_after <= nll_before + 1e-12
    assert 1.8 < temp < 3.4


def test_fit_temperature_scaling_degenerate_and_invalid() -> None:
    # Identical logits across classes -> gradient is 0, stays at T=1.0.
    t, nb, na, conv, iters = fit_temperature_scaling([[1.0, 1.0], [2.0, 2.0]], [0, 1])
    assert conv is True
    assert math.isclose(t, 1.0, abs_tol=1e-9)
    assert math.isclose(nb, na, abs_tol=1e-12)
    assert iters >= 1

    with pytest.raises(ValueError):
        fit_temperature_scaling([], [])
    with pytest.raises(ValueError):
        fit_temperature_scaling([[float("nan"), 0.0]], [0])
    with pytest.raises(ValueError):
        fit_temperature_scaling([[True, 0.0]], [0])
    with pytest.raises(ValueError):
        fit_temperature_scaling([[1.0]], [0])


def test_fit_tier0_rule_priors_beta_smoothing() -> None:
    priors = fit_tier0_rule_priors(
        ["arxiv.org", "arxiv.org", "blog.io", None, ""],
        [True, True, False, True, False],
        alpha=2.0,
        beta=2.0,
    )
    assert math.isclose(priors["arxiv.org"], 4.0 / 6.0, abs_tol=1e-12)
    assert math.isclose(priors["blog.io"], 2.0 / 5.0, abs_tol=1e-12)
    assert set(priors.keys()) == {"arxiv.org", "blog.io"}

    with pytest.raises(ValueError):
        fit_tier0_rule_priors(["a"], [1])  # type: ignore[list-item]


def test_calibration_and_classification_metrics() -> None:
    probs = [[0.9, 0.1], [0.2, 0.8], [0.7, 0.3], [0.4, 0.6]]
    labels = [0, 1, 0, 1]
    assert nll(probs, labels) > 0.0
    assert math.isclose(nll([[1.0, 0.0]], [0]), 0.0, abs_tol=1e-12)
    assert 0.0 < brier_score(probs, labels) < 2.0
    assert math.isclose(brier_score([[1.0, 0.0], [0.0, 1.0]], [0, 1]), 0.0, abs_tol=1e-12)

    assert 0.0 <= ece(probs, labels, n_bins=5) <= 1.0
    assert 0.0 <= adaptive_ece(probs, labels, n_bins=2) <= 1.0
    assert mce(probs, labels, n_bins=5) >= ece(probs, labels, n_bins=5) - 1e-12

    # Exact hand-checked ECE with single bin: mean conf = 0.75, acc = 1.0 -> 0.25.
    assert math.isclose(ece(probs, labels, n_bins=1), 0.25, abs_tol=1e-12)
    # conf == 0.0 lands in bin 0 cleanly.
    assert math.isclose(ece([[0.0, 1.0]], [1], n_bins=10), 0.0, abs_tol=1e-12)

    y_true = [0, 0, 1, 2]
    y_pred = [0, 1, 1, 2]
    assert math.isclose(accuracy(y_true, y_pred), 0.75)
    pcm = per_class_metrics(y_true, y_pred)
    assert math.isclose(pcm[0]["precision"], 1.0)
    assert math.isclose(pcm[0]["recall"], 0.5)
    assert math.isclose(pcm[0]["f1"], 2.0 / 3.0)
    assert math.isclose(macro_f1(y_true, y_pred), (2.0 / 3.0 + 2.0 / 3.0 + 1.0) / 3.0)

    with pytest.raises(ValueError):
        ece([[0.5, 0.6]], [0])
    with pytest.raises(ValueError):
        nll([[float("nan"), 0.0]], [0])


def test_risk_coverage_curve_is_tie_invariant() -> None:
    confs_a = [0.8, 0.8, 0.8, 0.8, 0.5, 0.5]
    corr_a = [True, False, True, False, False, True]
    confs_b = [0.5, 0.8, 0.5, 0.8, 0.8, 0.8]
    corr_b = [True, False, False, True, False, True]

    res_a = risk_coverage_curve(confs_a, corr_a)
    res_b = risk_coverage_curve(confs_b, corr_b)
    assert res_a["points"] == res_b["points"]
    assert math.isclose(res_a["aurc"], res_b["aurc"], abs_tol=1e-15)
    assert math.isclose(res_a["excess_aurc"], res_a["aurc"] - res_a["oracle_aurc"], abs_tol=1e-15)
    # Constant confidence with 50% error rate -> exact AURC == 0.5.
    const = risk_coverage_curve([0.7] * 6, [True, False] * 3)
    assert math.isclose(const["aurc"], 0.5, abs_tol=1e-12)


def test_evaluate_routing_policies_budget_matched_and_pareto() -> None:
    labels = [0, 1, 2, 0, 1, 2, 0, 1, 2, 3]
    logits = [
        [4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (0)
        [0.0, 4.0, 0.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (1)
        [0.0, 0.0, 4.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (2)
        [0.2, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0],  # T1 wrong (1), low conf
        [0.0, 0.1, 0.2, 0.0, 0.0, 0.0, 0.0],  # T1 wrong (2), low conf
        [0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (2)
        [3.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (0)
        [0.0, 3.0, 0.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (1)
        [0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0],  # T1 right (2)
        [0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0],  # T1 right (3)
    ]
    t2_preds = list(labels)
    t0_signals = [{"label": "Entertainment", "rule_key": "good.site"}] + [None] * 9
    cfg = RoutingCalibrationConfig(
        temperature_t1=1.2,
        tau_rule_accept=0.9,
        domain_rule_priors={"good.site": 0.95},
    )
    res = evaluate_routing_policies(
        labels,
        logits,
        t2_preds,
        tier0_signals=t0_signals,
        config=cfg,
        t2_budget_frac=0.2,
        random_seeds=200,
    )
    for key in (
        "rule_only",
        "tier1_only",
        "tier2_only",
        "random",
        "naive_confidence",
        "calibrated_msp",
        "calibrated_margin",
        "calibrated_entropy",
        "calibrated_confidence",
        "oracle",
    ):
        assert key in res

    assert res["tier2_only"]["accuracy"] == 1.0
    assert res["rule_only"]["coverage"] == 0.1
    assert res["random"]["n_seeds"] == 200
    assert res["random"]["accuracy_stats"]["iqr"] >= 0.0
    assert res["calibrated_confidence"]["accuracy"] == 1.0
    assert res["oracle"]["accuracy"] >= res["calibrated_confidence"]["accuracy"]

    pts = [
        {"mean_latency_ms": 1.0, "macro_f1": 0.6},
        {"mean_latency_ms": 1.0, "macro_f1": 0.7},  # dominates 0.6 at same lat
        {"mean_latency_ms": 3.0, "macro_f1": 0.65},  # dominated
        {"mean_latency_ms": 4.0, "macro_f1": 0.9},
        {"mean_latency_ms": 10.0, "macro_f1": 0.95},
    ]
    frontier = extract_pareto_frontier(pts)
    assert frontier == [
        {"mean_latency_ms": 1.0, "macro_f1": 0.7},
        {"mean_latency_ms": 4.0, "macro_f1": 0.9},
        {"mean_latency_ms": 10.0, "macro_f1": 0.95},
    ]
    # Hypervolume vs (12.0, 0.5): (12-1)*(0.7-0.5) + (12-4)*(0.9-0.7) + (12-10)*(0.95-0.9) = 2.2 + 1.6 + 0.1 = 3.9
    hv = pareto_hypervolume_2d(pts, (12.0, 0.5))
    assert math.isclose(hv, 3.9, abs_tol=1e-12)
    assert math.isclose(interpolate_at_budget(frontier, 2.5) or 0.0, 0.8, abs_tol=1e-12)
    assert interpolate_at_budget(frontier, 0.5) is None
    assert interpolate_at_budget(frontier, 12.0) is None


# --- paper_stats.py ---


def test_paired_bootstrap_ci_deterministic_and_paired() -> None:
    y_a = [1.0, 1.0, 1.0, 0.9, 1.0, 0.95, 1.0, 0.9]
    y_b = [0.2, 0.3, 0.1, 0.25, 0.2, 0.15, 0.3, 0.2]
    mean_fn = lambda xs: sum(xs) / len(xs)

    r1 = paired_bootstrap_ci(mean_fn, y_a, y_b, n_resamples=500, seed=7)
    r2 = paired_bootstrap_ci(mean_fn, y_a, y_b, n_resamples=500, seed=7)
    assert r1 == r2
    assert r1["ci_low"] > 0.5
    assert r1["p_value"] < 0.01

    single = paired_bootstrap_ci(mean_fn, y_a, n_resamples=500, seed=7)
    assert single["ci_low"] <= single["estimate"] <= single["ci_high"]

    with pytest.raises(ValueError):
        paired_bootstrap_ci(mean_fn, [], n_resamples=10)
    with pytest.raises(ValueError):
        paired_bootstrap_ci(mean_fn, [1.0], alpha=0.0)


def test_mcnemar_exact_and_edge_cases() -> None:
    # 10 a_only, 0 b_only -> exact two-sided p = 2 * (0.5)^10 = 2/1024
    ca = [True] * 12 + [False] * 3
    cb = [True] * 2 + [False] * 10 + [False] * 3
    res = mcnemar_test(ca, cb)
    assert res["a_only"] == 10
    assert res["b_only"] == 0
    assert math.isclose(res["p_value_exact"], 2.0 / 1024.0, abs_tol=1e-12)
    assert math.isinf(res["odds_ratio"])
    assert math.isclose(res["chi2_cc"], 8.1, abs_tol=1e-12)

    tie = mcnemar_test([True, False], [True, False])
    assert tie["n_discordant"] == 0
    assert tie["p_value_exact"] == 1.0
    assert tie["odds_ratio"] is None

    # Large discordant counts must not overflow.
    big_a = [True] * 600 + [False] * 500
    big_b = [False] * 600 + [True] * 500
    big_res = mcnemar_test(big_a, big_b)
    assert 0.0 < big_res["p_value_exact"] < 0.01

    with pytest.raises(ValueError):
        mcnemar_test([1, 0], [1, 0])  # type: ignore[list-item]


def test_paired_permutation_exact_and_mc() -> None:
    a = [10.0, 8.0, 6.0, 9.0, 7.0, 11.0]
    b = [1.0, 2.0, 1.0, 3.0, 1.0, 2.0]
    res = paired_permutation_test(a, b)
    assert res["exact"] is True
    assert res["n_permutations"] == 64
    # Only all-positive and all-negative sign vectors achieve |sum| == obs_sum -> 2/64.
    assert math.isclose(res["p_value"], 2.0 / 64.0, abs_tol=1e-12)

    # Cross-check against brute-force enumeration on mixed signs.
    x = [3.0, 1.0, 4.0, 2.0, 5.0]
    y = [2.0, 3.0, 1.0, 2.0, 2.0]
    diffs = [u - v for u, v in zip(x, y)]
    obs = abs(sum(diffs))
    cnt = sum(
        1
        for signs in itertools.product((-1.0, 1.0), repeat=len(diffs))
        if abs(sum(s * d for s, d in zip(signs, diffs))) >= obs - 1e-12
    )
    perm_res = paired_permutation_test(x, y)
    assert math.isclose(perm_res["p_value"], cnt / 32.0, abs_tol=1e-12)

    # n > 16 uses Monte Carlo + Phipson-Smyth.
    mc = paired_permutation_test([float(i + 5) for i in range(18)], [float(i) for i in range(18)], n_perm=500, seed=1)
    assert mc["exact"] is False
    assert mc["p_value"] == 1.0 / 501.0

    # All-zero differences -> p = 1.0.
    zero = paired_permutation_test([1.0, 2.0], [1.0, 2.0])
    assert zero["p_value"] == 1.0


def test_cohens_and_fleiss_kappa_degenerate_returns_none() -> None:
    perfect = cohens_kappa(["a", "b", "c", "a"], ["a", "b", "c", "a"])
    assert math.isclose(perfect["kappa"], 1.0, abs_tol=1e-12)

    # Degenerate p_e == 1.0 MUST return None, never 0.0 or NaN.
    degen_c = cohens_kappa(["a", "a", "a"], ["a", "a", "a"])
    assert degen_c["p_e"] == 1.0
    assert degen_c["kappa"] is None

    # Weighted kappa on ordinal ratings.
    lin = cohens_kappa([0, 1, 2, 3, 2], [0, 1, 3, 3, 1], weights="linear")
    quad = cohens_kappa([0, 1, 2, 3, 2], [0, 1, 3, 3, 1], weights="quadratic")
    assert 0.0 < lin["kappa"] < 1.0
    assert 0.0 < quad["kappa"] < 1.0

    # Fleiss degenerate p_e == 1.0 -> None.
    degen_f = fleiss_kappa([[4, 0, 0], [4, 0, 0], [4, 0, 0]])
    assert degen_f["p_e"] == 1.0
    assert degen_f["kappa"] is None

    # Classic textbook Fleiss example.
    classic = fleiss_kappa(
        [
            [0, 0, 0, 0, 14],
            [0, 2, 6, 4, 2],
            [0, 0, 3, 5, 6],
            [0, 3, 9, 2, 0],
            [2, 2, 8, 1, 1],
            [7, 7, 0, 0, 0],
            [3, 2, 6, 3, 0],
            [2, 5, 3, 2, 2],
            [6, 5, 2, 1, 0],
            [0, 2, 2, 3, 7],
        ]
    )
    assert math.isclose(classic["kappa"], 0.210, abs_tol=1e-3)

    with pytest.raises(ValueError):
        fleiss_kappa([[True, 1]])
    with pytest.raises(ValueError):
        fleiss_kappa([[2, 1], [1, 1]])


def test_holm_bonferroni_exact() -> None:
    adj = holm_bonferroni([0.01, 0.04, 0.03, 0.005])
    assert [round(x, 6) for x in adj] == [0.03, 0.06, 0.06, 0.02]

    with pytest.raises(ValueError):
        holm_bonferroni([0.1, 1.2])
    with pytest.raises(ValueError):
        holm_bonferroni([float("nan")])


# --- paper_retrieval_eval.py ---


def test_reading_depth_and_curation_priors() -> None:
    # Missing/unmeasured telemetry -> exact neutral 0.0.
    assert compute_reading_depth_prior(None, None) == 0.0
    assert compute_reading_depth_prior(50_000, None) == 0.0
    assert compute_reading_depth_prior(None, 80.0) == 0.0

    bounce = compute_reading_depth_prior(5_000, 10.0, revisit_count=0)
    deep = compute_reading_depth_prior(200_000, 90.0, revisit_count=2)
    assert -1.0 <= bounce < 0.0 < deep <= 1.0

    assert compute_curation_prior(starred=True) == 1.0
    assert compute_curation_prior(digestion_override="deep") == 1.0
    assert compute_curation_prior(digestion_override="dismissed") == -1.0
    assert compute_curation_prior(starred=True, digestion_override="dismissed") == -1.0
    assert compute_curation_prior() == 0.0

    with pytest.raises(ValueError):
        compute_reading_depth_prior(True, 50.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        compute_reading_depth_prior(1000, 120.0)
    with pytest.raises(ValueError):
        compute_curation_prior(digestion_override="invalid")


def test_weighted_rrf_modes_and_clamp() -> None:
    l1 = ["d1", "d2", "d3"]
    l2 = ["d2", "d1", "d4"]
    fused_base = compute_weighted_rrf([l1, l2], [1.0, 1.0], k=60.0)
    assert fused_base[0][0] in {"d1", "d2"}

    # Prior boosts d3 above d1 in multiplicative mode; dismissed d2 clamps to 0.0.
    fused_mult = compute_weighted_rrf(
        [l1, l2],
        [1.0, 1.0],
        depth_priors={"d3": 1.0},
        curation_priors={"d2": -1.0},
        alpha=2.0,
        beta=2.0,
        mode="multiplicative",
    )
    scores_m = dict(fused_mult)
    assert scores_m["d2"] == 0.0
    assert fused_mult[0][0] == "d3"

    # Additive mode also clamps negative totals to 0.0.
    fused_add = compute_weighted_rrf(
        [l1],
        [1.0],
        curation_priors={"d1": -1.0},
        beta=5.0,
        mode="additive",
    )
    assert dict(fused_add)["d1"] == 0.0

    with pytest.raises(ValueError):
        compute_weighted_rrf([["d1", "d1"]], [1.0])
    with pytest.raises(ValueError):
        compute_weighted_rrf([l1], [1.0], mode="invalid")


def test_ir_metrics_exact() -> None:
    ret = ["d1", "d2", "d3", "d4"]
    rel = {"d2", "d4"}
    assert math.isclose(true_recall_at_k(ret, rel, 2) or 0.0, 0.5)
    assert math.isclose(true_recall_at_k(ret, rel, 4) or 0.0, 1.0)
    assert true_recall_at_k(ret, set(), 3) is None
    assert hit_at_k(ret, rel, 1) == 0.0
    assert hit_at_k(ret, rel, 2) == 1.0
    assert math.isclose(mrr_at_k(ret, rel, 4) or 0.0, 0.5)
    assert math.isclose(ap_at_k(ret, rel, 4) or 0.0, (0.5 + 0.5) / 2.0)
    assert math.isclose(map_at_k({"q1": ret}, {"q1": rel}, 4) or 0.0, 0.5)

    graded = {"d1": 0.0, "d2": 3.0, "d3": 1.0, "d4": 0.0}
    expected_dcg = (7.0 / math.log2(3)) + (1.0 / math.log2(4))
    expected_idcg = (7.0 / math.log2(2)) + (1.0 / math.log2(3))
    assert math.isclose(ndcg_at_k(ret, graded, 4) or 0.0, expected_dcg / expected_idcg, abs_tol=1e-12)
    assert ndcg_at_k(ret, {"d1": 0.0}, 2) is None

    summary = evaluate_retrieval_run(
        {"q1": ret, "q2": ["d1"]},
        {"q1": rel, "q2": set()},
        ks=(2, 4),
    )
    assert summary["by_k"][2]["n_queries_evaluated"] == 1
    assert math.isclose(summary["by_k"][4]["recall@4"], 1.0)


def test_validate_zero_overlap_all_three_fields_and_url_decoding() -> None:
    clean = validate_zero_overlap(
        "quantum entanglement notes",
        {
            "title": "Coffee Brewing Rituals",
            "text": "Water temperature and grind uniformity shape cup clarity.",
            "url": "https://example.org/drinks/pour_over",
        },
    )
    assert clean["is_clean"] is True
    assert clean["has_overlap"] is False

    # Substring leak in URL (66coffee01)
    coffee_leak = validate_zero_overlap(
        "morning coffee recipe",
        {"title": "Brew", "text": "Grind beans", "url": "https://example.org/66coffee01"},
    )
    assert coffee_leak["has_overlap"] is True
    assert "coffee" in coffee_leak["overlaps"]["url"]["ascii_tokens"]

    # Underscore + double-URL-encoded leak (Bauhaus_Architecture)
    bauhaus_leak = validate_zero_overlap(
        "bauhaus modernism",
        {
            "title": "Design History",
            "text": "Geometric forms",
            "url": "https://wiki.example/Bauhaus%255FArchitecture",
        },
    )
    assert bauhaus_leak["has_overlap"] is True
    assert bauhaus_leak["decoded_url"] == "https://wiki.example/Bauhaus_Architecture"
    assert "bauhaus" in bauhaus_leak["overlaps"]["url"]["ascii_tokens"]

    # Substring leak of len>=4 without delimiter
    sub_leak = validate_zero_overlap(
        "espresso",
        {"title": "myespressonotes", "text": "", "url": ""},
    )
    assert sub_leak["has_overlap"] is True
    assert "espresso" in sub_leak["overlaps"]["title"]["ascii_substrings"]

    # CJK unigram/bigram/trigram leak across text
    cjk_leak = validate_zero_overlap(
        "深度阅读习惯",
        {"title": "慢生活", "text": "培养深度阅读能力", "url": ""},
    )
    assert cjk_leak["has_overlap"] is True
    assert "深度阅" in cjk_leak["overlaps"]["text"]["cjk_trigrams"]
    assert "阅读" in cjk_leak["overlaps"]["text"]["cjk_bigrams"]
    assert "读" in cjk_leak["overlaps"]["text"]["cjk_unigrams"]


# --- Dept R3-1 Extended Tests ---


def _synthetic_multiclass_data(n: int = 240, k: int = 4, seed: int = 99) -> tuple[list[list[float]], list[int]]:
    rng = random.Random(seed)
    base_scales = [2.2, 1.5, 2.8, 1.8, 2.0, 2.5, 1.6]
    base_biases = [0.6, -0.4, 0.3, -0.5, 0.2, -0.3, 0.1]
    scales = [base_scales[c % len(base_scales)] for c in range(k)]
    biases = [base_biases[c % len(base_biases)] for c in range(k)]
    logits: list[list[float]] = []
    labels: list[int] = []
    for _ in range(n):
        base = [rng.gauss(0.0, 1.0) for _ in range(k)]
        probs = softmax_temperature(base, 1.0)
        u = rng.random()
        cum = 0.0
        y = k - 1
        for idx, p in enumerate(probs):
            cum += p
            if u <= cum:
                y = idx
                break
        logits.append([scales[c] * base[c] + biases[c] for c in range(k)])
        labels.append(y)
    return logits, labels


def test_vector_and_odir_gradients_finite_difference() -> None:
    logits = [[1.2, -0.3, 0.7], [-0.5, 2.1, -1.0], [0.4, 0.2, 1.5], [1.8, -1.2, 0.1]]
    labels = [0, 1, 2, 0]
    k = 3
    eps = 1e-6

    # Vector scaling gradient + Hessian finite-difference checks.
    vs_params = [1.1, 0.9, 1.3, 0.2, -0.1, 0.05]
    _, vs_grad, vs_hess = _vector_scaling_obj_grad_hess(vs_params, logits, labels, k, 0.05, need_hess=True)
    assert vs_hess is not None
    for j in range(len(vs_params)):
        p_plus = list(vs_params)
        p_minus = list(vs_params)
        p_plus[j] += eps
        p_minus[j] -= eps
        fp, gp, _ = _vector_scaling_obj_grad_hess(p_plus, logits, labels, k, 0.05)
        fm, gm, _ = _vector_scaling_obj_grad_hess(p_minus, logits, labels, k, 0.05)
        fd_g = (fp - fm) / (2.0 * eps)
        assert math.isclose(vs_grad[j], fd_g, rel_tol=1e-6, abs_tol=1e-6)
        for i in range(len(vs_params)):
            fd_h = (gp[i] - gm[i]) / (2.0 * eps)
            assert math.isclose(vs_hess[i][j], fd_h, rel_tol=1e-5, abs_tol=1e-5)

    # ODIR matrix scaling & Dirichlet calibration gradient checks.
    probs = [list(softmax_temperature(row, 1.0)) for row in logits]
    log_feats = [[math.log(max(p, 1e-12)) for p in row] for row in probs]
    odir_params = [0.9, 0.1, -0.05, 0.08, 1.1, -0.02, -0.04, 0.06, 0.85, 0.1, -0.2, 0.05]
    for feats in (logits, log_feats):
        _, grad = _odir_linear_softmax_obj_grad(odir_params, feats, labels, k, 0.1, 0.02, l2_diag=0.01)
        for j in range(len(odir_params)):
            p_plus = list(odir_params)
            p_minus = list(odir_params)
            p_plus[j] += eps
            p_minus[j] -= eps
            fp, _ = _odir_linear_softmax_obj_grad(p_plus, feats, labels, k, 0.1, 0.02, l2_diag=0.01)
            fm, _ = _odir_linear_softmax_obj_grad(p_minus, feats, labels, k, 0.1, 0.02, l2_diag=0.01)
            fd_g = (fp - fm) / (2.0 * eps)
            assert math.isclose(grad[j], fd_g, rel_tol=1e-6, abs_tol=1e-6)


def test_all_new_calibrators_and_dispatcher() -> None:
    logits, labels = _synthetic_multiclass_data(n=240, k=4, seed=42)
    probs = [list(softmax_temperature(row, 1.0)) for row in logits]

    # TemperatureScalingResult works with apply_calibrator.
    ts = fit_temperature_scaling(logits, labels)
    ts_probs = apply_calibrator(ts, np.array(logits))
    assert len(ts_probs) == len(logits)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in ts_probs)

    vs = fit_vector_scaling(logits, labels, l2_reg=1e-2)
    assert vs["calibrator_type"] == "vector_scaling"
    assert vs["converged"] is True
    assert vs["val_nll_after"] <= vs["val_nll_before"] + 1e-12
    assert all(s > 0.0 for s in vs["scales"])
    vs_p = apply_calibrator(vs, logits)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in vs_p)

    ms = fit_matrix_scaling(logits, labels, l2_offdiag=1e-1, l2_bias=1e-2)
    assert ms["calibrator_type"] == "matrix_scaling"
    assert ms["val_nll_after"] <= ms["val_nll_before"] + 1e-12
    ms_p = apply_calibrator(ms, logits)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in ms_p)

    dc = fit_dirichlet_calibration(probs, labels, l2_offdiag=1e-2, l2_bias=1e-2)
    assert dc["calibrator_type"] == "dirichlet_calibration"
    assert dc["val_nll_after"] <= dc["val_nll_before"] + 1e-12
    assert "small_sample_warning" not in dc  # n=240 >= 5 * 4^2 = 80
    dc_p = apply_calibrator(dc, np.array(probs))
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in dc_p)

    # Small sample (n=20 < 5 * 4^2 = 80) emits warning flag & note without breaking math.
    dc_small = fit_dirichlet_calibration(probs[:20], labels[:20], l2_offdiag=1e-2, l2_bias=1e-2)
    assert dc_small["small_sample_warning"] is True
    assert "l2_diag" in dc_small["small_sample_note"]
    assert "max_iter" in dc_small["small_sample_note"]
    assert dc_small["val_nll_after"] <= dc_small["val_nll_before"] + 1e-12

    platt = fit_platt_ovr(logits, labels)
    assert platt["calibrator_type"] == "platt_ovr"
    assert platt["iterations"] >= 4
    assert platt["val_nll_after"] < platt["val_nll_before"]
    pl_p = apply_calibrator(platt, logits)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in pl_p)

    iso = fit_isotonic_ovr(probs, labels)
    assert iso["calibrator_type"] == "isotonic_ovr"
    assert iso["converged"] is True
    iso_p = apply_calibrator(iso, probs)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in iso_p)

    # All-zero isotonic row flagging + safe uniform fallback.
    toy_scores = [[-10.0, -10.0], [10.0, -10.0], [-10.0, 10.0]]
    toy_labels = [0, 0, 1]
    iso_zero = fit_isotonic_ovr(toy_scores, toy_labels)
    assert iso_zero["n_zero_rows"] == 0 or all(
        math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in apply_calibrator(iso_zero, toy_scores)
    )
    # Explicit all-zero case: class 0 only positive at score=10, class 1 only positive at score=10.
    z_scores = [[-5.0, -5.0], [10.0, -5.0], [-5.0, 10.0]]
    z_labels = [0, 0, 1]
    z_iso = fit_isotonic_ovr(z_scores, z_labels)
    # Force an all-zero row test directly via extreme low input.
    ext_zero = apply_calibrator(
        {
            "calibrator_type": "isotonic_ovr",
            "models": [
                {"x_min": [0.0, 1.0], "x_max": [0.0, 1.0], "values": [0.0, 1.0]},
                {"x_min": [0.0, 1.0], "x_max": [0.0, 1.0], "values": [0.0, 1.0]},
            ],
        },
        [[-1.0, -1.0]],
    )
    assert ext_zero == [[0.5, 0.5]]
    assert z_iso["input_kind"] == "scores"

    # Explicit zero row in training set gets flagged.
    z_train = fit_isotonic_ovr([[-5.0, -5.0, -5.0], [5.0, -5.0, -5.0], [-5.0, 5.0, -5.0], [-5.0, -5.0, 5.0]], [1, 0, 1, 2])
    assert isinstance(z_train["n_zero_rows"], int)

    sb = fit_scaling_binning(logits, labels, n_bins=8)
    assert sb["calibrator_type"] == "scaling_binning"
    assert sb["n_bins_effective"] <= 8
    sb_p = apply_calibrator(sb, logits)
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-9) for r in sb_p)

    with pytest.raises(ValueError):
        apply_calibrator({"calibrator_type": "unknown"}, logits)


def test_classwise_debiased_reliability_and_stratified_metrics() -> None:
    probs = [[0.8, 0.2], [0.9, 0.1], [0.3, 0.7], [0.2, 0.8]]
    labels = [0, 1, 1, 1]
    # Single bin hand-check:
    # class 0 probs [0.8, 0.9, 0.3, 0.2], mean=0.55; y0=[1,0,0,0], mean=0.25 -> |0.25-0.55|=0.30
    # class 1 probs [0.2, 0.1, 0.7, 0.8], mean=0.45; y1=[0,1,1,1], mean=0.75 -> |0.75-0.45|=0.30
    assert math.isclose(classwise_ece(probs, labels, n_bins=1, adaptive=False), 0.30, abs_tol=1e-12)
    assert math.isclose(classwise_ece(probs, labels, n_bins=2, adaptive=True), 0.30, abs_tol=1e-12)

    # Debiased L2 ECE hand-check with 1 bin:
    # top1 confs = [0.8, 0.9, 0.7, 0.8], mean_conf=0.80
    # correct    = [True, False, True, True], mean_acc=0.75
    # plugin = (0.75 - 0.80)^2 = 0.0025; bias = 0.75*0.25/3 = 0.0625 -> clamped to 0.0.
    assert debiased_ece_l2(probs, labels, n_bins=1) == 0.0
    # Perfectly wrong single bin -> positive debiased error.
    bad_probs = [[0.9, 0.1], [0.9, 0.1], [0.9, 0.1], [0.9, 0.1]]
    bad_labels = [1, 1, 1, 1]
    assert math.isclose(debiased_ece_l2(bad_probs, bad_labels, n_bins=1), 0.9, abs_tol=1e-12)

    # Empty bins in reliability_diagram_bins MUST be None, never 0.0.
    bins = reliability_diagram_bins(probs, labels, n_bins=10, adaptive=False)
    assert len(bins) == 10
    empty_bins = [b for b in bins if b["count"] == 0]
    assert len(empty_bins) > 0
    for eb in empty_bins:
        assert eb["mean_conf"] is None
        assert eb["mean_acc"] is None
        assert eb["gap"] is None
    non_empty = [b for b in bins if b["count"] > 0]
    assert all(math.isclose(b["gap"], b["mean_acc"] - b["mean_conf"], abs_tol=1e-12) for b in non_empty)

    rep = stratified_calibration_report(probs, labels, ["en", "en", "zh", "zh"], n_bins=5)
    assert set(rep.keys()) == {"en", "zh"}
    for st in ("en", "zh"):
        assert rep[st]["n"] == 2
        for key in ("nll", "brier", "ece", "adaptive_ece", "classwise_ece", "mce", "aurc", "excess_aurc"):
            assert key in rep[st]
            assert math.isfinite(rep[st][key])


def test_crc_and_ltt_risk_control_exact() -> None:
    scores = [0.95, 0.90, 0.85, 0.80, 0.70, 0.60, 0.50, 0.40, 0.30, 0.20]
    errors = [0, 0, 0, 1, 0, 1, 1, 1, 1, 1]
    n = len(scores)
    # With B=1.0, alpha=0.20:
    # tau=0.80 -> accepted 4, err=1 -> CRC = (1 + 1)/11 = 0.1818 <= 0.20
    # tau=0.70 -> accepted 5, err=1 -> CRC = (1 + 1)/11 = 0.1818 <= 0.20
    # tau=0.60 -> accepted 6, err=2 -> CRC = (2 + 1)/11 = 0.2727 > 0.20 -> stop!
    crc = fit_crc_threshold(scores, errors, alpha=0.20, loss_bound=1.0)
    assert crc["feasible"] is True
    assert math.isclose(crc["threshold"], 0.70, abs_tol=1e-12)
    assert crc["n_accepted"] == 5
    assert math.isclose(crc["crc_upper_risk"], 2.0 / 11.0, abs_tol=1e-12)
    assert math.isclose(crc["empirical_marginal_risk"], 1.0 / 10.0, abs_tol=1e-12)

    # Infeasible when B/(n+1) > alpha.
    infeas = fit_crc_threshold([0.9, 0.8], [0, 0], alpha=0.1, loss_bound=1.0)
    assert infeas["feasible"] is False
    assert math.isinf(infeas["threshold"])

    # LTT fixed-sequence testing with exact Clopper-Pearson upper bound.
    ltt_scores = [1.0 - 0.01 * i for i in range(40)]
    ltt_errors = [0] * 30 + [1] * 10
    ltt = fit_ltt_conditional_risk_threshold(ltt_scores, ltt_errors, alpha=0.15, delta=0.05)
    assert ltt["feasible"] is True
    assert ltt["ucb_risk"] <= 0.15
    # Verify exact match with clopper_pearson_upper.
    n_acc = ltt["n_accepted"]
    k_acc = sum(e for s, e in zip(ltt_scores, ltt_errors) if s >= ltt["threshold"])
    assert math.isclose(ltt["ucb_risk"], clopper_pearson_upper(k_acc, n_acc, 0.05), abs_tol=1e-12)
    # Stopped at next lower threshold.
    assert ltt["stopped_at_threshold"] is not None
    assert ltt["stopped_at_threshold"] < ltt["threshold"]


def test_routing_energy_per_item_cascade_gain_and_budget_sweep() -> None:
    logits, labels = _synthetic_multiclass_data(n=50, k=7, seed=11)
    t2_preds = list(labels)
    cfg = RoutingCalibrationConfig(temperature_t1=1.8, uncertainty_fn="energy")
    res = evaluate_routing_policies(
        labels,
        logits,
        t2_preds,
        config=cfg,
        t2_budget_frac=0.2,
        return_per_item=True,
        random_seeds=20,
    )
    assert "raw_energy" in res
    assert "calibrated_energy" in res
    assert res["calibrated_confidence"]["policy"] == "calibrated_confidence"
    assert res["calibrated_confidence"]["accuracy"] == res["calibrated_energy"]["accuracy"]
    assert len(res["calibrated_energy"]["per_item"]) == 50
    for item in res["calibrated_energy"]["per_item"]:
        assert set(item.keys()) == {"correct", "tier", "latency_ms", "pred"}
        assert isinstance(item["correct"], bool)
    assert res["random"]["per_item"] is None

    # Cascade router gain (monotone non-increasing net gain with certainty).
    c_scores = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    t1_ok = [False, False, True, False, False, True, True, False, True, True]
    t2_ok = [True, True, True, True, False, True, True, True, True, True]
    router = fit_cascade_router_gain(c_scores, t1_ok, t2_ok, n_bins=5)
    gains = router["bin_gains"]
    assert all(gains[i] >= gains[i + 1] - 1e-12 for i in range(len(gains) - 1))
    assert predict_cascade_gain(router, 0.05) >= predict_cascade_gain(router, 0.95)
    assert should_defer_cascade(router, 0.05, gamma=0.1, c2=1.0) is True
    assert should_defer_cascade(router, 0.95, gamma=10.0, c2=1.0) is False

    sweep = sweep_routing_budgets(
        labels,
        logits,
        t2_preds,
        config=cfg,
        random_seeds=10,
    )
    assert sweep["budgets"] == [0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0]
    assert "calibrated_energy" in sweep["hypervolume_by_policy"]
    assert sweep["global_hypervolume"] >= 0.0


def test_wilcoxon_clopper_stratified_bh_and_kappa_ci() -> None:
    # Exact Wilcoxon textbook values for n=6, no ties:
    # W=0 -> 2/64 = 0.03125; W=1 -> 4/64 = 0.0625; W=2 -> 8/64 = 0.125
    w0 = wilcoxon_signed_rank([10, 9, 8, 7, 6, 5], [1, 2, 3, 4, 5, 3])
    assert w0["exact"] is True
    assert w0["statistic"] == 0.0
    assert math.isclose(w0["p_value"], 2.0 / 64.0, abs_tol=1e-12)

    w1 = wilcoxon_signed_rank([1.0, 10.0, 11.0, 12.0, 13.0, 14.0], [2.0, 2.0, 2.0, 2.0, 2.0, 2.0])
    assert w1["exact"] is True
    assert w1["statistic"] == 1.0
    assert math.isclose(w1["p_value"], 4.0 / 64.0, abs_tol=1e-12)

    # Ties fall back to tie-corrected normal approx.
    w_ties = wilcoxon_signed_rank([2, 2, 4, 6, 8, 10], [1, 1, 2, 3, 4, 5])
    assert w_ties["exact"] is False
    assert w_ties["has_ties"] is True
    assert 0.0 < w_ties["p_value"] < 0.1

    # Pratt zero method handles zero diffs.
    w_pratt = wilcoxon_signed_rank([1, 2, 3, 5, 8, 13], [1, 2, 3, 4, 5, 6], zero_method="pratt")
    assert w_pratt["exact"] is False
    assert w_pratt["n_zero"] == 3

    # Clopper-Pearson exact edge cases and interior inversion check.
    assert clopper_pearson_upper(10, 10, 0.05) == 1.0
    assert math.isclose(clopper_pearson_upper(0, 20, 0.05), 1.0 - 0.05 ** (1.0 / 20.0), abs_tol=1e-14)
    for k_val, n_val in ((1, 20), (3, 30), (18, 25), (45, 50)):
        u = clopper_pearson_upper(k_val, n_val, 0.05)
        cdf = sum(math.comb(n_val, j) * (u ** j) * ((1.0 - u) ** (n_val - j)) for j in range(k_val + 1))
        assert math.isclose(cdf, 0.05, abs_tol=1e-10)

    # Stratified bootstrap preserves exact stratum sizes on every draw.
    strata = ["en"] * 6 + ["zh"] * 4
    vals_a = [1.0] * 6 + [0.5] * 4
    vals_b = [0.5] * 6 + [0.5] * 4
    seen_len = set()

    def _mean_len(xs: list[float]) -> float:
        seen_len.add(len(xs))
        return sum(xs) / len(xs)

    sb = stratified_bootstrap_ci(_mean_len, vals_a, strata, vals_b, n_resamples=300, seed=5)
    assert seen_len == {10}
    assert sb["strata_counts"] == {"en": 6, "zh": 4}
    assert math.isclose(sb["delta"], 0.3, abs_tol=1e-12)
    assert math.isclose(sb["ci_low"], 0.3, abs_tol=1e-12)
    assert math.isclose(sb["ci_high"], 0.3, abs_tol=1e-12)

    # Benjamini-Hochberg textbook check.
    bh = benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
    assert [round(x, 6) for x in bh] == [0.02, 0.04, 0.04, 0.02]

    # Kappa bootstrap explicitly counts skipped degenerate draws.
    la = ["a"] * 9 + ["b"]
    lb = ["a"] * 9 + ["b"]
    kci = kappa_bootstrap_ci(la, lb, n_resamples=400, seed=13)
    assert kci["n_skipped_degenerate"] > 0
    assert kci["n_valid"] + kci["n_skipped_degenerate"] == 400
    assert kci["ci_low"] == 1.0 and kci["ci_high"] == 1.0

    all_degen = kappa_bootstrap_ci(["a"] * 5, ["a"] * 5, n_resamples=50, seed=1)
    assert all_degen["kappa"] is None
    assert all_degen["ci_low"] is None
    assert all_degen["ci_high"] is None
    assert all_degen["n_skipped_degenerate"] == 50


def test_temporal_decay_length_depth_linear_fusion_and_ablation() -> None:
    day_ms = 86_400_000.0
    q_ts = 100.0 * day_ms
    assert compute_temporal_decay_prior(None, q_ts) == 0.0
    assert math.isclose(compute_temporal_decay_prior(q_ts, q_ts), 1.0, abs_tol=1e-12)
    assert math.isclose(compute_temporal_decay_prior(q_ts - 30.0 * day_ms, q_ts, half_life_days=30.0), 0.5, abs_tol=1e-12)
    assert compute_temporal_decay_prior(q_ts - 1e6 * day_ms, q_ts, half_life_days=10.0) == 0.0
    with pytest.raises(ValueError, match="Temporal leakage"):
        compute_temporal_decay_prior(q_ts + 1.0, q_ts)

    # Length-normalized reading depth prior (experimental).
    assert compute_reading_depth_prior(None, 50.0, doc_char_len=500, lang="en") == 0.0
    short_en = compute_reading_depth_prior(30_000, 80.0, doc_char_len=400, lang="en")
    long_en = compute_reading_depth_prior(30_000, 80.0, doc_char_len=8000, lang="en")
    assert short_en > long_en
    zh_score = compute_reading_depth_prior(60_000, 80.0, doc_char_len=1000, lang="zh")
    en_score = compute_reading_depth_prior(60_000, 80.0, doc_char_len=1000, lang="en")
    assert zh_score < en_score  # CJK chars carry higher information density -> longer expected read time.

    # Recency prior in weighted RRF.
    fused_rec = compute_weighted_rrf(
        [["old", "new"]],
        [1.0],
        recency_priors={"old": 0.0, "new": 1.0},
        gamma=0.5,
        mode="multiplicative",
    )
    assert fused_rec[0][0] == "new"

    # Linear fusion norms and CombSUM vs CombMNZ.
    m1 = {"d1": 10.0, "d2": 6.0, "d3": 0.0}
    m2 = {"d2": 20.0, "d4": 10.0, "d5": 0.0}
    csum = dict(compute_linear_fusion([m1, m2], [1.0, 1.0], norm="minmax", comb_mode="sum"))
    cmnz = dict(compute_linear_fusion([m1, m2], [1.0, 1.0], norm="minmax", comb_mode="mnz"))
    assert math.isclose(csum["d2"], 1.6, abs_tol=1e-12)
    assert math.isclose(cmnz["d2"], 3.2, abs_tol=1e-12)
    assert math.isclose(cmnz["d1"], 1.0, abs_tol=1e-12)

    cz = compute_linear_fusion([m1, m2], [0.5, 0.5], norm="zscore")
    cl2 = compute_linear_fusion([m1, m2], [0.5, 0.5], norm="l2")
    assert cz[0][0] == "d2" and cl2[0][0] == "d2"
    with pytest.raises(ValueError, match="non-negative normalization"):
        compute_linear_fusion([m1, m2], [0.5, 0.5], norm="zscore", comb_mode="mnz")
    # Constant score map maps to 0.0 cleanly.
    const_f = dict(compute_linear_fusion([{"a": 5.0, "b": 5.0}], [1.0], norm="minmax"))
    assert const_f == {"a": 0.0, "b": 0.0}

    # ablate_rrf_grid dev-tuned + locked test + leave-one-prior-out.
    dev_q = {"q1": [["d1", "d2", "d3"], ["d2", "d1", "d3"]]}
    dev_rel = {"q1": {"d3"}}
    dev_dp = {"q1": {"d3": 1.0, "d1": -1.0, "d2": -1.0}}
    test_q = {"q2": [["x1", "x2", "x3"], ["x1", "x2", "x3"]]}
    test_rel = {"q2": {"x3"}}
    test_dp = {"q2": {"x3": 1.0, "x1": -1.0, "x2": -1.0}}
    abl = ablate_rrf_grid(
        dev_q,
        dev_rel,
        test_q,
        test_rel,
        weights=[1.0, 1.0],
        dev_depth_priors=dev_dp,
        test_depth_priors=test_dp,
        k_grid=(60.0,),
        alpha_grid=(0.0, 1.0),
        beta_grid=(0.0,),
        gamma_grid=(0.0,),
        metric_k=1,
        selection_metric="ndcg",
        eval_ks=(1, 3),
    )
    assert abl["best_params"]["alpha"] == 1.0
    assert set(abl["leave_one_prior_out"].keys()) == {"full", "no_depth", "no_curation", "no_recency", "base_rrf"}
    assert abl["test_eval"]["by_k"][1]["ndcg@1"] == 1.0
    assert abl["leave_one_prior_out"]["no_depth"]["eval"]["by_k"][1]["ndcg@1"] == 0.0


def test_normalize_tmm_and_fuse_cc_tmm() -> None:
    # BM25 (m_t=0.0): phi_TMM(s) = (s - 0) / (10 - 0)
    bm25_norm = normalize_tmm({"d1": 10.0, "d2": 4.0, "d3": 0.0, "d4": None, "d5": float("nan"), "d6": float("inf")}, 0.0)
    assert set(bm25_norm.keys()) == {"d1", "d2", "d3"}
    assert math.isclose(bm25_norm["d1"], 1.0, abs_tol=1e-12)
    assert math.isclose(bm25_norm["d2"], 0.4, abs_tol=1e-12)
    assert math.isclose(bm25_norm["d3"], 0.0, abs_tol=1e-12)

    # Cosine (m_t=-1.0): phi_TMM(s) = (s + 1) / (0.6 + 1)
    cos_norm = normalize_tmm({"d1": 0.6, "d2": -0.2, "d3": -1.0}, -1.0)
    assert math.isclose(cos_norm["d1"], 1.0, abs_tol=1e-12)
    assert math.isclose(cos_norm["d2"], 0.5, abs_tol=1e-12)
    assert math.isclose(cos_norm["d3"], 0.0, abs_tol=1e-12)

    # Explicit theoretical_max overrides observed running max.
    fixed_norm = normalize_tmm({"d1": 0.2, "d2": -0.4}, -1.0, theoretical_max=1.0)
    assert math.isclose(fixed_norm["d1"], 0.6, abs_tol=1e-12)
    assert math.isclose(fixed_norm["d2"], 0.3, abs_tol=1e-12)

    # Constant scores strictly above m_t normalize cleanly to 1.0.
    assert normalize_tmm({"a": 5.0, "b": 5.0}, 0.0) == {"a": 1.0, "b": 1.0}

    # Empty, all-missing/non-finite, and constant-at-m_t (zero denom) return {} (never invent 0.0).
    assert normalize_tmm({}, 0.0) == {}
    assert normalize_tmm({"a": None, "b": float("nan"), "c": float("-inf")}, 0.0) == {}
    assert normalize_tmm({"a": 0.0, "b": 0.0}, 0.0) == {}
    assert normalize_tmm({"a": -1.0, "b": -1.0}, -1.0) == {}
    assert normalize_tmm({"a": 0.0}, 0.0, theoretical_max=0.0) == {}

    # Strict validation for out-of-bound scores and bool/invalid inputs.
    with pytest.raises(ValueError, match="below theoretical_min"):
        normalize_tmm({"a": -0.1, "b": 1.0}, 0.0)
    with pytest.raises(ValueError, match="exceeds theoretical_max"):
        normalize_tmm({"a": 1.2}, 0.0, theoretical_max=1.0)
    with pytest.raises(ValueError):
        normalize_tmm({"a": True}, 0.0)  # type: ignore[dict-item]
    with pytest.raises(ValueError):
        normalize_tmm({"a": 1.0}, float("nan"))

    # CC/TMM fusion with BM25 (m_t=0) + cosine (m_t=-1), missing_policy="zero" vs "renormalize".
    s_bm25 = {"d1": 10.0, "d2": 5.0}
    s_cos = {"d2": 1.0, "d3": 0.0}  # d2->1.0, d3->0.5
    cc_zero = dict(fuse_cc_tmm([s_bm25, s_cos], [0.6, 0.4], [0.0, -1.0], missing_policy="zero"))
    # d1: 0.6*1.0 + 0.4*0.0 = 0.6; d2: 0.6*0.5 + 0.4*1.0 = 0.7; d3: 0.6*0.0 + 0.4*0.5 = 0.2
    assert math.isclose(cc_zero["d1"], 0.6, abs_tol=1e-12)
    assert math.isclose(cc_zero["d2"], 0.7, abs_tol=1e-12)
    assert math.isclose(cc_zero["d3"], 0.2, abs_tol=1e-12)

    cc_renorm = dict(fuse_cc_tmm([s_bm25, s_cos], [0.6, 0.4], [0.0, -1.0], missing_policy="renormalize"))
    # d1 present only in bm25 -> 1.0; d2 present in both -> 0.7; d3 only in cos -> 0.5
    assert math.isclose(cc_renorm["d1"], 1.0, abs_tol=1e-12)
    assert math.isclose(cc_renorm["d2"], 0.7, abs_tol=1e-12)
    assert math.isclose(cc_renorm["d3"], 0.5, abs_tol=1e-12)

    # Degenerate/empty/all-NaN retriever list is dropped; surviving weights renormalize to 1.0.
    cc_drop = dict(fuse_cc_tmm([s_bm25, {"d1": 0.0, "d2": 0.0}, {"d1": float("nan")}], [0.5, 0.3, 0.2], [0.0, 0.0, 0.0]))
    assert math.isclose(cc_drop["d1"], 1.0, abs_tol=1e-12)
    assert math.isclose(cc_drop["d2"], 0.5, abs_tol=1e-12)

    # All lists empty/degenerate or zero weights -> [].
    assert fuse_cc_tmm([{"a": 0.0}, {"b": None}], [0.5, 0.5], [0.0, 0.0]) == []
    assert fuse_cc_tmm([s_bm25], [0.0], [0.0]) == []
    with pytest.raises(ValueError):
        fuse_cc_tmm([s_bm25], [1.0, 0.0], [0.0])
    with pytest.raises(ValueError):
        fuse_cc_tmm([s_bm25], [1.0], [0.0], missing_policy="invalid")


def test_fusion_tax_pct() -> None:
    # Degradation -> positive tax %
    assert math.isclose(fusion_tax_pct(0.80, 0.60) or 0.0, 25.0, abs_tol=1e-12)
    # Improvement -> negative tax %
    assert math.isclose(fusion_tax_pct(0.50, 0.60) or 0.0, -20.0, abs_tol=1e-12)
    # Tie -> exact 0.0
    assert fusion_tax_pct(0.75, 0.75) == 0.0
    # Zero / negative best_single or missing / non-finite -> None
    assert fusion_tax_pct(0.0, 0.2) is None
    assert fusion_tax_pct(-0.1, 0.2) is None
    assert fusion_tax_pct(None, 0.5) is None
    assert fusion_tax_pct(0.5, None) is None
    assert fusion_tax_pct(float("nan"), 0.5) is None
    assert fusion_tax_pct(0.5, float("inf")) is None
    with pytest.raises(ValueError):
        fusion_tax_pct(True, 0.5)  # type: ignore[arg-type]


def test_hurt_query_rate() -> None:
    # Mapping mode: fused mapping + mapping of named single retrievers.
    # q1: fused=0.80, best_single=max(0.70, 0.90)=0.90 -> hurt (-0.10)
    # q2: fused=0.75, best_single=max(0.50, 0.60)=0.60 -> helped (+0.15)
    # q3: fused=0.50, best_single=max(0.50, 0.20)=0.50 -> tied (0.00)
    # q4: fused=0.40, best_single=max(None, 0.30)=0.30 -> helped (+0.10) (partial single valid!)
    # q5: fused=None, singles valid -> skipped
    # q6: fused=0.60, all singles None/NaN/Inf -> skipped
    # q7: fused=0.60, missing from all single maps -> skipped
    # q8: missing from fused map, present in bm25 -> skipped
    fused_map = {
        "q1": 0.80,
        "q2": 0.75,
        "q3": 0.50,
        "q4": 0.40,
        "q5": None,
        "q6": 0.60,
        "q7": 0.60,
    }
    singles_map = {
        "bm25": {"q1": 0.70, "q2": 0.50, "q3": 0.50, "q4": None, "q5": 0.90, "q6": float("nan"), "q8": 0.80},
        "chargram": {"q1": 0.90, "q2": 0.60, "q3": 0.20, "q4": 0.30, "q5": 0.40, "q6": float("inf")},
    }
    res = hurt_query_rate(fused_map, singles_map)
    assert set(res.keys()) == {
        "hurt_rate",
        "helped_rate",
        "tied_rate",
        "n_valid",
        "n_skipped",
        "hurt_count",
        "helped_count",
        "tied_count",
        "mean_delta",
    }
    assert res["n_valid"] == 4
    assert res["n_skipped"] == 4
    assert res["hurt_count"] == 1
    assert res["helped_count"] == 2
    assert res["tied_count"] == 1
    assert math.isclose(res["hurt_rate"] or 0.0, 0.25, abs_tol=1e-12)
    assert math.isclose(res["helped_rate"] or 0.0, 0.50, abs_tol=1e-12)
    assert math.isclose(res["tied_rate"] or 0.0, 0.25, abs_tol=1e-12)
    assert math.isclose(res["mean_delta"] or 0.0, (-0.10 + 0.15 + 0.0 + 0.10) / 4.0, abs_tol=1e-12)

    # Mapping mode with sequence of single-retriever mappings gives identical output.
    res_seq_maps = hurt_query_rate(fused_map, [singles_map["bm25"], singles_map["chargram"]])
    assert res_seq_maps == res

    # Sequence mode with sequence of sequences + tie_tol boundary.
    res_seq = hurt_query_rate(
        [0.50 - 5e-13, 0.50 + 5e-13, 0.40, float("nan"), 0.80],
        [
            [0.50, 0.50, 0.50, 0.30, float("-inf")],
            [0.20, 0.30, 0.45, 0.20, None],
        ],
    )
    assert res_seq["n_valid"] == 3
    assert res_seq["n_skipped"] == 2
    assert res_seq["tied_count"] == 2
    assert res_seq["hurt_count"] == 1
    assert res_seq["helped_count"] == 0
    assert math.isclose(res_seq["mean_delta"] or 0.0, -0.10 / 3.0, abs_tol=1e-11)

    # Sequence mode with mapping of named sequences + custom tie_tol.
    res_named_seq = hurt_query_rate(
        [0.52, 0.48, 0.60],
        {"bm25": [0.50, 0.50, 0.50], "dense": [0.40, 0.40, 0.50]},
        tie_tol=0.05,
    )
    assert res_named_seq["n_valid"] == 3
    assert res_named_seq["tied_count"] == 2
    assert res_named_seq["helped_count"] == 1
    assert res_named_seq["hurt_count"] == 0

    # Zero valid queries -> None for all rates and mean_delta (never 0.0).
    empty_res = hurt_query_rate({}, {"bm25": {}})
    assert empty_res == {
        "hurt_rate": None,
        "helped_rate": None,
        "tied_rate": None,
        "n_valid": 0,
        "n_skipped": 0,
        "hurt_count": 0,
        "helped_count": 0,
        "tied_count": 0,
        "mean_delta": None,
    }
    all_skipped = hurt_query_rate(
        [None, float("nan"), float("inf"), 0.5],
        [[0.2, 0.3, 0.4, None], [0.1, 0.2, 0.3, float("nan")]],
    )
    assert all_skipped["n_valid"] == 0
    assert all_skipped["n_skipped"] == 4
    assert all_skipped["hurt_rate"] is None
    assert all_skipped["helped_rate"] is None
    assert all_skipped["tied_rate"] is None
    assert all_skipped["mean_delta"] is None

    # Strict validation checks.
    with pytest.raises(ValueError, match="non-empty"):
        hurt_query_rate({"q1": 0.5}, {})
    with pytest.raises(ValueError, match="non-empty"):
        hurt_query_rate([0.5], [])
    with pytest.raises(ValueError, match="tie_tol"):
        hurt_query_rate([0.5], [[0.5]], tie_tol=-1e-6)
    with pytest.raises(ValueError, match="tie_tol"):
        hurt_query_rate([0.5], [[0.5]], tie_tol=float("nan"))
    with pytest.raises(ValueError, match="length"):
        hurt_query_rate([0.5, 0.6], [[0.5]])
    with pytest.raises(ValueError):
        hurt_query_rate({"q1": 0.5}, [[0.5]])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        hurt_query_rate([0.5], [{"q1": 0.5}])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        hurt_query_rate([True], [[0.5]])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        hurt_query_rate([0.5], [[True]])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        hurt_query_rate("abc", [["a", "b", "c"]])  # type: ignore[arg-type]


def test_pgr_apgr_cpt_and_delta_ibc() -> None:
    # PGR exact values & edge cases.
    assert math.isclose(performance_gap_recovered(0.70, 0.60, 0.80) or 0.0, 0.5, abs_tol=1e-12)
    assert math.isclose(performance_gap_recovered(0.50, 0.60, 0.80) or 0.0, -0.5, abs_tol=1e-12)
    assert math.isclose(performance_gap_recovered(0.90, 0.60, 0.80) or 0.0, 1.5, abs_tol=1e-12)
    # Single-class / tied weak==strong or inverted strong<weak -> None.
    assert performance_gap_recovered(1.0, 1.0, 1.0) is None
    assert performance_gap_recovered(0.7, 0.8, 0.6) is None
    assert performance_gap_recovered(None, 0.6, 0.8) is None
    assert performance_gap_recovered(float("nan"), 0.6, 0.8) is None
    assert performance_gap_recovered(0.7, 0.6, float("inf")) is None

    # APGR linear random routing = 0.5; piecewise curve hand-checked.
    assert math.isclose(apgr([0.0, 0.5, 1.0], [0.6, 0.7, 0.8], 0.6, 0.8) or 0.0, 0.5, abs_tol=1e-12)
    # Shuffled with tied cost_frac=0.5 (perfs 0.7 and 0.9 -> PGR 0.5 and 1.5 -> mean 1.0).
    # Curve: (0.0, 0.0), (0.5, 1.0), (1.0, 1.0) -> area = 0.25 + 0.5 = 0.75, span = 1.0 -> 0.75.
    res_a = apgr([1.0, 0.5, 0.0, 0.5], [0.8, 0.7, 0.6, 0.9], 0.6, 0.8)
    res_b = apgr([0.5, 0.0, 0.5, 1.0], [0.9, 0.6, 0.7, 0.8], 0.6, 0.8)
    assert math.isclose(res_a or 0.0, 0.75, abs_tol=1e-12)
    assert math.isclose(res_b or 0.0, 0.75, abs_tol=1e-12)

    # Drops None / NaN / Inf and respects c_min / c_max without extrapolating.
    res_sub = apgr(
        [0.0, 0.2, 0.6, None, 0.8, 1.0],
        [0.6, 0.7, 0.8, 0.75, float("nan"), 0.8],
        0.6,
        0.8,
        c_min=0.2,
        c_max=0.6,
    )
    # Sub-span [0.2, 0.6]: PGR goes 0.5 -> 1.0 -> avg = 0.75.
    assert math.isclose(res_sub or 0.0, 0.75, abs_tol=1e-12)

    # Zero span / < 2 valid points / single-class strong==weak -> None.
    assert apgr([0.5, 0.5], [0.7, 0.8], 0.6, 0.8) is None
    assert apgr([0.2, float("nan")], [0.7, 0.8], 0.6, 0.8) is None
    assert apgr([0.0, 1.0], [1.0, 1.0], 1.0, 1.0) is None
    with pytest.raises(ValueError):
        apgr([1.2, 0.5], [0.7, 0.8], 0.6, 0.8)
    with pytest.raises(ValueError):
        apgr([0.0, 1.0], [0.6, 0.8], 0.6, 0.8, c_min=0.8, c_max=0.2)

    # CPT exact discrete minimum call fraction (with ties and unreachable target).
    costs = [0.5, 0.2, 0.2, 0.8]
    perfs = [0.72, 0.68, 0.70, 0.80]  # PGRs: [0.6, 0.4, 0.5, 1.0]
    assert math.isclose(cpt(costs, perfs, 0.6, 0.8, target_pgr=0.5) or 0.0, 0.2, abs_tol=1e-12)
    assert math.isclose(cpt(costs, perfs, 0.6, 0.8, target_pgr=0.8) or 0.0, 0.8, abs_tol=1e-12)
    assert cpt([0.0, 0.2, 0.5], [0.6, 0.65, 0.70], 0.6, 0.8, target_pgr=0.9) is None
    assert cpt([0.2], [0.699999], 0.6, 0.8, target_pgr=0.5) is None
    assert cpt([0.0, 1.0], [1.0, 1.0], 1.0, 1.0, target_pgr=0.5) is None
    assert cpt([0.2, None, 0.5], [0.75, 0.8, float("inf")], 0.6, 0.8, target_pgr=0.5) == 0.2
    with pytest.raises(ValueError):
        cpt([0.2], [0.7], 0.6, 0.8, target_pgr=50.0)
    with pytest.raises(ValueError):
        cpt([True], [0.7], 0.6, 0.8)  # type: ignore[list-item]

    # Delta_IBC (AutoMix): on SLM-LLM line -> 0.0; above -> positive %; below -> negative %.
    # weak=(cost=1, perf=0.6), strong=(cost=11, perf=0.8) -> IBC_base = 0.2 / 10 = 0.02
    assert math.isclose(delta_ibc(0.7, 6.0, 0.6, 1.0, 0.8, 11.0) or 0.0, 0.0, abs_tol=1e-12)
    # method=(cost=6, perf=0.75) -> IBC_m = 0.15 / 5 = 0.03 -> +50%
    assert math.isclose(delta_ibc(0.75, 6.0, 0.6, 1.0, 0.8, 11.0) or 0.0, 50.0, abs_tol=1e-12)
    # method=(cost=6, perf=0.65) -> IBC_m = 0.05 / 5 = 0.01 -> -50%
    assert math.isclose(delta_ibc(0.65, 6.0, 0.6, 1.0, 0.8, 11.0) or 0.0, -50.0, abs_tol=1e-12)
    # Zero / negative cost delta, single-class zero gain, inverted baseline, NaN/Inf/None -> None.
    assert delta_ibc(0.7, 1.0, 0.6, 1.0, 0.8, 11.0) is None  # method_cost == weak_cost
    assert delta_ibc(0.7, 0.5, 0.6, 1.0, 0.8, 11.0) is None  # method_cost < weak_cost
    assert delta_ibc(0.7, 6.0, 0.6, 1.0, 0.8, 1.0) is None   # strong_cost == weak_cost
    assert delta_ibc(1.0, 6.0, 1.0, 1.0, 1.0, 11.0) is None  # single-class strong == weak
    assert delta_ibc(0.7, 6.0, 0.8, 1.0, 0.6, 11.0) is None  # inverted strong < weak
    assert delta_ibc(None, 6.0, 0.6, 1.0, 0.8, 11.0) is None
    assert delta_ibc(float("nan"), 6.0, 0.6, 1.0, 0.8, 11.0) is None
    assert delta_ibc(0.7, float("inf"), 0.6, 1.0, 0.8, 11.0) is None
    with pytest.raises(ValueError):
        delta_ibc(True, 6.0, 0.6, 1.0, 0.8, 11.0)  # type: ignore[arg-type]


# --- R18-2 Regression Tests ---


def test_r18_2_scaling_binning_no_argmax_flip_and_edge_validation() -> None:
    from scripts.paper_calibration import _apply_scaling_binning_row

    # Top logit is class 1 (higher than runner-up class 0); bin value 0.15 would flip without clamp.
    row_logits = [0.55, 0.60, -0.20]
    out = _apply_scaling_binning_row(row_logits, 1.0, [], [0.15])
    assert math.isclose(sum(out), 1.0, abs_tol=1e-12)
    pred = max(range(len(out)), key=lambda c: (out[c], -c))
    assert pred == 1
    assert out[1] >= out[0]

    # Binary case with runner-up index 0 < top index 1 must stay at index 1.
    out_bin = _apply_scaling_binning_row([0.1, 0.5], 1.0, [], [0.2])
    assert max(range(2), key=lambda c: (out_bin[c], -c)) == 1
    assert out_bin[1] > out_bin[0]

    # Invalid bin_edges length or unsorted edges rejected.
    with pytest.raises(ValueError, match="bin_edges length"):
        apply_calibrator(
            {
                "calibrator_type": "scaling_binning",
                "temperature": 1.0,
                "bin_edges": [0.3, 0.7],
                "bin_values": [0.4, 0.8],
                "n_classes": 2,
            },
            [[0.1, 0.9]],
        )
    with pytest.raises(ValueError, match="sorted non-decreasing"):
        apply_calibrator(
            {
                "calibrator_type": "scaling_binning",
                "temperature": 1.0,
                "bin_edges": [0.7, 0.3],
                "bin_values": [0.3, 0.5, 0.8],
                "n_classes": 2,
            },
            [[0.1, 0.9]],
        )


def test_r18_2_adaptive_ece_and_equal_mass_bins_tie_invariant() -> None:
    # Ties spanning equal-mass bin boundaries must merge so ordering never changes result.
    probs_a = [
        [0.8, 0.2], [0.8, 0.2], [0.8, 0.2],
        [0.2, 0.8], [0.2, 0.8], [0.2, 0.8],
    ]
    labels_a = [0, 1, 0, 1, 1, 0]
    perm = [3, 0, 4, 1, 5, 2]
    probs_b = [probs_a[i] for i in perm]
    labels_b = [labels_a[i] for i in perm]

    assert math.isclose(adaptive_ece(probs_a, labels_a, n_bins=3), adaptive_ece(probs_b, labels_b, n_bins=3), abs_tol=1e-15)
    assert math.isclose(classwise_ece(probs_a, labels_a, n_bins=3, adaptive=True), classwise_ece(probs_b, labels_b, n_bins=3, adaptive=True), abs_tol=1e-15)
    # Single tied top-1 confidence (0.8) merges into 1 bin: mean_conf=0.8, mean_acc=4/6 -> |4/6 - 0.8|
    assert math.isclose(adaptive_ece(probs_a, labels_a, n_bins=3), abs((4.0 / 6.0) - 0.8), abs_tol=1e-12)


def test_r18_2_ltt_fixed_grid_and_deployable_pareto() -> None:
    ltt_scores = [1.0 - 0.01 * i for i in range(40)]
    ltt_errors = [0] * 30 + [1] * 10
    fixed_grid = [0.95, 0.85, 0.75, 0.65, 0.55]
    ltt_fixed = fit_ltt_conditional_risk_threshold(
        ltt_scores, ltt_errors, alpha=0.15, delta=0.05, threshold_grid=fixed_grid
    )
    assert ltt_fixed["grid_source"] == "fixed"
    assert ltt_fixed["feasible"] is True
    assert ltt_fixed["threshold"] in fixed_grid
    assert ltt_fixed["ucb_risk"] <= 0.15
    assert "order statistics" in (fit_ltt_conditional_risk_threshold.__doc__ or "").lower()

    # Default mode reports order-statistics source.
    ltt_default = fit_ltt_conditional_risk_threshold(ltt_scores, ltt_errors, alpha=0.15, delta=0.05)
    assert ltt_default["grid_source"] == "calibration_order_statistics"

    # sweep_routing_budgets excludes oracle & calibrated_confidence from global deployable frontier.
    logits, labels = _synthetic_multiclass_data(n=40, k=7, seed=17)
    t2_preds = list(labels)
    sweep = sweep_routing_budgets(
        labels, logits, t2_preds, budgets=(0.0, 0.2, 0.5, 1.0), random_seeds=5
    )
    assert sweep["excluded_from_global_frontier"] == ["calibrated_confidence", "oracle"]
    for pt in sweep["global_pareto_frontier"]:
        assert pt["policy"] not in {"oracle", "calibrated_confidence"}
    assert sweep["global_deployable_frontier"] == sweep["global_pareto_frontier"]
    assert math.isclose(sweep["global_deployable_hypervolume"], sweep["global_hypervolume"], abs_tol=1e-15)
    assert "oracle" in sweep["hypervolume_by_policy"]
    assert sweep["hypervolume_by_policy"]["oracle"] >= sweep["global_hypervolume"] - 1e-12


def test_r18_2_platt_renorm_and_isotonic_input_kind() -> None:
    from scripts.paper_calibration import _safe_row_renorm

    with pytest.raises(ValueError, match="finite"):
        _safe_row_renorm([float("nan"), 0.5])
    with pytest.raises(ValueError, match="finite"):
        _safe_row_renorm([float("inf"), 0.5])
    assert _safe_row_renorm([0.0, 0.0]) == ([0.5, 0.5], True)

    with pytest.raises(ValueError):
        apply_calibrator(
            {"calibrator_type": "platt_ovr", "params": [(True, 0.0), (1.0, 0.0)], "n_classes": 2},
            [[0.1, 0.9]],
        )
    with pytest.raises(ValueError):
        apply_calibrator(
            {"calibrator_type": "platt_ovr", "params": [(float("nan"), 0.0), (1.0, 0.0)], "n_classes": 2},
            [[0.1, 0.9]],
        )

    # Arbitrary [0, 1] scores that do not sum to 1 must NOT be passed to softmax NLL.
    unit_scores = [[0.9, 0.8], [0.2, 0.7], [0.8, 0.1], [0.3, 0.9]]
    iso_s = fit_isotonic_ovr(unit_scores, [0, 1, 0, 1])
    assert iso_s["input_kind"] == "scores"
    assert iso_s["val_nll_before"] is None

    iso_l = fit_isotonic_ovr(unit_scores, [0, 1, 0, 1], input_kind="logits")
    assert iso_l["input_kind"] == "logits"
    assert iso_l["val_nll_before"] is not None

    with pytest.raises(ValueError, match="input_kind"):
        fit_isotonic_ovr(unit_scores, [0, 1, 0, 1], input_kind="invalid")
    with pytest.raises(ValueError):
        fit_isotonic_ovr(unit_scores, [0, 1, 0, 1], input_kind="probs")


def test_r18_2_kappa_numeric_ordering_and_permutation_tol_m() -> None:
    # Homogeneous numeric categories 1, 2, 10 MUST sort numerically (1 < 2 < 10), not lexicographically!
    res = cohens_kappa([1, 2, 10, 1, 2, 10], [1, 10, 2, 2, 1, 10], weights="quadratic")
    assert res["categories"] == [1, 2, 10]

    # Explicit ordinal ordering for string categories propagates into kappa_bootstrap_ci.
    k_ord = cohens_kappa(["low", "mid", "high", "low"], ["mid", "mid", "high", "low"], weights="linear", categories=["low", "mid", "high"])
    assert k_ord["categories"] == ["low", "mid", "high"]
    kci = kappa_bootstrap_ci(
        ["low", "mid", "high", "low", "mid", "high"],
        ["mid", "mid", "high", "low", "high", "low"],
        weights="linear",
        categories=["low", "mid", "high"],
        n_resamples=100,
        seed=3,
    )
    assert math.isclose(kci["kappa"], cohens_kappa(["low", "mid", "high", "low", "mid", "high"], ["mid", "mid", "high", "low", "high", "low"], weights="linear", categories=["low", "mid", "high"])["kappa"], abs_tol=1e-12)

    # paired_permutation_test: n = 20 with m = 4 non-zero diffs must use exact enumeration (2^4 = 16).
    a = [1.0] * 16 + [10.0, 12.0, 11.0, 13.0]
    b = [1.0] * 16 + [1.0, 2.0, 3.0, 4.0]
    perm_m = paired_permutation_test(a, b)
    assert perm_m["exact"] is True
    assert perm_m["n_permutations"] == 16
    assert math.isclose(perm_m["p_value"], 2.0 / 16.0, abs_tol=1e-12)

    # Tiny non-zero diffs must NOT be swamped by a fixed 1e-12 tolerance.
    tiny_a = [1e-13, 2e-13, 3e-13, 4e-13, 5e-13, 6e-13]
    tiny_b = [0.0] * 6
    perm_tiny = paired_permutation_test(tiny_a, tiny_b)
    assert perm_tiny["exact"] is True
    assert math.isclose(perm_tiny["p_value"], 2.0 / 64.0, abs_tol=1e-12)


def test_r18_2_retrieval_l2_mnz_ndcg_overflow_and_partial_graded() -> None:
    # Negative L2-normalized score rejected for CombMNZ.
    with pytest.raises(ValueError, match="negative normalized score"):
        compute_linear_fusion([{"d1": 1.0, "d2": -0.5}], [1.0], norm="l2", comb_mode="mnz")
    # Non-negative L2 scores remain allowed for CombMNZ.
    ok_l2 = compute_linear_fusion([{"d1": 3.0, "d2": 4.0}], [1.0], norm="l2", comb_mode="mnz")
    assert ok_l2[0][0] == "d2"

    # Overflowing graded relevance >= 1024 raises ValueError instead of OverflowError.
    with pytest.raises(ValueError, match="overflows"):
        ndcg_at_k(["d1"], {"d1": 2000.0}, 1)

    # Partial graded_relevances emits UserWarning and records fallback queries.
    with pytest.warns(UserWarning, match="missing from graded_relevances"):
        ev = evaluate_retrieval_run(
            {"q1": ["d1", "d2"], "q2": ["d2", "d1"]},
            {"q1": {"d1"}, "q2": {"d2"}},
            ks=(2,),
            graded_relevances={"q1": {"d1": 3.0}},
        )
    assert ev["graded_fallback_queries"] == ["q2"]


# --- Squad E5: Extraction-Conditioned Empirical-Bayes Temperature Scaling (EC-TS) ---


def _sample_slice_logits(
    rng: random.Random,
    n: int,
    k: int,
    true_temp: float,
) -> tuple[list[list[float]], list[int]]:
    logits: list[list[float]] = []
    labels: list[int] = []
    for _ in range(n):
        base = [rng.gauss(0.0, 1.2) for _ in range(k)]
        probs = softmax_temperature(base, temperature=1.0)
        u = rng.random()
        cum = 0.0
        y = k - 1
        for idx, p in enumerate(probs):
            cum += p
            if u <= cum:
                y = idx
                break
        logits.append([x * true_temp for x in base])
        labels.append(y)
    return logits, labels


def test_ec_ts_beats_global_ts_under_heterogeneous_extraction_miscalibration() -> None:
    # Clean 'ok' prose is nearly calibrated (T_true=1.1), while degraded 'boilerplate'
    # (T_true=2.6) and 'js_shell' (T_true=4.2) are severely overconfident.
    rng_cal = random.Random(2027)
    rng_test = random.Random(2028)
    k = 4

    cal_logits: list[list[float]] = []
    cal_labels: list[int] = []
    cal_statuses: list[str] = []
    test_logits: list[list[float]] = []
    test_labels: list[int] = []
    test_statuses: list[str] = []

    slice_specs = [
        ("ok", 300, 300, 1.1),
        ("boilerplate", 150, 150, 2.6),
        ("js_shell", 120, 120, 4.2),
    ]
    for status, n_cal, n_test, t_true in slice_specs:
        l_c, y_c = _sample_slice_logits(rng_cal, n_cal, k, t_true)
        cal_logits.extend(l_c)
        cal_labels.extend(y_c)
        cal_statuses.extend([status] * n_cal)

        l_t, y_t = _sample_slice_logits(rng_test, n_test, k, t_true)
        test_logits.extend(l_t)
        test_labels.extend(y_t)
        test_statuses.extend([status] * n_test)

    global_ts = fit_temperature_scaling(cal_logits, cal_labels)
    ec_ts = fit_extraction_conditioned_temperature_scaling(
        cal_logits, cal_labels, cal_statuses, shrinkage_n=25.0, min_slice_n=5
    )

    assert ec_ts["calibrator_type"] == "extraction_conditioned_temperature_scaling"
    assert ec_ts["converged"] is True
    assert math.isclose(ec_ts["global_temperature"], global_ts.temperature, rel_tol=1e-12, abs_tol=1e-12)
    assert ec_ts["val_nll_after"] < ec_ts["val_nll_global_ts"] < ec_ts["val_nll_before"]

    # JSON round-trip preserves exact structure.
    roundtrip = json.loads(json.dumps(ec_ts))
    assert roundtrip["slice_temperatures"] == ec_ts["slice_temperatures"]

    # Ordering matches underlying slice overconfidence: ok < boilerplate < js_shell.
    t_ok = ec_ts["slice_temperatures"]["ok"]
    t_bp = ec_ts["slice_temperatures"]["boilerplate"]
    t_js = ec_ts["slice_temperatures"]["js_shell"]
    assert t_ok < t_bp < t_js

    # Verify exact empirical-Bayes log-space shrinkage identity on every fitted slice.
    for status, info in ec_ts["slices"].items():
        assert info["used_fallback"] is False
        w = info["n"] / (info["n"] + 25.0)
        assert math.isclose(info["shrinkage_weight"], w, abs_tol=1e-12)
        expected_t = math.exp(
            w * math.log(info["raw_temperature"])
            + (1.0 - w) * math.log(ec_ts["global_temperature"])
        )
        assert math.isclose(info["shrunk_temperature"], expected_t, rel_tol=1e-12, abs_tol=1e-12)

    # Out-of-sample test set: EC-TS strictly improves NLL and ECE over global TS overall
    # AND on the severely miscalibrated js_shell slice.
    global_test_probs = apply_calibrator(global_ts, test_logits)
    ec_test_probs = apply_extraction_conditioned_temperature_scaling(ec_ts, test_logits, test_statuses)
    ec_via_dispatch = apply_calibrator(ec_ts, np.array(test_logits), extraction_statuses=np.array(test_statuses))
    assert ec_test_probs == ec_via_dispatch

    assert nll(ec_test_probs, test_labels) < nll(global_test_probs, test_labels) - 0.01
    assert ece(ec_test_probs, test_labels, n_bins=15) < ece(global_test_probs, test_labels, n_bins=15)

    js_idx = [i for i, s in enumerate(test_statuses) if s == "js_shell"]
    js_global_nll = nll([global_test_probs[i] for i in js_idx], [test_labels[i] for i in js_idx])
    js_ec_nll = nll([ec_test_probs[i] for i in js_idx], [test_labels[i] for i in js_idx])
    assert js_ec_nll < js_global_nll - 0.03


def test_ec_ts_shrinks_tiny_slices_and_handles_unseen_slices_safely() -> None:
    rng = random.Random(314)
    k = 3
    ok_logits, ok_labels = _sample_slice_logits(rng, 200, k, 1.2)
    # Small paywall slice (n=8 >= min_slice_n=5) with extreme overconfidence; shrinkage_n=25 pulls it toward T_global.
    pw_logits, pw_labels = _sample_slice_logits(rng, 8, k, 6.0)
    # Tiny truncated slice (n=3 < min_slice_n=5) MUST fall back cleanly to T_global without fitting raw T_s.
    tr_logits = [[50.0, -50.0, -50.0], [-50.0, 50.0, -50.0], [-50.0, -50.0, 50.0]]
    tr_labels = [1, 2, 0]  # Deliberately 100% wrong extreme logits that would blow up if unfrozen!

    logits = ok_logits + pw_logits + tr_logits
    labels = ok_labels + pw_labels + tr_labels
    statuses = ["ok"] * 200 + ["paywall"] * 8 + ["truncated"] * 3

    ec_ts = fit_extraction_conditioned_temperature_scaling(
        logits, labels, statuses, shrinkage_n=25.0, min_slice_n=5
    )
    t_global = ec_ts["global_temperature"]

    # Tiny slice below min_slice_n falls back exactly to T_global and records raw_temperature=None.
    tr_info = ec_ts["slices"]["truncated"]
    assert tr_info["n"] == 3
    assert tr_info["used_fallback"] is True
    assert tr_info["raw_temperature"] is None
    assert tr_info["shrinkage_weight"] == 0.0
    assert math.isclose(tr_info["shrunk_temperature"], t_global, abs_tol=1e-12)

    # Small paywall slice (n=8) shrinks strongly toward T_global (weight = 8/33 ~= 0.242).
    pw_info = ec_ts["slices"]["paywall"]
    assert pw_info["used_fallback"] is False
    assert pw_info["raw_temperature"] is not None
    assert math.isclose(pw_info["shrinkage_weight"], 8.0 / 33.0, abs_tol=1e-12)
    lo = min(pw_info["raw_temperature"], t_global)
    hi = max(pw_info["raw_temperature"], t_global)
    assert lo - 1e-12 <= pw_info["shrunk_temperature"] <= hi + 1e-12
    assert abs(math.log(pw_info["shrunk_temperature"]) - math.log(t_global)) < abs(
        math.log(pw_info["raw_temperature"]) - math.log(t_global)
    ) + 1e-12

    # Unseen slice ("captcha_wall") and None/blank at inference time fall back cleanly to T_global.
    probe_logits = [[2.0, 0.5, -0.5], [0.1, 1.5, -0.2], [-0.3, 0.2, 2.5], [1.0, 0.0, -1.0]]
    probe_statuses = ["ok", "captcha_wall", None, "   "]
    probs, used_temps = apply_extraction_conditioned_temperature_scaling(
        ec_ts, probe_logits, probe_statuses, return_temperatures=True
    )
    assert len(probs) == 4
    assert all(math.isclose(sum(r), 1.0, abs_tol=1e-12) for r in probs)
    assert math.isclose(used_temps[0], ec_ts["slice_temperatures"]["ok"], abs_tol=1e-12)
    assert math.isclose(used_temps[1], t_global, abs_tol=1e-12)
    assert math.isclose(used_temps[2], t_global, abs_tol=1e-12)
    assert math.isclose(used_temps[3], t_global, abs_tol=1e-12)


def test_ec_ts_strict_input_validation() -> None:
    good_logits = [[1.0, 0.0], [0.0, 1.0], [1.2, -0.3], [-0.4, 0.9]]
    good_labels = [0, 1, 0, 1]
    good_statuses = ["ok", "ok", "js_shell", "js_shell"]

    with pytest.raises(ValueError, match="equal length"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, ["ok", "ok"])
    with pytest.raises(ValueError, match="finite"):
        fit_extraction_conditioned_temperature_scaling([[float("nan"), 0.0], [0.0, 1.0]], [0, 1], ["ok", "ok"])
    with pytest.raises(ValueError, match="finite"):
        fit_extraction_conditioned_temperature_scaling([[float("inf"), 0.0], [0.0, 1.0]], [0, 1], ["ok", "ok"])
    with pytest.raises(ValueError, match="not bool"):
        fit_extraction_conditioned_temperature_scaling([[True, 0.0], [0.0, 1.0]], [0, 1], ["ok", "ok"])
    with pytest.raises(ValueError, match="shrinkage_n"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, good_statuses, shrinkage_n=0.0)
    with pytest.raises(ValueError, match="shrinkage_n"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, good_statuses, shrinkage_n=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="min_slice_n"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, good_statuses, min_slice_n=0)
    with pytest.raises(ValueError, match="non-empty str"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, ["ok", "", "ok", "ok"])
    with pytest.raises(ValueError, match="non-empty str"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, ["ok", None, "ok", "ok"])
    with pytest.raises(ValueError, match="must be a str"):
        fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, ["ok", True, "ok", "ok"])  # type: ignore[list-item]

    model = fit_extraction_conditioned_temperature_scaling(good_logits, good_labels, good_statuses, min_slice_n=2)
    with pytest.raises(ValueError, match="requires extraction_statuses"):
        apply_calibrator(model, good_logits)
    with pytest.raises(ValueError, match="length"):
        apply_extraction_conditioned_temperature_scaling(model, good_logits, ["ok"])
    with pytest.raises(ValueError, match="must be a str or None"):
        apply_extraction_conditioned_temperature_scaling(model, [[1.0, 0.0]], [123])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="dimension mismatch"):
        apply_extraction_conditioned_temperature_scaling(model, [[1.0, 0.0, -1.0]], ["ok"])
    bad_model = dict(model)
    bad_model["slice_temperatures"] = {"ok": float("nan")}
    with pytest.raises(ValueError, match="finite"):
        apply_extraction_conditioned_temperature_scaling(bad_model, [[1.0, 0.0]], ["ok"])


def test_ec_ts_extreme_logits_exact_weighted_logsumexp_nll() -> None:
    from scripts.paper_calibration import _nll_grad_hess_beta

    # Extreme wrong logits where softmax p_y underflows far below 1e-15 (~34.54 clamp),
    # verifying val_nll_after uses exact weighted slice log-sum-exp rather than clamped nll().
    ok_logits = [[500.0, -500.0], [-500.0, 500.0], [500.0, -500.0], [-500.0, 500.0], [500.0, -500.0]]
    ok_labels = [1, 0, 1, 0, 1]  # all wrong -> at beta_min=0.05, NLL per item is ~50.0 (> 34.54)
    js_logits = [[800.0, -800.0], [-800.0, 800.0], [800.0, -800.0]]
    js_labels = [1, 0, 1]

    logits = ok_logits + js_logits
    labels = ok_labels + js_labels
    statuses = ["ok"] * len(ok_logits) + ["js_shell"] * len(js_logits)

    model = fit_extraction_conditioned_temperature_scaling(
        logits, labels, statuses, shrinkage_n=25.0, min_slice_n=5, beta_min=0.05, beta_max=20.0
    )
    weighted = math.fsum(info["n"] * info["val_nll_after"] for info in model["slices"].values()) / len(logits)
    assert math.isclose(model["val_nll_after"], weighted, rel_tol=1e-14, abs_tol=1e-14)
    # Exact log-sum-exp NLL at beta=0.05 on +/-500 and +/-800 logits is > 55 (far above -log(1e-15) ~= 34.54)
    assert model["val_nll_after"] > 50.0

    # When all slices use fallback (min_slice_n > n), val_nll_after matches val_nll_global_ts exactly
    fallback_model = fit_extraction_conditioned_temperature_scaling(
        logits, labels, statuses, shrinkage_n=25.0, min_slice_n=100, beta_min=0.05, beta_max=20.0
    )
    exact_global = _nll_grad_hess_beta(logits, labels, 1.0 / fallback_model["global_temperature"])[0]
    assert math.isclose(fallback_model["val_nll_after"], fallback_model["val_nll_global_ts"], rel_tol=1e-14, abs_tol=1e-14)
    assert math.isclose(fallback_model["val_nll_after"], exact_global, rel_tol=1e-14, abs_tol=1e-14)


def test_fit_temperature_scaling_respects_restricted_beta_bounds_excluding_one() -> None:
    from scripts.paper_calibration import _nll_grad_hess_beta

    # Well-calibrated data whose unconstrained optimum is near beta=1.0, so any beta in [2.5, 5.0]
    # or [0.1, 0.4] has strictly worse NLL than beta=1.0 (f_cur > nll_before).
    rng = random.Random(77)
    logits = []
    labels = []
    for _ in range(250):
        base = [rng.gauss(0.0, 1.5) for _ in range(3)]
        probs = softmax_temperature(base, 1.0)
        u = rng.random()
        cum = 0.0
        y = 2
        for idx, p in enumerate(probs):
            cum += p
            if u <= cum:
                y = idx
                break
        logits.append(base)
        labels.append(y)

    for b_min, b_max in ((2.5, 5.0), (0.1, 0.4)):
        res = fit_temperature_scaling(logits, labels, beta_min=b_min, beta_max=b_max)
        beta = 1.0 / res.temperature
        assert b_min - 1e-12 <= beta <= b_max + 1e-12, f"beta={beta} escaped [{b_min}, {b_max}]"
        expected_nll = _nll_grad_hess_beta(logits, labels, beta)[0]
        assert math.isclose(res.val_nll_after, expected_nll, rel_tol=1e-12, abs_tol=1e-12)
        assert res.val_nll_after > res.val_nll_before
