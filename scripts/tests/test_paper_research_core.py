"""Unit tests for paper_calibration.py, paper_stats.py, and paper_retrieval_eval.py."""
from __future__ import annotations

import itertools
import math
import random
import pytest

from src.hyh.adaptive_routing import RoutingCalibrationConfig, softmax_temperature
from scripts.paper_calibration import (
    adaptive_ece,
    accuracy,
    brier_score,
    ece,
    evaluate_routing_policies,
    extract_pareto_frontier,
    fit_temperature_scaling,
    fit_tier0_rule_priors,
    interpolate_at_budget,
    macro_f1,
    mce,
    nll,
    pareto_hypervolume_2d,
    per_class_metrics,
    risk_coverage_curve,
)
from scripts.paper_stats import (
    cohens_kappa,
    fleiss_kappa,
    holm_bonferroni,
    mcnemar_test,
    paired_bootstrap_ci,
    paired_permutation_test,
)
from scripts.paper_retrieval_eval import (
    ap_at_k,
    compute_curation_prior,
    compute_reading_depth_prior,
    compute_weighted_rrf,
    evaluate_retrieval_run,
    hit_at_k,
    map_at_k,
    mrr_at_k,
    ndcg_at_k,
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
