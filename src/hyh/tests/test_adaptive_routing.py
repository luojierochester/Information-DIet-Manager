"""Unit tests for pure-stdlib src/hyh/adaptive_routing.py."""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import sys
import numpy as np
import pytest

from src.hyh.adaptive_routing import (
    CANONICAL_ID2LABEL,
    CANONICAL_LABELS,
    RoutingCalibrationConfig,
    RoutingDecision,
    VALID_UNCERTAINTY_METHODS,
    energy_score,
    format_classifier_input,
    route_sample,
    softmax_temperature,
    uncertainty_score,
)


def test_pure_stdlib_imports_only() -> None:
    module_path = Path(__file__).resolve().parents[1] / "adaptive_routing.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"numpy", "scipy", "torch", "onnxruntime", "transformers", "sklearn"}
    assert imported.isdisjoint(forbidden)
    for mod in imported:
        assert mod in sys.stdlib_module_names


def test_canonical_labels_and_mapping() -> None:
    assert CANONICAL_LABELS == (
        "Entertainment",
        "Learning",
        "News",
        "Other",
        "Shopping",
        "Social",
        "Tools",
    )
    assert len(CANONICAL_ID2LABEL) == 7
    for idx, label in enumerate(CANONICAL_LABELS):
        assert CANONICAL_ID2LABEL[idx] == label


def test_format_classifier_input_modes_and_sep_token() -> None:
    out_default = format_classifier_input("Deep Dive", "https://example.com/a", "Body text")
    assert "[SEP]" not in out_default
    assert out_default == "Deep Dive\nhttps://example.com/a\nBody text"

    out_sep = format_classifier_input("Deep Dive", "https://example.com/a", "Body text", sep_token="</s>")
    assert out_sep == "Deep Dive</s>https://example.com/a</s>Body text"

    assert format_classifier_input("Title", "https://x.io", "Text", mode="title_url") == "Title\nhttps://x.io"
    assert format_classifier_input("Title", "https://x.io", "Text", mode="title_text") == "Title\nText"
    assert format_classifier_input("Title", "https://x.io", "Text", mode="title_only") == "Title"
    assert format_classifier_input("Title", "https://x.io", "Text", mode="url_only") == "https://x.io"
    assert format_classifier_input("Title", "https://x.io", "Text", mode="text_only") == "Text"
    assert format_classifier_input("  ", None, "") == ""
    assert len(format_classifier_input("a" * 50, "b" * 50, max_chars=25)) == 25


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "ok\x00bad", "url": "https://x.io"},
        {"title": "ok", "url": "https://x.io/\ud800"},
        {"title": "ok", "url": "https://x.io", "text": "bad\x07bell"},
        {"title": "ok", "url": "https://x.io", "sep_token": "\x00"},
        {"title": "ok", "url": "https://x.io", "sep_token": ""},
        {"title": "ok", "url": "https://x.io", "max_chars": 0},
        {"title": "ok", "url": "https://x.io", "max_chars": True},
        {"title": "ok", "url": "https://x.io", "mode": "invalid_mode"},
        {"title": "ok", "url": "https://x.io", "text": "hi\x85next"},
    ],
)
def test_format_classifier_input_rejects_anomalies(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        format_classifier_input(**kwargs)


def test_routing_calibration_config_roundtrip_and_validation() -> None:
    cfg = RoutingCalibrationConfig(
        temperature_t1=1.45,
        tau_rule_accept=0.92,
        tau_t1_accept=0.72,
        uncertainty_fn="margin",
        domain_rule_priors={"arxiv.org": 0.96, "example.com": 0.8},
        tier0_conflict_escalate=True,
        experimental=True,
        version=2,
    )
    payload = cfg.to_json()
    reloaded = RoutingCalibrationConfig.from_json(payload)
    assert reloaded == cfg
    assert reloaded.to_dict() == cfg.to_dict()
    assert RoutingCalibrationConfig.from_dict(cfg.to_dict()) == cfg

    # Defensive copy check.
    raw = {"arxiv.org": 0.95}
    c2 = RoutingCalibrationConfig(domain_rule_priors=raw)
    raw["arxiv.org"] = 0.1
    assert c2.domain_rule_priors["arxiv.org"] == 0.95


@pytest.mark.parametrize(
    "bad_dict",
    [
        {"temperature_t1": 0.0},
        {"temperature_t1": -1.0},
        {"temperature_t1": True},
        {"temperature_t1": float("nan")},
        {"temperature_t1": float("inf")},
        {"tau_rule_accept": -0.01},
        {"tau_rule_accept": 1.01},
        {"tau_rule_accept": False},
        {"tau_t1_accept": float("nan")},
        {"tau_t1_accept": 1.5},
        {"uncertainty_fn": "brier"},
        {"domain_rule_priors": {"a.com": True}},
        {"domain_rule_priors": {"a.com": 1.2}},
        {"domain_rule_priors": {"": 0.5}},
        {"tier0_conflict_escalate": 1},
        {"experimental": "yes"},
        {"version": 0},
        {"version": True},
        {"unknown_field": 123},
    ],
)
def test_routing_calibration_config_rejects_invalid(bad_dict: dict) -> None:
    with pytest.raises(ValueError):
        RoutingCalibrationConfig.from_dict(bad_dict)

    if bad_dict.get("temperature_t1") == float("nan"):
        with pytest.raises(ValueError):
            RoutingCalibrationConfig.from_json('{"temperature_t1": NaN}')


def test_softmax_temperature_numerical_stability_and_validation() -> None:
    uniform = softmax_temperature([5.0, 5.0, 5.0], temperature=2.0)
    assert all(math.isclose(p, 1.0 / 3.0, rel_tol=1e-12) for p in uniform)

    # Extreme magnitudes remain finite and sum to 1.
    extreme = softmax_temperature([1e308, -1e308, 0.0], temperature=0.05)
    assert extreme == (1.0, 0.0, 0.0)

    sharp = softmax_temperature([2.0, 1.0], temperature=0.5)
    soft = softmax_temperature([2.0, 1.0], temperature=2.0)
    assert sharp[0] > soft[0] > 0.5
    assert math.isclose(sum(sharp), 1.0, abs_tol=1e-12)

    for bad_logits, bad_temp in [
        ([], 1.0),
        ([1.0, True], 1.0),
        ([1.0, float("nan")], 1.0),
        ([1.0, float("inf")], 1.0),
        ([1.0, 2.0], 0.0),
        ([1.0, 2.0], -1.0),
        ([1.0, 2.0], True),
        ([1.0, 2.0], float("nan")),
        ("12", 1.0),
    ]:
        with pytest.raises(ValueError):
            softmax_temperature(bad_logits, bad_temp)  # type: ignore[arg-type]


def test_uncertainty_score_methods_and_validation() -> None:
    one_hot = [1.0, 0.0, 0.0, 0.0]
    uniform = [0.25, 0.25, 0.25, 0.25]
    mid = [0.6, 0.3, 0.1, 0.0]

    for method in ("msp", "margin", "entropy"):
        assert math.isclose(uncertainty_score(one_hot, method), 1.0, abs_tol=1e-12)
    assert math.isclose(uncertainty_score(uniform, "msp"), 0.25, abs_tol=1e-12)
    assert math.isclose(uncertainty_score(uniform, "margin"), 0.0, abs_tol=1e-12)
    assert math.isclose(uncertainty_score(uniform, "entropy"), 0.0, abs_tol=1e-12)
    assert math.isclose(uncertainty_score(mid, "msp"), 0.6, abs_tol=1e-12)
    assert math.isclose(uncertainty_score(mid, "margin"), 0.3, abs_tol=1e-12)
    assert 0.0 < uncertainty_score(mid, "entropy") < 1.0

    # Single-class edge case.
    for method in ("msp", "margin", "entropy"):
        assert uncertainty_score([1.0], method) == 1.0

    for bad_probs, bad_method in [
        ([], "msp"),
        ([0.5, 0.2], "msp"),
        ([0.5, True], "msp"),
        ([-0.1, 1.1], "msp"),
        ([float("nan"), 1.0], "msp"),
        ([0.5, 0.5], "unknown"),
    ]:
        with pytest.raises(ValueError):
            uncertainty_score(bad_probs, bad_method)


def test_route_sample_cascade_paths_and_lazy_t2() -> None:
    cfg = RoutingCalibrationConfig(
        temperature_t1=1.0,
        tau_rule_accept=0.9,
        tau_t1_accept=0.75,
        uncertainty_fn="msp",
        domain_rule_priors={"arxiv.org": 0.95, "noisy.blog": 0.6},
        tier0_conflict_escalate=True,
    )
    called = 0

    def t2() -> str:
        nonlocal called
        called += 1
        return "Tools"

    # 1. Tier-0 high-precision accept: T2 not called, no fake probs/logits invented.
    d0 = route_sample({"label": "Learning", "rule_key": "arxiv.org"}, None, cfg, t2_fn=t2)
    assert isinstance(d0, RoutingDecision)
    assert d0.tier_used == "tier0"
    assert d0.label == "Learning"
    assert d0.probs == ()
    assert d0.raw_logits == ()
    assert d0.calibrated_conf == 0.95
    assert d0.escalated_from is None
    assert d0.abstain_reason is None
    assert called == 0

    # 2. Tier-0 conflict escalates to Tier-1 confident accept.
    strong_logits = [0.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    d1 = route_sample(
        {"label": "Learning", "rule_key": "arxiv.org", "conflict": True},
        strong_logits,
        cfg,
        t2_fn=t2,
    )
    assert d1.tier_used == "tier1"
    assert d1.escalated_from == "tier0"
    assert d1.label == "Learning"
    assert len(d1.probs) == 7
    assert called == 0

    # 3. Low-prior Tier-0 escalates to Tier-1, low-conf Tier-1 escalates lazily to Tier-2.
    weak_logits = [0.2, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0]
    d2 = route_sample(
        {"label": "News", "rule_key": "noisy.blog"},
        weak_logits,
        cfg,
        t2_fn=t2,
    )
    assert d2.tier_used == "tier2"
    assert d2.escalated_from == "tier1"
    assert d2.label == "Tools"
    assert called == 1

    # 4. Low-conf Tier-1 without Tier-2 abstains cleanly (label=None, never fabricates "Other").
    d_abs = route_sample(None, weak_logits, cfg, t2_fn=None)
    assert d_abs.tier_used == "abstain"
    assert d_abs.label is None
    assert d_abs.escalated_from == "tier1"
    assert d_abs.abstain_reason == "low_confidence_no_t2"

    # 5. Missing T1 logits without qualifying T0 and without T2 abstains cleanly.
    d_no_t1 = route_sample({"labels": ["News", "Learning"]}, None, cfg, t2_fn=None)
    assert d_no_t1.tier_used == "abstain"
    assert d_no_t1.label is None
    assert d_no_t1.abstain_reason == "tier0_conflict_no_t1"
    assert d_no_t1.probs == ()

    # 6. T2 mapping output with explicit confidence and abstention.
    d_t2_dict = route_sample(
        None,
        weak_logits,
        cfg,
        t2_fn=lambda: {"label": "Shopping", "confidence": 0.88},
    )
    assert d_t2_dict.tier_used == "tier2"
    assert d_t2_dict.label == "Shopping"
    assert d_t2_dict.calibrated_conf == 0.88

    d_t2_abs = route_sample(None, weak_logits, cfg, t2_fn=lambda: None)
    assert d_t2_abs.tier_used == "abstain"
    assert d_t2_abs.label is None
    assert d_t2_abs.abstain_reason == "tier2_abstained"

    # 7. Wrong logit count rejected.
    with pytest.raises(ValueError):
        route_sample(None, [1.0, 2.0], cfg)


def test_energy_score_stability_and_validation() -> None:
    assert "energy" in VALID_UNCERTAINTY_METHODS
    base = [0.0, 1.0, 2.0, -1.5]
    shifted = [x + 1000.0 for x in base]
    for temp in (0.5, 1.0, 2.5):
        e_base = energy_score(base, temperature=temp)
        e_shift = energy_score(shifted, temperature=temp)
        assert math.isclose(e_shift - e_base, 1000.0, rel_tol=1e-12, abs_tol=1e-9)

    # Exact uniform formula: c + T * log(K).
    assert math.isclose(energy_score([3.0, 3.0, 3.0, 3.0], temperature=2.0), 3.0 + 2.0 * math.log(4.0), abs_tol=1e-12)

    # Extreme magnitudes and small temperature stay finite.
    assert math.isfinite(energy_score([1e308, -1e308, 0.0], temperature=0.05))
    assert math.isclose(energy_score([1e308, -1e308, 0.0], temperature=0.05), 1e308, rel_tol=1e-12)

    # Higher peak logit -> higher negated free energy (more confident / ID).
    assert energy_score([5.0, 0.0, 0.0]) > energy_score([1.0, 0.0, 0.0])

    # Accepts numpy arrays seamlessly.
    arr = np.array([0.5, 1.5, -0.5], dtype=np.float64)
    assert math.isclose(energy_score(arr), energy_score(arr.tolist()), abs_tol=1e-12)

    # uncertainty_score rejects energy explicitly.
    with pytest.raises(ValueError, match="energy requires raw logits; use energy_score"):
        uncertainty_score([0.5, 0.5], "energy")

    for bad_logits, bad_temp in [
        ([], 1.0),
        ([1.0, True], 1.0),
        ([1.0, float("nan")], 1.0),
        ([1.0, float("inf")], 1.0),
        ([1.0, 2.0], 0.0),
        ([1.0, 2.0], -2.0),
        ([1.0, 2.0], False),
        (np.array([1.0, np.nan]), 1.0),
        (np.array([True, False]), 1.0),
    ]:
        with pytest.raises(ValueError):
            energy_score(bad_logits, temperature=bad_temp)  # type: ignore[arg-type]


def test_config_v2_backward_compat_and_new_fields() -> None:
    default_cfg = RoutingCalibrationConfig()
    assert default_cfg.version == 2
    assert default_cfg.vector_scales is None
    assert default_cfg.vector_biases is None
    assert default_cfg.conformal_alpha is None
    assert default_cfg.conformal_delta is None
    assert default_cfg.energy_threshold is None

    # Version 1 dict without new fields still loads cleanly.
    v1_dict = {
        "temperature_t1": 1.3,
        "tau_rule_accept": 0.85,
        "tau_t1_accept": 0.7,
        "uncertainty_fn": "msp",
        "domain_rule_priors": {"a.org": 0.9},
        "tier0_conflict_escalate": True,
        "experimental": True,
        "version": 1,
    }
    v1_cfg = RoutingCalibrationConfig.from_dict(v1_dict)
    assert v1_cfg.version == 1
    assert v1_cfg.vector_scales is None

    v2_cfg = RoutingCalibrationConfig(
        temperature_t1=1.2,
        uncertainty_fn="energy",
        vector_scales=[1.0, 1.1, 0.9, 1.0, 1.2, 0.8, 1.0],
        vector_biases=[0.1, -0.1, 0.0, 0.0, 0.2, -0.2, 0.0],
        conformal_alpha=0.1,
        conformal_delta=0.05,
        energy_threshold=2.5,
    )
    reloaded = RoutingCalibrationConfig.from_json(v2_cfg.to_json())
    assert reloaded == v2_cfg
    assert isinstance(reloaded.vector_scales, tuple)
    assert len(reloaded.vector_scales) == 7

    for bad in [
        {"vector_scales": [1.0, 1.0]},
        {"vector_scales": [1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0]},
        {"vector_scales": [1.0, -1.0, 1.0, 1.0, 1.0, 1.0, 1.0]},
        {"vector_scales": [True, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]},
        {"vector_biases": [0.0, float("nan"), 0.0, 0.0, 0.0, 0.0, 0.0]},
        {"vector_biases": [0.0, 0.0]},
        {"conformal_alpha": -0.1},
        {"conformal_alpha": 1.1},
        {"conformal_alpha": True},
        {"conformal_delta": 0.0},
        {"conformal_delta": 1.0},
        {"conformal_delta": float("inf")},
        {"energy_threshold": float("nan")},
        {"energy_threshold": True},
    ]:
        with pytest.raises(ValueError):
            RoutingCalibrationConfig.from_dict(bad)


def test_route_sample_energy_and_vector_scaling() -> None:
    cfg_no_thr = RoutingCalibrationConfig(uncertainty_fn="energy", energy_threshold=None)
    with pytest.raises(ValueError, match="energy_threshold"):
        route_sample(None, [1.0] * 7, cfg_no_thr)

    cfg = RoutingCalibrationConfig(
        uncertainty_fn="energy",
        temperature_t1=1.0,
        energy_threshold=3.5,
        tau_rule_accept=0.9,
        domain_rule_priors={"arxiv.org": 0.96},
    )
    # Tier-0 hit still leaves probs and raw_logits empty.
    d0 = route_sample({"label": "Learning", "rule_key": "arxiv.org"}, None, cfg)
    assert d0.tier_used == "tier0"
    assert d0.probs == ()
    assert d0.raw_logits == ()

    strong = [0.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    weak = [0.1, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0]
    d_accept = route_sample(None, strong, cfg)
    assert d_accept.tier_used == "tier1"
    assert d_accept.label == "Learning"
    assert math.isclose(d_accept.calibrated_conf or 0.0, energy_score(strong), abs_tol=1e-12)

    d_esc = route_sample(None, weak, cfg, t2_fn=lambda: "Tools")
    assert d_esc.tier_used == "tier2"
    assert d_esc.label == "Tools"

    # Vector scaling shifts predicted class without mutating raw_logits.
    cfg_vs = RoutingCalibrationConfig(
        vector_scales=(1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
        vector_biases=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0),
        tau_t1_accept=0.5,
    )
    d_vs = route_sample(None, strong, cfg_vs)
    assert d_vs.tier_used == "tier1"
    assert d_vs.label == "Tools"
    assert d_vs.raw_logits == tuple(strong)


def test_overflow_recursion_and_unavailable_tier1_escalation() -> None:
    huge_int = 10**400
    with pytest.raises(ValueError, match="finite"):
        softmax_temperature([huge_int, 0.0])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="finite"):
        energy_score([huge_int, 0.0])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="finite"):
        RoutingCalibrationConfig(temperature_t1=huge_int)  # type: ignore[arg-type]

    nested = "[" * 6000 + "]" * 6000
    with pytest.raises(ValueError, match="nesting depth"):
        RoutingCalibrationConfig.from_json(nested)

    cfg = RoutingCalibrationConfig(
        tau_rule_accept=0.9,
        domain_rule_priors={"noisy.blog": 0.6},
    )
    # Neither Tier-0 nor Tier-1 ran: escalated_from must honestly say "unavailable", not "tier1".
    d_unavail = route_sample(None, None, cfg, t2_fn=lambda: "Tools")
    assert d_unavail.tier_used == "tier2"
    assert d_unavail.escalated_from == "unavailable"
    assert d_unavail.label == "Tools"

    # Tier-0 ran and missed prior threshold, then Tier-1 was absent: keep escalated_from="tier0".
    d_from_t0 = route_sample(
        {"label": "News", "rule_key": "noisy.blog"},
        None,
        cfg,
        t2_fn=lambda: "Tools",
    )
    assert d_from_t0.tier_used == "tier2"
    assert d_from_t0.escalated_from == "tier0"
