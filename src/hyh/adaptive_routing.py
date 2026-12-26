"""Pure-stdlib adaptive cascade routing and uncertainty calibration primitives.

Zero third-party dependencies (no numpy, scipy, or torch). Designed for
local-first inference where Tier-0 rule hits, Tier-1 neural logits, and an
optional Tier-2 fallback must combine strictly without inventing missing
probabilities or silently masking invalid calibration parameters.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import json
import math
from typing import Any, Callable, Dict, Optional, Tuple

CANONICAL_LABELS: Tuple[str, ...] = (
    "Entertainment",
    "Learning",
    "News",
    "Other",
    "Shopping",
    "Social",
    "Tools",
)

CANONICAL_ID2LABEL: Dict[int, str] = {
    idx: label for idx, label in enumerate(CANONICAL_LABELS)
}

CANONICAL_LABEL2ID: Dict[str, int] = {
    label: idx for idx, label in enumerate(CANONICAL_LABELS)
}

VALID_UNCERTAINTY_METHODS: Tuple[str, ...] = ("msp", "margin", "entropy", "energy")
VALID_INPUT_MODES: Tuple[str, ...] = (
    "title_url_text",
    "title_url",
    "title_text",
    "title_only",
    "url_only",
    "text_only",
)
_CONFIG_FIELDS = frozenset(
    {
        "temperature_t1",
        "tau_rule_accept",
        "tau_t1_accept",
        "uncertainty_fn",
        "domain_rule_priors",
        "tier0_conflict_escalate",
        "experimental",
        "version",
        "vector_scales",
        "vector_biases",
        "conformal_alpha",
        "conformal_delta",
        "energy_threshold",
    }
)


def _require_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def _require_int(value: Any, name: str, *, min_value: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int (not bool), got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")
    return value


def _require_finite_float(value: Any, name: str) -> float:
    if hasattr(value, "item") and not isinstance(value, bool):
        value = value.item()
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{name} must be a finite real number (not bool), got {type(value).__name__}"
        )
    try:
        out = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite, got {value!r}") from exc
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return out


def _require_unit_interval(value: Any, name: str) -> float:
    out = _require_finite_float(value, name)
    if out < 0.0 or out > 1.0:
        raise ValueError(f"{name} must be in [0.0, 1.0], got {out}")
    return out


def _require_positive_finite(value: Any, name: str) -> float:
    out = _require_finite_float(value, name)
    if out <= 0.0:
        raise ValueError(f"{name} must be > 0.0, got {out}")
    return out


def _is_sequence_not_text(value: Any) -> bool:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        return False
    return isinstance(value, Sequence) or (
        hasattr(value, "__len__") and hasattr(value, "__getitem__")
    )


def _validate_clean_text(value: str, name: str, *, allow_newlines: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a str, got {type(value).__name__}")
    allowed_ctrl = {"\t", "\n", "\r"} if allow_newlines else {"\t"}
    for idx, ch in enumerate(value):
        cp = ord(ch)
        if cp == 0:
            raise ValueError(f"{name} contains a null byte at index {idx}")
        if 0xD800 <= cp <= 0xDFFF:
            raise ValueError(f"{name} contains a lone UTF-16 surrogate at index {idx}")
        if (cp < 0x20 and ch not in allowed_ctrl) or cp == 0x7F or (0x80 <= cp <= 0x9F):
            raise ValueError(f"{name} contains disallowed control character U+{cp:04X} at index {idx}")
    return value


def _validate_canonical_label(label: Any, name: str = "label") -> str:
    if not isinstance(label, str) or label not in CANONICAL_LABEL2ID:
        raise ValueError(f"{name} must be one of {CANONICAL_LABELS}, got {label!r}")
    return label


def format_classifier_input(
    title: Optional[str],
    url: Optional[str],
    text: Optional[str] = None,
    *,
    mode: str = "title_url_text",
    max_chars: int = 1000,
    sep_token: Optional[str] = None,
) -> str:
    """Format item fields for classifier input without hardcoding literal ``[SEP]``.

    Uses ``sep_token`` when explicitly provided, otherwise ``"\\n"``. Rejects
    null bytes, lone UTF-16 surrogates, and disallowed C0/C1 control characters.
    """
    if mode not in VALID_INPUT_MODES:
        raise ValueError(f"mode must be one of {VALID_INPUT_MODES}, got {mode!r}")
    max_len = _require_int(max_chars, "max_chars", min_value=1)

    if sep_token is None:
        sep = "\n"
    else:
        sep = _validate_clean_text(sep_token, "sep_token", allow_newlines=True)
        if sep == "":
            raise ValueError("sep_token must be non-empty when provided")

    clean_title = "" if title is None else _validate_clean_text(title, "title").strip()
    clean_url = "" if url is None else _validate_clean_text(url, "url").strip()
    clean_text = "" if text is None else _validate_clean_text(text, "text").strip()

    if mode == "title_url_text":
        candidates = (clean_title, clean_url, clean_text)
    elif mode == "title_url":
        candidates = (clean_title, clean_url)
    elif mode == "title_text":
        candidates = (clean_title, clean_text)
    elif mode == "title_only":
        candidates = (clean_title,)
    elif mode == "url_only":
        candidates = (clean_url,)
    else:
        candidates = (clean_text,)

    parts = [part for part in candidates if part]
    if not parts:
        return ""
    joined = sep.join(parts)
    if len(joined) > max_len:
        return joined[:max_len]
    return joined


def softmax_temperature(logits: Sequence[float], temperature: float = 1.0) -> Tuple[float, ...]:
    """Compute float64-safe temperature-scaled softmax via max-shifted log-sum-exp."""
    if not _is_sequence_not_text(logits):
        raise ValueError(f"logits must be a sequence of numbers, got {type(logits).__name__}")
    vals = [_require_finite_float(logits[i], f"logits[{i}]") for i in range(len(logits))]
    if not vals:
        raise ValueError("logits must be non-empty")
    temp = _require_positive_finite(temperature, "temperature")

    max_logit = max(vals)
    scaled_shifts: list[float] = []
    exps: list[float] = []
    for x in vals:
        diff = x - max_logit
        # diff is always <= 0.0; extreme negative values safely underflow to 0.0.
        z = diff / temp
        scaled_shifts.append(z)
        exps.append(0.0 if z < -745.0 else math.exp(z))

    denom = math.fsum(exps)
    if denom <= 0.0 or not math.isfinite(denom):
        raise ValueError("softmax denominator underflowed or became non-finite")
    log_denom = math.log(denom)
    probs = tuple(0.0 if (z - log_denom) < -745.0 else math.exp(z - log_denom) for z in scaled_shifts)
    return probs


def energy_score(logits: Sequence[float], temperature: float = 1.0) -> float:
    """Compute negated free energy ``-E(x; T) = T * logsumexp(logits / T)``.

    Uses a shift-safe formulation equivalent to
    ``T * (max_z + log(fsum(exp(z - max_z))))`` where ``z_i = logits[i] / T``:
    ``max_logit + T * log(fsum(exp((logits[i] - max_logit) / T)))`` so large
    magnitudes or small temperatures do not overflow intermediate divisions.
    Higher values indicate higher certainty / more in-distribution samples.
    """
    if not _is_sequence_not_text(logits):
        raise ValueError(f"logits must be a sequence of numbers, got {type(logits).__name__}")
    vals = [_require_finite_float(logits[i], f"logits[{i}]") for i in range(len(logits))]
    if not vals:
        raise ValueError("logits must be non-empty")
    temp = _require_positive_finite(temperature, "temperature")

    max_logit = max(vals)
    exps: list[float] = []
    for x in vals:
        diff = (x - max_logit) / temp
        exps.append(0.0 if diff < -745.0 else math.exp(diff))
    denom = math.fsum(exps)
    if denom <= 0.0 or not math.isfinite(denom):
        raise ValueError("energy log-sum-exp denominator became non-finite")
    out = max_logit + temp * math.log(denom)
    if not math.isfinite(out):
        raise ValueError("energy score overflowed to non-finite float")
    return float(out)


def uncertainty_score(probs: Sequence[float], method: str = "msp") -> float:
    """Return calibrated certainty in ``[0.0, 1.0]`` (higher means more confident).

    Supported methods:
    - ``"msp"``: maximum softmax probability.
    - ``"margin"``: difference between top-1 and top-2 probabilities.
    - ``"entropy"``: normalized certainty ``1 - H(p) / log(K)``.
    - ``"energy"``: rejected here; requires raw logits via ``energy_score``.
    """
    if method == "energy":
        raise ValueError("energy requires raw logits; use energy_score")
    if method not in VALID_UNCERTAINTY_METHODS:
        raise ValueError(f"method must be one of {VALID_UNCERTAINTY_METHODS}, got {method!r}")
    if not _is_sequence_not_text(probs):
        raise ValueError(f"probs must be a sequence of numbers, got {type(probs).__name__}")
    vals = [_require_unit_interval(probs[i], f"probs[{i}]") for i in range(len(probs))]
    if not vals:
        raise ValueError("probs must be non-empty")

    total = math.fsum(vals)
    if abs(total - 1.0) > 1e-5:
        raise ValueError(f"probs must sum to 1.0 within 1e-5, got {total}")

    k = len(vals)
    if method == "msp":
        score = max(vals)
    elif method == "margin":
        if k == 1:
            score = 1.0
        else:
            top2 = sorted(vals, reverse=True)
            score = top2[0] - top2[1]
    else:
        if k == 1:
            score = 1.0
        else:
            entropy = -math.fsum(p * math.log(p) for p in vals if p > 0.0)
            score = 1.0 - (entropy / math.log(k))

    if score < 0.0:
        return 0.0
    if score > 1.0:
        return 1.0
    return float(score)


def _validate_vector_param(
    values: Optional[Sequence[float]],
    name: str,
    *,
    strictly_positive: bool = False,
) -> Optional[Tuple[float, ...]]:
    if values is None:
        return None
    if not _is_sequence_not_text(values):
        raise ValueError(f"{name} must be a sequence of numbers or None, got {type(values).__name__}")
    if len(values) != len(CANONICAL_LABELS):
        raise ValueError(
            f"{name} length must equal {len(CANONICAL_LABELS)}, got {len(values)}"
        )
    checker = _require_positive_finite if strictly_positive else _require_finite_float
    return tuple(checker(values[i], f"{name}[{i}]") for i in range(len(values)))


@dataclass
class RoutingCalibrationConfig:
    """Validated, JSON-serializable adaptive routing calibration parameters."""

    temperature_t1: float = 1.0
    tau_rule_accept: float = 0.9
    tau_t1_accept: float = 0.75
    uncertainty_fn: str = "msp"
    domain_rule_priors: Dict[str, float] = field(default_factory=dict)
    tier0_conflict_escalate: bool = True
    experimental: bool = True
    version: int = 2
    vector_scales: Optional[Tuple[float, ...]] = None
    vector_biases: Optional[Tuple[float, ...]] = None
    conformal_alpha: Optional[float] = None
    conformal_delta: Optional[float] = None
    energy_threshold: Optional[float] = None

    def __post_init__(self) -> None:
        self.temperature_t1 = _require_positive_finite(self.temperature_t1, "temperature_t1")
        self.tau_rule_accept = _require_unit_interval(self.tau_rule_accept, "tau_rule_accept")
        self.tau_t1_accept = _require_unit_interval(self.tau_t1_accept, "tau_t1_accept")
        if not isinstance(self.uncertainty_fn, str) or self.uncertainty_fn not in VALID_UNCERTAINTY_METHODS:
            raise ValueError(
                f"uncertainty_fn must be one of {VALID_UNCERTAINTY_METHODS}, got {self.uncertainty_fn!r}"
            )
        if not isinstance(self.domain_rule_priors, Mapping):
            raise ValueError(
                f"domain_rule_priors must be a mapping, got {type(self.domain_rule_priors).__name__}"
            )
        validated_priors: Dict[str, float] = {}
        for key, val in self.domain_rule_priors.items():
            clean_key = _validate_clean_text(key, "domain_rule_priors key", allow_newlines=False).strip()
            if not clean_key:
                raise ValueError("domain_rule_priors keys must be non-empty strings")
            validated_priors[clean_key] = _require_unit_interval(
                val, f"domain_rule_priors[{clean_key!r}]"
            )
        self.domain_rule_priors = validated_priors
        self.tier0_conflict_escalate = _require_bool(
            self.tier0_conflict_escalate, "tier0_conflict_escalate"
        )
        self.experimental = _require_bool(self.experimental, "experimental")
        self.version = _require_int(self.version, "version", min_value=1)
        self.vector_scales = _validate_vector_param(
            self.vector_scales, "vector_scales", strictly_positive=True
        )
        self.vector_biases = _validate_vector_param(
            self.vector_biases, "vector_biases", strictly_positive=False
        )
        if self.conformal_alpha is not None:
            self.conformal_alpha = _require_unit_interval(self.conformal_alpha, "conformal_alpha")
        if self.conformal_delta is not None:
            delta = _require_finite_float(self.conformal_delta, "conformal_delta")
            if delta <= 0.0 or delta >= 1.0:
                raise ValueError(f"conformal_delta must be strictly in (0.0, 1.0), got {delta}")
            self.conformal_delta = delta
        if self.energy_threshold is not None:
            self.energy_threshold = _require_finite_float(self.energy_threshold, "energy_threshold")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "temperature_t1": self.temperature_t1,
            "tau_rule_accept": self.tau_rule_accept,
            "tau_t1_accept": self.tau_t1_accept,
            "uncertainty_fn": self.uncertainty_fn,
            "domain_rule_priors": dict(sorted(self.domain_rule_priors.items())),
            "tier0_conflict_escalate": self.tier0_conflict_escalate,
            "experimental": self.experimental,
            "version": self.version,
            "vector_scales": list(self.vector_scales) if self.vector_scales is not None else None,
            "vector_biases": list(self.vector_biases) if self.vector_biases is not None else None,
            "conformal_alpha": self.conformal_alpha,
            "conformal_delta": self.conformal_delta,
            "energy_threshold": self.energy_threshold,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RoutingCalibrationConfig:
        if not isinstance(data, Mapping):
            raise ValueError(f"config data must be a mapping, got {type(data).__name__}")
        unknown = sorted(str(k) for k in data.keys() if k not in _CONFIG_FIELDS)
        if unknown:
            raise ValueError(f"Unknown RoutingCalibrationConfig fields: {unknown}")
        kwargs: Dict[str, Any] = {}
        for key in _CONFIG_FIELDS:
            if key in data:
                kwargs[key] = data[key]
        return cls(**kwargs)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, allow_nan=False)

    @classmethod
    def from_json(cls, payload: str) -> RoutingCalibrationConfig:
        if not isinstance(payload, str):
            raise ValueError(f"JSON payload must be a str, got {type(payload).__name__}")

        def _reject_constant(token: str) -> Any:
            raise ValueError(f"Non-finite JSON constant not allowed: {token}")

        try:
            parsed = json.loads(payload, parse_constant=_reject_constant)
        except RecursionError as exc:
            raise ValueError("JSON payload exceeds maximum nesting depth") from exc
        return cls.from_dict(parsed)


@dataclass(frozen=True)
class RoutingDecision:
    """Result of routing a single sample through the Tier-0 / Tier-1 / Tier-2 cascade."""

    label: Optional[str]
    probs: Tuple[float, ...]
    raw_logits: Tuple[float, ...]
    calibrated_conf: Optional[float]
    tier_used: str
    escalated_from: Optional[str]
    abstain_reason: Optional[str]


def _extract_tier0_signal(
    tier0_signal: Optional[Mapping[str, Any]],
    config: RoutingCalibrationConfig,
) -> Tuple[Optional[str], Optional[float], bool, bool]:
    """Return ``(label, prior, has_conflict, matched)`` for a Tier-0 signal."""
    if tier0_signal is None:
        return None, None, False, False
    if not isinstance(tier0_signal, Mapping):
        raise ValueError(
            f"tier0_signal must be a mapping or None, got {type(tier0_signal).__name__}"
        )

    matched_raw = tier0_signal.get("matched")
    if matched_raw is not None:
        matched = _require_bool(matched_raw, "tier0_signal.matched")
        if not matched:
            return None, None, False, False

    conflict_raw = tier0_signal.get("conflict", False)
    has_conflict = _require_bool(conflict_raw, "tier0_signal.conflict")

    labels_field = tier0_signal.get("labels")
    if labels_field is not None:
        if not _is_sequence_not_text(labels_field):
            raise ValueError("tier0_signal.labels must be a sequence of canonical labels")
        distinct = {_validate_canonical_label(lbl, "tier0_signal.labels[]") for lbl in labels_field}
        if len(distinct) > 1:
            has_conflict = True

    raw_label = tier0_signal.get("label")
    label: Optional[str] = None
    if raw_label is not None:
        label = _validate_canonical_label(raw_label, "tier0_signal.label")

    if label is None and not has_conflict:
        return None, None, False, False

    rule_key: Optional[str] = None
    for candidate_key in ("rule_key", "rule_id", "domain"):
        val = tier0_signal.get(candidate_key)
        if val is not None:
            cleaned = _validate_clean_text(val, f"tier0_signal.{candidate_key}", allow_newlines=False).strip()
            if cleaned:
                rule_key = cleaned
                break

    prior: Optional[float] = None
    if rule_key is not None and rule_key in config.domain_rule_priors:
        prior = config.domain_rule_priors[rule_key]
    else:
        for prior_key in ("prior", "precision", "confidence"):
            if prior_key in tier0_signal and tier0_signal[prior_key] is not None:
                prior = _require_unit_interval(
                    tier0_signal[prior_key], f"tier0_signal.{prior_key}"
                )
                break

    return label, prior, has_conflict, True


def _validate_t1_logits(t1_logits: Optional[Sequence[float]]) -> Optional[Tuple[float, ...]]:
    if t1_logits is None:
        return None
    if not _is_sequence_not_text(t1_logits):
        raise ValueError(f"t1_logits must be a sequence of numbers or None, got {type(t1_logits).__name__}")
    vals = tuple(_require_finite_float(t1_logits[i], f"t1_logits[{i}]") for i in range(len(t1_logits)))
    if len(vals) != len(CANONICAL_LABELS):
        raise ValueError(
            f"t1_logits length must equal {len(CANONICAL_LABELS)}, got {len(vals)}"
        )
    return vals


def _resolve_t2_result(
    t2_fn: Callable[[], Any],
    *,
    fallback_probs: Tuple[float, ...],
    fallback_logits: Tuple[float, ...],
    fallback_conf: Optional[float],
    escalated_from: str,
) -> RoutingDecision:
    result = t2_fn()
    if result is None:
        return RoutingDecision(
            label=None,
            probs=fallback_probs,
            raw_logits=fallback_logits,
            calibrated_conf=fallback_conf,
            tier_used="abstain",
            escalated_from=escalated_from,
            abstain_reason="tier2_abstained",
        )
    if isinstance(result, str):
        label = _validate_canonical_label(result, "t2_fn result")
        return RoutingDecision(
            label=label,
            probs=fallback_probs,
            raw_logits=fallback_logits,
            calibrated_conf=fallback_conf,
            tier_used="tier2",
            escalated_from=escalated_from,
            abstain_reason=None,
        )
    if isinstance(result, Mapping):
        raw_label = result.get("label")
        if raw_label is None:
            reason = result.get("abstain_reason")
            reason_str = (
                _validate_clean_text(reason, "t2_fn.abstain_reason", allow_newlines=False)
                if reason is not None
                else "tier2_abstained"
            )
            return RoutingDecision(
                label=None,
                probs=fallback_probs,
                raw_logits=fallback_logits,
                calibrated_conf=fallback_conf,
                tier_used="abstain",
                escalated_from=escalated_from,
                abstain_reason=reason_str,
            )
        label = _validate_canonical_label(raw_label, "t2_fn.label")
        t2_conf = fallback_conf
        for key in ("calibrated_conf", "confidence"):
            if key in result and result[key] is not None:
                t2_conf = _require_unit_interval(result[key], f"t2_fn.{key}")
                break
        t2_probs = fallback_probs
        if "probs" in result and result["probs"] is not None:
            raw_p = result["probs"]
            if not _is_sequence_not_text(raw_p):
                raise ValueError("t2_fn.probs must be a sequence of floats")
            t2_probs = tuple(_require_unit_interval(p, f"t2_fn.probs[{i}]") for i, p in enumerate(raw_p))
            if len(t2_probs) != len(CANONICAL_LABELS) or abs(math.fsum(t2_probs) - 1.0) > 1e-5:
                raise ValueError("t2_fn.probs must match CANONICAL_LABELS length and sum to 1.0")
        t2_logits = fallback_logits
        if "raw_logits" in result and result["raw_logits"] is not None:
            validated = _validate_t1_logits(result["raw_logits"])
            t2_logits = validated if validated is not None else ()
        return RoutingDecision(
            label=label,
            probs=t2_probs,
            raw_logits=t2_logits,
            calibrated_conf=t2_conf,
            tier_used="tier2",
            escalated_from=escalated_from,
            abstain_reason=None,
        )
    raise ValueError(f"t2_fn must return a label str, mapping, or None; got {type(result).__name__}")


def route_sample(
    tier0_signal: Optional[Mapping[str, Any]],
    t1_logits: Optional[Sequence[float]],
    config: RoutingCalibrationConfig,
    *,
    t2_fn: Optional[Callable[[], Any]] = None,
) -> RoutingDecision:
    """Route one sample through Tier-0 rules, calibrated Tier-1, and lazy Tier-2.

    Missing Tier-1 logits or uncalibrated Tier-0 signals never invent fake
    probabilities; when no tier can accept safely, returns ``tier_used="abstain"``
    with ``label=None`` and an explicit ``abstain_reason``.
    """
    if not isinstance(config, RoutingCalibrationConfig):
        raise ValueError(
            f"config must be a RoutingCalibrationConfig, got {type(config).__name__}"
        )
    if config.uncertainty_fn == "energy" and config.energy_threshold is None:
        raise ValueError("energy_threshold must be set when uncertainty_fn == 'energy'")
    if t2_fn is not None and not callable(t2_fn):
        raise ValueError("t2_fn must be callable or None")

    t0_label, t0_prior, t0_conflict, t0_matched = _extract_tier0_signal(tier0_signal, config)
    escalated_from: Optional[str] = None

    if t0_matched:
        conflict_blocks = t0_conflict and config.tier0_conflict_escalate
        can_accept_t0 = (
            not conflict_blocks
            and t0_label is not None
            and t0_prior is not None
            and t0_prior >= config.tau_rule_accept
        )
        if can_accept_t0:
            return RoutingDecision(
                label=t0_label,
                probs=(),
                raw_logits=(),
                calibrated_conf=t0_prior,
                tier_used="tier0",
                escalated_from=None,
                abstain_reason=None,
            )
        escalated_from = "tier0"

    raw_logits = _validate_t1_logits(t1_logits)
    if raw_logits is None:
        reason = "tier0_conflict_no_t1" if (t0_conflict and config.tier0_conflict_escalate) else "tier1_unavailable"
        if t2_fn is not None:
            return _resolve_t2_result(
                t2_fn,
                fallback_probs=(),
                fallback_logits=(),
                fallback_conf=None,
                escalated_from=escalated_from or "unavailable",
            )
        return RoutingDecision(
            label=None,
            probs=(),
            raw_logits=(),
            calibrated_conf=None,
            tier_used="abstain",
            escalated_from=escalated_from,
            abstain_reason=reason,
        )

    if config.vector_scales is not None or config.vector_biases is not None:
        scales = config.vector_scales if config.vector_scales is not None else (1.0,) * len(raw_logits)
        biases = config.vector_biases if config.vector_biases is not None else (0.0,) * len(raw_logits)
        scaled_logits = tuple(scales[i] * raw_logits[i] + biases[i] for i in range(len(raw_logits)))
    else:
        scaled_logits = raw_logits

    probs = softmax_temperature(scaled_logits, temperature=config.temperature_t1)
    if config.uncertainty_fn == "energy":
        assert config.energy_threshold is not None
        conf = energy_score(scaled_logits, temperature=config.temperature_t1)
        accept_t1 = conf >= config.energy_threshold
    else:
        conf = uncertainty_score(probs, method=config.uncertainty_fn)
        accept_t1 = conf >= config.tau_t1_accept

    best_idx = max(range(len(probs)), key=lambda idx: (probs[idx], -idx))
    pred_label = CANONICAL_LABELS[best_idx]

    if accept_t1:
        return RoutingDecision(
            label=pred_label,
            probs=probs,
            raw_logits=raw_logits,
            calibrated_conf=conf,
            tier_used="tier1",
            escalated_from=escalated_from,
            abstain_reason=None,
        )

    if t2_fn is not None:
        return _resolve_t2_result(
            t2_fn,
            fallback_probs=probs,
            fallback_logits=raw_logits,
            fallback_conf=conf,
            escalated_from="tier1",
        )

    return RoutingDecision(
        label=None,
        probs=probs,
        raw_logits=raw_logits,
        calibrated_conf=conf,
        tier_used="abstain",
        escalated_from="tier1",
        abstain_reason="low_confidence_no_t2",
    )


__all__ = [
    "CANONICAL_ID2LABEL",
    "CANONICAL_LABEL2ID",
    "CANONICAL_LABELS",
    "RoutingCalibrationConfig",
    "RoutingDecision",
    "VALID_INPUT_MODES",
    "VALID_UNCERTAINTY_METHODS",
    "energy_score",
    "format_classifier_input",
    "route_sample",
    "softmax_temperature",
    "uncertainty_score",
]
