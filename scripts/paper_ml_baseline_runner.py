"""Zero-leakage baseline prediction harness for Information Diet Manager paper runs.

Generates prediction JSONL files compatible with ``scripts/run_paper_experiments.py``
(``--predictions-dir``) alongside a SHA-256-verified ``harness_provenance.json``.

Built-in baselines (zero downloads, zero sklearn required):
  - ``tier0_rules`` -> ``tier0.jsonl``: invokes the real ``src/lsj`` domain/keyword
    rule engine (``default_classify_rules.json``), never peeking at ``gold`` labels.
  - ``tier1_mnb_chargram`` -> ``tier1_mnb_chargram.jsonl``: pure-stdlib bilingual
    (ZH char 1-3 grams + EN word & char 3-4 grams) Multinomial Naive Bayes classifier
    trained strictly on ``train`` (or ``cal`` with an explicit warning flag when
    ``train`` is absent — NEVER ``test``), emitting finite unshifted float64
    log-posterior ``logits`` in ``CANONICAL_LABELS`` order.

Optional plug-in hooks (never invoked automatically, zero implicit fallbacks):
  - ``tier1_onnx`` -> ``tier1_onnx.jsonl`` (requires ``--onnx-model-dir`` and installed
    ``onnxruntime``; exits with code 2 if unavailable).
  - ``tier2_ollama`` -> ``tier2_ollama.jsonl`` (requires ``--ollama-url`` +
    ``--ollama-model``; strictly loopback-only ``127.0.0.1`` / ``localhost`` / ``[::1]``).
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import logging
import math
import os
from pathlib import Path
import platform
import random
import re
import subprocess
import sys
import time
import types
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.hyh.adaptive_routing import (  # noqa: E402
    CANONICAL_ID2LABEL,
    CANONICAL_LABEL2ID,
    CANONICAL_LABELS,
    VALID_INPUT_MODES,
    format_classifier_input,
)

SMOKE_STAMP = "SYNTHETIC_SMOKE_ONLY"
FROZEN_STAMP = "FROZEN_EVAL"
EXIT_CONFIG_OR_GATE_ERROR = 2

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+")
_LATIN_RUN_RE = re.compile(r"[a-z0-9]+")
_CANONICAL_LOWER_MAP: Dict[str, str] = {lbl.lower(): lbl for lbl in CANONICAL_LABELS}
_LSJ_CLASSIFIER_PATH = ROOT / "src" / "lsj" / "src" / "algorithms" / "classifier.py"
_LSJ_RULES_PATH = ROOT / "src" / "lsj" / "src" / "algorithms" / "rules" / "default_classify_rules.json"
_LSJ_ALGO_DIR = ROOT / "src" / "lsj" / "src" / "algorithms"

_OLLAMA_PROMPT_TEMPLATE = (
    "Classify this webpage into exactly ONE category from:\n"
    "Entertainment, Learning, News, Other, Shopping, Social, Tools.\n"
    "Judge by reading purpose and content nutrition, not productivity bias.\n"
    "Reply with ONLY the single category label.\n\n"
    "{text}\n\nCategory:"
)


class HarnessError(RuntimeError):
    """Fail-closed configuration, integrity, leakage, or optional-runtime error."""

    def __init__(self, message: str, exit_code: int = EXIT_CONFIG_OR_GATE_ERROR) -> None:
        super().__init__(message)
        self.exit_code = int(exit_code)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            obj = json.loads(stripped)
            if not isinstance(obj, dict):
                raise HarnessError(f"{path}:{line_no}: expected JSON object")
            rows.append(obj)
    return rows


def _canonicalize_label(raw: Any, *, context: str = "label") -> str:
    if isinstance(raw, int) and not isinstance(raw, bool):
        if raw in CANONICAL_ID2LABEL:
            return CANONICAL_ID2LABEL[raw]
        raise HarnessError(f"Unknown integer {context}: {raw!r}")
    if not isinstance(raw, str):
        raise HarnessError(f"Invalid {context} type {type(raw).__name__}: {raw!r}")
    key = raw.strip().lower()
    if key in _CANONICAL_LOWER_MAP:
        return _CANONICAL_LOWER_MAP[key]
    raise HarnessError(f"Unknown {context}: {raw!r}; expected one of {CANONICAL_LABELS}")


def _latency_summary(latencies_ms: Sequence[float]) -> Dict[str, Optional[float]]:
    if not latencies_ms:
        return {"min": None, "mean": None, "p50": None, "p95": None, "max": None, "sum": 0.0}
    ordered = sorted(float(x) for x in latencies_ms)
    n = len(ordered)

    def _pct(p: float) -> float:
        if n == 1:
            return ordered[0]
        pos = p * (n - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        frac = pos - lo
        return ordered[lo] * (1.0 - frac) + ordered[hi] * frac

    return {
        "min": round(ordered[0], 6),
        "mean": round(math.fsum(ordered) / n, 6),
        "p50": round(_pct(0.50), 6),
        "p95": round(_pct(0.95), 6),
        "max": round(ordered[-1], 6),
        "sum": round(math.fsum(ordered), 6),
    }


def _git_provenance() -> Dict[str, Any]:
    sha: Optional[str] = None
    dirty: Optional[bool] = None
    try:
        r_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if r_sha.returncode == 0 and r_sha.stdout.strip():
            sha = r_sha.stdout.strip()
        r_st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if r_st.returncode == 0:
            dirty = bool(r_st.stdout.strip())
    except Exception:
        pass
    return {"git_sha": sha, "git_dirty": dirty}


def _clean_text_field(val: Any) -> str:
    if val is None:
        return ""
    return str(val)


def _select_input_fields(
    record: Mapping[str, Any],
    *,
    input_mode: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    title = _clean_text_field(record.get("title"))
    url = _clean_text_field(record.get("url"))
    text = _clean_text_field(record.get("text"))
    if input_mode == "title_url_text":
        return title, url, text
    if input_mode == "title_url":
        return title, url, None
    if input_mode == "title_text":
        return title, None, text
    if input_mode == "title_only":
        return title, None, None
    if input_mode == "url_only":
        return None, url, None
    if input_mode == "text_only":
        return None, None, text
    raise HarnessError(f"Unsupported input_mode {input_mode!r}; expected one of {VALID_INPUT_MODES}")


def _validate_and_load_inputs(
    gold_path: Path,
    splits_path: Path,
) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str], List[str], Dict[str, str]]:
    """Fail-closed loader verifying leakage gates, SHA-256 hash, and disjoint splits."""
    if not gold_path.is_file():
        raise HarnessError(f"Gold JSONL not found: {gold_path}")
    if not splits_path.is_file():
        raise HarnessError(f"Splits JSON not found: {splits_path}")

    gold_sha = _sha256_file(gold_path)
    splits_sha = _sha256_file(splits_path)

    try:
        splits_obj = json.loads(splits_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HarnessError(f"Invalid JSON in splits file {splits_path}: {exc}") from exc
    if not isinstance(splits_obj, dict):
        raise HarnessError(f"Splits file {splits_path} must contain a JSON object")

    audit_obj = splits_obj.get("leakage_audit")
    if isinstance(audit_obj, dict) and audit_obj.get("all_checks_passed") is not True:
        raise HarnessError(f"splits.json failed leakage_audit gate: {audit_obj}")
    cert_obj = splits_obj.get("leakage_certificate")
    if isinstance(cert_obj, dict) and cert_obj.get("passed") is not True:
        raise HarnessError(f"splits.json failed leakage_certificate gate: {cert_obj}")

    expected_sha = splits_obj.get("gold_sha256")
    if expected_sha is not None and str(expected_sha).strip():
        if str(expected_sha).strip().lower() != gold_sha.lower():
            raise HarnessError(
                f"gold_sha256 mismatch: splits.json expects {expected_sha}, got {gold_sha}"
            )

    raw_splits = splits_obj.get("splits")
    if not isinstance(raw_splits, dict):
        raise HarnessError("splits.json must contain a 'splits' object with 'cal' and 'test'")
    if "cal" not in raw_splits or "test" not in raw_splits:
        raise HarnessError("splits.json 'splits' must contain both 'cal' and 'test' lists")

    def _validate_uid_list(raw_list: Any, name: str, *, allow_empty: bool = False) -> List[str]:
        if not isinstance(raw_list, list):
            raise HarnessError(f"splits['{name}'] must be a list of doc_uid strings")
        uids = [str(u).strip() for u in raw_list]
        if any(not u for u in uids):
            raise HarnessError(f"splits['{name}'] contains an empty doc_uid")
        if len(uids) != len(set(uids)):
            raise HarnessError(f"splits['{name}'] contains duplicate doc_uid entries")
        if not allow_empty and not uids:
            raise HarnessError(f"splits['{name}'] must be non-empty")
        return uids

    train_uids = _validate_uid_list(raw_splits.get("train", []), "train", allow_empty=True) if "train" in raw_splits and raw_splits["train"] is not None else []
    cal_uids = _validate_uid_list(raw_splits["cal"], "cal", allow_empty=False)
    test_uids = _validate_uid_list(raw_splits["test"], "test", allow_empty=False)

    train_set = set(train_uids)
    cal_set = set(cal_uids)
    test_set = set(test_uids)
    if not cal_set.isdisjoint(test_set):
        sample = sorted(cal_set & test_set)[:5]
        raise HarnessError(f"cal and test splits overlap: {sample}")
    if train_set and not train_set.isdisjoint(cal_set):
        sample = sorted(train_set & cal_set)[:5]
        raise HarnessError(f"train and cal splits overlap: {sample}")
    if train_set and not train_set.isdisjoint(test_set):
        sample = sorted(train_set & test_set)[:5]
        raise HarnessError(f"train and test splits overlap: {sample}")

    gold_rows = _read_jsonl(gold_path)
    gold_by_uid: Dict[str, Dict[str, Any]] = {}
    for idx, row in enumerate(gold_rows, start=1):
        uid = str(row.get("doc_uid") or "").strip()
        if not uid:
            raise HarnessError(f"{gold_path}:{idx}: missing doc_uid")
        if uid in gold_by_uid:
            raise HarnessError(f"{gold_path}:{idx}: duplicate doc_uid {uid!r}")
        gold_by_uid[uid] = row

    all_required = sorted(train_set | cal_set | test_set)
    missing = [u for u in all_required if u not in gold_by_uid]
    if missing:
        raise HarnessError(f"splits.json references {len(missing)} doc_uid(s) missing from gold.jsonl (e.g. {missing[0]!r})")

    hashes = {str(gold_path): gold_sha, str(splits_path): splits_sha}
    return gold_by_uid, train_uids, cal_uids, test_uids, hashes


def _build_synthetic_smoke_inputs(seed: int) -> Tuple[Dict[str, Dict[str, Any]], List[str], List[str], List[str]]:
    """Build deterministic bilingual synthetic records strictly for smoke checks."""
    rng = random.Random(seed)
    templates: Dict[str, Tuple[Tuple[str, str, str], Tuple[str, str, str]]] = {
        "Entertainment": (
            ("https://bilibili.com/video/BV1syn", "纪录片影评与电影配乐解析", "深入探讨经典电影长镜头摄影与独立动漫叙事节奏，包含交响乐赏析。"),
            ("https://letterboxd.com/film/syn", "Classic Cinema Retrospective Podcast", "Film critics revisit documentary montage techniques and indie game soundtracks."),
        ),
        "Learning": (
            ("https://arxiv.org/abs/2612.0001", "从零开始理解算法与机器学习教程", "系统梳理概率统计、线性代数、认知科学论文以及开源代码练习题解。"),
            ("https://developer.mozilla.org/en-US/docs/syn", "Machine Learning Documentation Tutorial", "Comprehensive research paper guide covering neuroscience, linguistics, and Python exercises."),
        ),
        "News": (
            ("https://reuters.com/world/syn", "国际财经晚报与宏观经济通胀通报", "记者深度报道央行政策发布、季度财报以及最新国际突发时政资讯。"),
            ("https://bbc.com/news/syn", "Breaking News Quarterly Inflation Briefing", "Correspondents summarize diplomatic accords, global trade updates, and fiscal policy reports."),
        ),
        "Other": (
            ("https://misc-notes.example.org/entry", "日常随笔记录与个人备忘摘录", "记录周末散步路线、植物观察笔记与整理书架时的零散想法片段。"),
            ("https://archive-misc.example.org/memo", "Personal Walk Memo Fragment", "Brief uncategorized observation note written on a quiet rainy afternoon walk."),
        ),
        "Shopping": (
            ("https://taobao.com/item/syn", "机械键盘旗舰店促销开箱测评", "双十一优惠券满减与包邮折扣清单，比较轴体手感、价格和售后物流。"),
            ("https://amazon.com/dp/syn", "Ergonomic Desk Unboxing Discount Guide", "Ecommerce price comparison highlighting seasonal coupon deals, shipping terms, and buyer reviews."),
        ),
        "Social": (
            ("https://zhihu.com/question/syn", "知乎热榜讨论与网友观点社区问答", "论坛成员在朋友圈与群聊分享日常体验，围绕热门话题展开长帖互动讨论。"),
            ("https://reddit.com/r/syn", "Community Forum Discussion Thread", "Members debate everyday habits, exchange replies, and react across community conversations."),
        ),
        "Tools": (
            ("https://notion.so/syn/workflow", "自动化工作流与PDF格式转换工具", "汇总浏览器截图、日历闹钟、邮箱网盘、翻译记事本与效率快捷键配置。"),
            ("https://obsidian.md/syn/setup", "Local Productivity Workflow Automation", "Utility setup combining PDF conversion, calendar sync, cloud drive backup, and quick translation."),
        ),
    }

    gold_by_uid: Dict[str, Dict[str, Any]] = {}
    train_uids: List[str] = []
    cal_uids: List[str] = []
    test_uids: List[str] = []

    n_per_class = 18  # 9 train, 4 cal, 5 test -> 126 total
    counter = 0
    for cat in CANONICAL_LABELS:
        zh_tpl, en_tpl = templates[cat]
        for j in range(n_per_class):
            uid = f"syn_ml_{counter:04d}"
            counter += 1
            lang = "zh" if j % 2 == 0 else "en"
            base_url, base_title, base_text = zh_tpl if lang == "zh" else en_tpl
            token = f"k{rng.randrange(1000, 9999)}"
            status = "ok" if j % 5 != 0 else "truncated"
            gold_by_uid[uid] = {
                "doc_uid": uid,
                "category": cat,
                "lang": lang,
                "extraction_status": status,
                "url": f"{base_url}/{j}?ref={token}" if j % 6 != 0 else f"https://unlisted{j}.example.org/p/{token}",
                "title": f"{base_title} #{j}",
                "text": f"{base_text} {token}",
            }
            if j < 9:
                train_uids.append(uid)
            elif j < 13:
                cal_uids.append(uid)
            else:
                test_uids.append(uid)

    return gold_by_uid, train_uids, cal_uids, test_uids


def _load_lsj_content_classifier() -> Tuple[Any, Callable[[str], Tuple[str, str]]]:
    """Import and instantiate the real ``src/lsj`` ContentClassifier (rules only)."""
    if not _LSJ_CLASSIFIER_PATH.is_file():
        raise HarnessError(f"src/lsj classifier not found at {_LSJ_CLASSIFIER_PATH}")
    if not _LSJ_RULES_PATH.is_file():
        raise HarnessError(f"src/lsj default rules not found at {_LSJ_RULES_PATH}")

    algo_dir_str = str(_LSJ_ALGO_DIR)
    added_path = False
    if algo_dir_str not in sys.path:
        sys.path.insert(0, algo_dir_str)
        added_path = True

    injected_pandas = False
    saved_pandas = sys.modules.get("pandas")
    try:
        try:
            import pandas  # noqa: F401
        except ImportError:
            stub_pd = types.ModuleType("pandas")
            stub_pd.DataFrame = object  # type: ignore[attr-defined]
            sys.modules["pandas"] = stub_pd
            injected_pandas = True

        # Ensure `utils.logger` resolves to src/lsj/src/algorithms/utils/logger.py.
        saved_utils = sys.modules.get("utils")
        saved_utils_logger = sys.modules.get("utils.logger")
        logger_path = _LSJ_ALGO_DIR / "utils" / "logger.py"
        if logger_path.is_file():
            lsj_utils_pkg = types.ModuleType("utils")
            lsj_utils_pkg.__path__ = [str(_LSJ_ALGO_DIR / "utils")]
            log_spec = importlib.util.spec_from_file_location("utils.logger", logger_path)
            if log_spec is None or log_spec.loader is None:
                raise HarnessError(f"Failed to load spec for {logger_path}")
            log_mod = importlib.util.module_from_spec(log_spec)
            log_spec.loader.exec_module(log_mod)
            lsj_utils_pkg.logger = log_mod  # type: ignore[attr-defined]
            sys.modules["utils"] = lsj_utils_pkg
            sys.modules["utils.logger"] = log_mod

        try:
            spec = importlib.util.spec_from_file_location("_idm_lsj_classifier", _LSJ_CLASSIFIER_PATH)
            if spec is None or spec.loader is None:
                raise HarnessError(f"Failed to load spec for {_LSJ_CLASSIFIER_PATH}")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            # Keep per-row rule matching quiet and fast.
            mod_logger = getattr(mod, "logger", None)
            if mod_logger is not None:
                mod_logger.setLevel(logging.WARNING)
            clf_cls = getattr(mod, "ContentClassifier", None)
            if clf_cls is None:
                raise HarnessError("ContentClassifier class missing from src/lsj classifier module")
            clf = clf_cls(model_path=None)
            extract_fn = getattr(mod, "_extract_host_and_path", None)
            if not callable(extract_fn):
                raise HarnessError("_extract_host_and_path helper missing from src/lsj classifier module")
            return clf, extract_fn
        finally:
            if saved_utils is None:
                sys.modules.pop("utils", None)
            else:
                sys.modules["utils"] = saved_utils
            if saved_utils_logger is None:
                sys.modules.pop("utils.logger", None)
            else:
                sys.modules["utils.logger"] = saved_utils_logger
    finally:
        if injected_pandas:
            if saved_pandas is None:
                sys.modules.pop("pandas", None)
            else:
                sys.modules["pandas"] = saved_pandas
        if added_path:
            try:
                sys.path.remove(algo_dir_str)
            except ValueError:
                pass


def _inspect_lsj_rule_signal(
    clf: Any,
    extract_host_and_path: Callable[[str], Tuple[str, str]],
    *,
    title: str,
    url: str,
    body_text: str,
    winning_label: Optional[str],
) -> Dict[str, Any]:
    """Derive rule_key, hit_field, and multi-category conflict flag from compiled LSJ rules."""
    if winning_label is None:
        return {
            "matched": False,
            "label": None,
            "rule_key": None,
            "conflict": False,
            "hit_field": None,
            "matched_categories": [],
        }

    domain_rules, keyword_rules = clf._get_compiled_rule_sets()
    matched_categories: List[str] = []
    seen_cats = set()

    def _record_cat(cat: str) -> None:
        if cat not in seen_cats:
            seen_cats.add(cat)
            matched_categories.append(cat)

    hit_field: Optional[str] = None
    rule_key: Optional[str] = None

    def _set_first(field_name: str, key: str) -> None:
        nonlocal hit_field, rule_key
        if hit_field is None:
            hit_field = field_name
            rule_key = key

    url_lower = url.lower() if url else ""
    title_lower = title.lower() if title else ""
    body_lower = body_text.lower() if body_text else ""

    # 1. URL anchored domain/path rules (mirrors ContentClassifier.predict_by_rules).
    if url:
        hostname, path = extract_host_and_path(url)
        if hostname:
            for category, rule_host, rule_path, _match_len, _pattern in domain_rules:
                if hostname == rule_host or hostname.endswith(f".{rule_host}"):
                    if not rule_path or path == rule_path or path.startswith(f"{rule_path}/"):
                        _record_cat(category)
                        _set_first("url_domain", f"url_domain:{rule_host}{rule_path}")

    # 2. Field order: URL keywords -> Title domain/keywords -> Body domain/keywords.
    for field_prefix, content, check_dom in (
        ("url", url_lower, False),
        ("title", title_lower, True),
        ("body", body_lower, True),
    ):
        if not content:
            continue
        if check_dom:
            for category, rule_host, rule_path, _match_len, pattern in domain_rules:
                if pattern.search(content):
                    _record_cat(category)
                    _set_first(f"{field_prefix}_domain", f"{field_prefix}_domain:{rule_host}{rule_path}")
        for category, pattern in keyword_rules:
            match = pattern.search(content)
            if match:
                _record_cat(category)
                tok = match.group(0).strip().lower()
                _set_first(f"{field_prefix}_kw", f"{field_prefix}_kw:{category}:{tok}")

    matched_categories.sort()
    return {
        "matched": True,
        "label": winning_label,
        "rule_key": rule_key,
        "conflict": len(matched_categories) > 1,
        "hit_field": hit_field,
        "matched_categories": matched_categories,
    }


def _run_tier0_rules(
    eval_uids: Sequence[str],
    features_by_uid: Mapping[str, Tuple[Optional[str], Optional[str], Optional[str]]],
    *,
    max_chars: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    clf, extract_host_and_path = _load_lsj_content_classifier()
    rows: List[Dict[str, Any]] = []
    latencies: List[float] = []
    hit_count = 0
    conflict_count = 0

    for uid in eval_uids:
        raw_title, raw_url, raw_text = features_by_uid[uid]
        # Respect the exact input_mode field selection and cap length identically across models.
        title = (raw_title or "")[:max_chars]
        url = raw_url or ""
        body_text = (raw_text or "")[:max_chars]

        t0 = time.perf_counter()
        raw_pred = clf.predict_by_rules(
            text=title,
            url=url or None,
            body_text=body_text or None,
        )
        winning_label = _canonicalize_label(raw_pred, context="tier0_rule_pred") if raw_pred is not None else None
        signal = _inspect_lsj_rule_signal(
            clf,
            extract_host_and_path,
            title=title,
            url=url,
            body_text=body_text,
            winning_label=winning_label,
        )
        lat_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(lat_ms)

        rule_hit = winning_label is not None
        if rule_hit:
            hit_count += 1
        if signal["conflict"]:
            conflict_count += 1

        rows.append(
            {
                "doc_uid": uid,
                "model": "tier0_rules",
                "pred": winning_label if winning_label is not None else "Other",
                "rule_hit": rule_hit,
                "tier0_signal": signal,
                "latency_ms": round(lat_ms, 6),
                "probs": None,
                "logits": None,
            }
        )

    n = len(eval_uids)
    meta = {
        "model_name": "tier0_rules",
        "lsj_classifier_path": str(_LSJ_CLASSIFIER_PATH),
        "lsj_rules_path": str(_LSJ_RULES_PATH),
        "lsj_rules_sha256": _sha256_file(_LSJ_RULES_PATH),
        "rule_hit_count": hit_count,
        "rule_hit_rate": round(hit_count / n, 6) if n else None,
        "conflict_count": conflict_count,
        "conflict_rate": round(conflict_count / n, 6) if n else None,
        "latency_ms_stats": _latency_summary(latencies),
    }
    return rows, meta


def extract_bilingual_features(text: str) -> Counter[str]:
    """Extract ZH char 1-3 grams and EN word + char 3-4 grams (pure stdlib)."""
    counts: Counter[str] = Counter()
    if not text:
        return counts
    norm = unicodedata.normalize("NFKC", text).lower()

    for run in _CJK_RUN_RE.findall(norm):
        rlen = len(run)
        for i in range(rlen):
            counts[f"zc1:{run[i]}"] += 1
            if i + 2 <= rlen:
                counts[f"zc2:{run[i : i + 2]}"] += 1
            if i + 3 <= rlen:
                counts[f"zc3:{run[i : i + 3]}"] += 1

    for tok in _LATIN_RUN_RE.findall(norm):
        tlen = len(tok)
        if tlen >= 2:
            counts[f"ew:{tok}"] += 1
        if tlen >= 3:
            for i in range(tlen - 2):
                counts[f"ec3:{tok[i : i + 3]}"] += 1
        if tlen >= 4:
            for i in range(tlen - 3):
                counts[f"ec4:{tok[i : i + 4]}"] += 1

    return counts


class BilingualMultinomialNB:
    """Pure-stdlib float64 Multinomial Naive Bayes over bilingual char/word n-grams."""

    def __init__(self, alpha: float = 1.0) -> None:
        if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not math.isfinite(alpha) or alpha <= 0.0:
            raise HarnessError(f"MNB smoothing alpha must be finite and > 0, got {alpha!r}")
        self.alpha = float(alpha)
        self.n_classes = len(CANONICAL_LABELS)
        self.vocab: set[str] = set()
        self.class_doc_counts: List[int] = [0] * self.n_classes
        self.log_priors: List[float] = [0.0] * self.n_classes
        self.log_probs: List[Dict[str, float]] = [{} for _ in range(self.n_classes)]
        self.log_default: List[float] = [0.0] * self.n_classes

    def fit(self, texts: Sequence[str], labels: Sequence[str]) -> "BilingualMultinomialNB":
        if len(texts) != len(labels):
            raise HarnessError("MNB fit received mismatched texts and labels lengths")
        if not texts:
            raise HarnessError("MNB fit requires at least one training document")

        feat_counts: List[Counter[str]] = [Counter() for _ in range(self.n_classes)]
        total_tokens: List[int] = [0] * self.n_classes
        self.class_doc_counts = [0] * self.n_classes
        self.vocab = set()

        for text, raw_label in zip(texts, labels):
            cid = CANONICAL_LABEL2ID[_canonicalize_label(raw_label, context="train_label")]
            self.class_doc_counts[cid] += 1
            feats = extract_bilingual_features(text)
            for feat, cnt in feats.items():
                feat_counts[cid][feat] += cnt
                total_tokens[cid] += cnt
                self.vocab.add(feat)

        n_docs = len(texts)
        v_size = max(1, len(self.vocab))
        a = self.alpha

        self.log_priors = [
            math.log((self.class_doc_counts[c] + a) / (n_docs + a * self.n_classes))
            for c in range(self.n_classes)
        ]
        self.log_probs = []
        self.log_default = []
        for c in range(self.n_classes):
            denom = total_tokens[c] + a * v_size
            if denom <= 0.0 or not math.isfinite(denom):
                raise HarnessError("Invalid MNB normalization denominator")
            self.log_default.append(math.log(a / denom))
            self.log_probs.append(
                {feat: math.log((cnt + a) / denom) for feat, cnt in feat_counts[c].items()}
            )
        return self

    def predict_logits(self, text: str) -> List[float]:
        feats = extract_bilingual_features(text)
        active = [(f, cnt) for f, cnt in feats.items() if f in self.vocab]
        logits: List[float] = []
        for c in range(self.n_classes):
            lp_map = self.log_probs[c]
            lp_def = self.log_default[c]
            # Unshifted log joint score log P(y=c) + log P(x|y=c) preserves evidence magnitude
            # for energy gating while remaining strictly finite in float64.
            score = self.log_priors[c] + math.fsum(cnt * lp_map.get(f, lp_def) for f, cnt in active)
            if not math.isfinite(score):
                raise HarnessError(f"Non-finite MNB logit computed for class {CANONICAL_ID2LABEL[c]}")
            logits.append(float(score))
        return logits


def _run_tier1_mnb(
    train_uids: Sequence[str],
    train_labels_by_uid: Mapping[str, str],
    eval_uids: Sequence[str],
    formatted_texts_by_uid: Mapping[str, str],
    *,
    alpha: float,
    train_split_used: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    train_texts = [formatted_texts_by_uid[u] for u in train_uids]
    train_labels = [train_labels_by_uid[u] for u in train_uids]

    t_fit_start = time.perf_counter()
    model = BilingualMultinomialNB(alpha=alpha).fit(train_texts, train_labels)
    fit_ms = (time.perf_counter() - t_fit_start) * 1000.0

    rows: List[Dict[str, Any]] = []
    latencies: List[float] = []
    for uid in eval_uids:
        t0 = time.perf_counter()
        logits = model.predict_logits(formatted_texts_by_uid[uid])
        pred_idx = max(range(len(CANONICAL_LABELS)), key=lambda i: (logits[i], -i))
        pred = CANONICAL_ID2LABEL[pred_idx]
        lat_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(lat_ms)
        rows.append(
            {
                "doc_uid": uid,
                "model": "tier1_mnb_chargram",
                "pred": pred,
                "logits": logits,
                "probs": None,
                "latency_ms": round(lat_ms, 6),
            }
        )

    meta = {
        "model_name": "tier1_mnb_chargram",
        "feature_extractor": "zh_char_1_3+en_word+en_char_3_4",
        "alpha": float(alpha),
        "train_split_used": train_split_used,
        "n_train_docs": len(train_uids),
        "vocab_size": len(model.vocab),
        "class_doc_counts": {CANONICAL_ID2LABEL[i]: model.class_doc_counts[i] for i in range(len(CANONICAL_LABELS))},
        "fit_wall_ms": round(fit_ms, 6),
        "latency_measurement": "per_item_wall_ms",
        "latency_ms_stats": _latency_summary(latencies),
    }
    return rows, meta


def _run_tier1_onnx(
    onnx_model_dir: Path,
    eval_uids: Sequence[str],
    formatted_texts_by_uid: Mapping[str, str],
    *,
    max_length: int,
    batch_size: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if importlib.util.find_spec("onnxruntime") is None:
        raise HarnessError(
            "Requested --onnx-model-dir, but 'onnxruntime' is not installed in this environment. "
            "Install onnxruntime + numpy into an isolated inference venv (no silent fallback).",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    if importlib.util.find_spec("numpy") is None:
        raise HarnessError(
            "Requested --onnx-model-dir, but 'numpy' is not installed in this environment. "
            "No silent fallback.",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    if not onnx_model_dir.exists():
        raise HarnessError(f"--onnx-model-dir does not exist: {onnx_model_dir}", exit_code=EXIT_CONFIG_OR_GATE_ERROR)

    from src.hyh.local_inference import OnnxSequenceClassifier  # noqa: E402

    try:
        clf = OnnxSequenceClassifier(
            onnx_model_dir,
            default_id2label=dict(CANONICAL_ID2LABEL),
            max_length=max_length,
        )
    except Exception as exc:
        raise HarnessError(f"Failed to load ONNX classifier from {onnx_model_dir}: {exc}", exit_code=EXIT_CONFIG_OR_GATE_ERROR) from exc

    # Reorder ONNX logits strictly into CANONICAL_LABELS order.
    canon_to_src_idx: Dict[str, int] = {}
    for src_idx, lbl in clf.id2label.items():
        canon = _canonicalize_label(lbl, context="onnx_id2label")
        canon_to_src_idx[canon] = int(src_idx)
    missing_labels = [lbl for lbl in CANONICAL_LABELS if lbl not in canon_to_src_idx]
    if missing_labels:
        raise HarnessError(f"ONNX classifier label map missing canonical labels: {missing_labels}", exit_code=EXIT_CONFIG_OR_GATE_ERROR)
    reorder = [canon_to_src_idx[lbl] for lbl in CANONICAL_LABELS]

    texts = [formatted_texts_by_uid[u] for u in eval_uids]
    rows: List[Dict[str, Any]] = []
    latencies: List[float] = []
    step = max(1, int(batch_size))
    for start in range(0, len(eval_uids), step):
        uid_chunk = eval_uids[start : start + step]
        txt_chunk = texts[start : start + step]
        t0 = time.perf_counter()
        _preds, raw_logits_batch = clf.predict_batch(txt_chunk, batch_size=len(txt_chunk), return_logits=True)
        batch_ms = (time.perf_counter() - t0) * 1000.0
        per_item_ms = batch_ms / max(1, len(uid_chunk))
        for uid, raw_logits in zip(uid_chunk, raw_logits_batch):
            ordered_logits = [float(raw_logits[src_i]) for src_i in reorder]
            if not all(math.isfinite(x) for x in ordered_logits):
                raise HarnessError(f"Non-finite ONNX logit emitted for {uid}")
            pred_idx = max(range(len(CANONICAL_LABELS)), key=lambda i: (ordered_logits[i], -i))
            latencies.append(per_item_ms)
            rows.append(
                {
                    "doc_uid": uid,
                    "model": "tier1_onnx",
                    "pred": CANONICAL_ID2LABEL[pred_idx],
                    "logits": ordered_logits,
                    "probs": None,
                    "latency_ms": round(per_item_ms, 6),
                }
            )

    meta = {
        "model_name": "tier1_onnx",
        "onnx_model_dir": str(onnx_model_dir),
        "onnx_file": str(clf.onnx_file),
        "onnx_file_sha256": _sha256_file(clf.onnx_file),
        "quantized": bool(clf.quantized),
        "max_length": int(max_length),
        "batch_size": step,
        "latency_measurement": "batch_amortized_ms",
        "latency_ms_stats": _latency_summary(latencies),
    }
    return rows, meta


def validate_loopback_ollama_url(raw_url: str) -> str:
    """Strictly allow only loopback HTTP(S) Ollama endpoints without credentials."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise HarnessError("--ollama-url must be non-empty", exit_code=EXIT_CONFIG_OR_GATE_ERROR)
    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise HarnessError(f"Invalid --ollama-url: {raw_url!r}", exit_code=EXIT_CONFIG_OR_GATE_ERROR) from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise HarnessError(
            f"Refusing --ollama-url with disallowed scheme {parsed.scheme!r}; only http/https loopback allowed.",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    if parsed.username is not None or parsed.password is not None:
        raise HarnessError(
            "Refusing --ollama-url containing embedded credentials.",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    if parsed.query or parsed.fragment:
        raise HarnessError(
            "Refusing --ollama-url with query or fragment components.",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise HarnessError(
            f"Refusing non-loopback --ollama-url host {host!r}; only 127.0.0.1, localhost, or [::1] are permitted.",
            exit_code=EXIT_CONFIG_OR_GATE_ERROR,
        )
    # Validate port explicitly if supplied.
    try:
        _ = parsed.port
    except ValueError as exc:
        raise HarnessError(f"Invalid port in --ollama-url: {raw_url!r}", exit_code=EXIT_CONFIG_OR_GATE_ERROR) from exc
    base_path = parsed.path.rstrip("/")
    netloc = parsed.netloc
    return f"{parsed.scheme.lower()}://{netloc}{base_path}"


def _parse_ollama_label(raw_text: str) -> Tuple[str, bool]:
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return "Other", False
    lowered = cleaned.lower()
    if lowered in _CANONICAL_LOWER_MAP:
        return _CANONICAL_LOWER_MAP[lowered], True
    first_line = lowered.splitlines()[0].strip().strip(".,:;!\"'`* ")
    if first_line in _CANONICAL_LOWER_MAP:
        return _CANONICAL_LOWER_MAP[first_line], True
    for canon in CANONICAL_LABELS:
        if re.search(rf"\b{re.escape(canon.lower())}\b", lowered):
            return canon, True
    return "Other", False


def _run_tier2_ollama(
    ollama_url: str,
    ollama_model: str,
    eval_uids: Sequence[str],
    formatted_texts_by_uid: Mapping[str, str],
    *,
    timeout_sec: float,
    opener_factory: Optional[Callable[[], Any]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    base_url = validate_loopback_ollama_url(ollama_url)
    model_name = (ollama_model or "").strip()
    if not model_name:
        raise HarnessError("--ollama-model must be non-empty when --ollama-url is provided")
    if not math.isfinite(timeout_sec) or timeout_sec <= 0.0:
        raise HarnessError(f"--ollama-timeout must be finite and > 0, got {timeout_sec!r}")

    endpoint = f"{base_url}/api/generate"
    # Disable proxy handlers so environment proxies can never forward loopback traffic externally.
    opener = opener_factory() if opener_factory is not None else build_opener(ProxyHandler({}))

    rows: List[Dict[str, Any]] = []
    latencies: List[float] = []
    matched_count = 0
    for uid in eval_uids:
        prompt = _OLLAMA_PROMPT_TEMPLATE.format(text=formatted_texts_by_uid[uid])
        body = json.dumps(
            {
                "model": model_name,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = Request(
            endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with opener.open(req, timeout=timeout_sec) as resp:
                raw_payload = resp.read().decode("utf-8")
        except (HTTPError, URLError, OSError, TimeoutError) as exc:
            raise HarnessError(
                f"Loopback Ollama request failed for doc_uid={uid} ({type(exc).__name__})",
                exit_code=EXIT_CONFIG_OR_GATE_ERROR,
            ) from exc
        lat_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(lat_ms)

        try:
            parsed = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            raise HarnessError(f"Invalid JSON response from Ollama endpoint for doc_uid={uid}") from exc
        pred, matched = _parse_ollama_label(str(parsed.get("response") or ""))
        if matched:
            matched_count += 1
        rows.append(
            {
                "doc_uid": uid,
                "model": "tier2_ollama",
                "pred": pred,
                "probs": None,
                "logits": None,
                "raw_response_matched": matched,
                "latency_ms": round(lat_ms, 6),
            }
        )

    n = len(eval_uids)
    meta = {
        "model_name": "tier2_ollama",
        "ollama_url": base_url,
        "ollama_model": model_name,
        "matched_rate": round(matched_count / n, 6) if n else None,
        "latency_measurement": "per_item_wall_ms",
        "latency_ms_stats": _latency_summary(latencies),
    }
    return rows, meta


def run_harness(args: argparse.Namespace) -> Dict[str, Any]:
    t_start = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.input_mode not in VALID_INPUT_MODES:
        raise HarnessError(f"Invalid --input-mode {args.input_mode!r}; expected one of {VALID_INPUT_MODES}")
    if isinstance(args.max_chars, bool) or int(args.max_chars) < 1:
        raise HarnessError(f"--max-chars must be >= 1, got {args.max_chars!r}")
    max_chars = int(args.max_chars)

    # Validate optional hooks up front (fail-closed before doing expensive work).
    ollama_url_arg = (args.ollama_url or "").strip()
    ollama_model_arg = (args.ollama_model or "").strip()
    if bool(ollama_url_arg) != bool(ollama_model_arg):
        raise HarnessError("Provide BOTH --ollama-url and --ollama-model together (or neither).")
    validated_ollama_url = validate_loopback_ollama_url(ollama_url_arg) if ollama_url_arg else ""

    onnx_dir_arg = (args.onnx_model_dir or "").strip()
    if onnx_dir_arg:
        if importlib.util.find_spec("onnxruntime") is None:
            raise HarnessError(
                "Requested --onnx-model-dir, but 'onnxruntime' is not installed in this environment. "
                "Install onnxruntime + numpy into an isolated inference venv (no silent fallback).",
                exit_code=EXIT_CONFIG_OR_GATE_ERROR,
            )
        if importlib.util.find_spec("numpy") is None:
            raise HarnessError(
                "Requested --onnx-model-dir, but 'numpy' is not installed in this environment. No silent fallback.",
                exit_code=EXIT_CONFIG_OR_GATE_ERROR,
            )

    smoke_only = bool(args.smoke_synthetic)
    inputs_sha256: Dict[str, str] = {}
    warnings: List[str] = []

    gold_arg = (args.gold or "").strip()
    splits_arg = (args.splits or "").strip()
    if bool(gold_arg) != bool(splits_arg):
        raise HarnessError("Provide both --gold and --splits together.")
    if not smoke_only and not (gold_arg and splits_arg):
        raise HarnessError("Provide either --smoke-synthetic OR both --gold and --splits.")

    if gold_arg and splits_arg:
        gold_by_uid, train_uids, cal_uids, test_uids, inputs_sha256 = _validate_and_load_inputs(
            Path(gold_arg), Path(splits_arg)
        )
    else:
        gold_by_uid, train_uids, cal_uids, test_uids = _build_synthetic_smoke_inputs(int(args.seed))
        warnings.append("Using internally generated synthetic bilingual fixture (--smoke-synthetic).")

    # Enforce strict split selection: train if non-empty, else cal with explicit warning; NEVER test.
    if train_uids:
        fit_uids = sorted(train_uids)
        train_split_used = "train"
        fallback_trained_on_cal = False
    else:
        fit_uids = sorted(cal_uids)
        train_split_used = "cal"
        fallback_trained_on_cal = True
        warnings.append(
            "splits.json has no non-empty 'train' split; tier1_mnb_chargram trained on 'cal' ONLY "
            "(NEVER 'test'). Calibration metrics fit on the same 'cal' split will be optimistic."
        )

    eval_uids = sorted(set(cal_uids) | set(test_uids))
    all_needed_uids = sorted(set(fit_uids) | set(eval_uids))

    # Double-check zero overlap between training UIDs and test UIDs before touching any label.
    test_uid_set = set(test_uids)
    if not set(fit_uids).isdisjoint(test_uid_set):
        raise HarnessError("INTERNAL LEAKAGE GUARD: training split overlaps test split!")

    # Strip all labels/metadata before building model inputs so test labels are physically unreachable.
    features_by_uid: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]] = {}
    formatted_texts_by_uid: Dict[str, str] = {}
    for uid in all_needed_uids:
        rec = gold_by_uid[uid]
        sel_title, sel_url, sel_text = _select_input_fields(rec, input_mode=args.input_mode)
        features_by_uid[uid] = (sel_title, sel_url, sel_text)
        formatted_texts_by_uid[uid] = format_classifier_input(
            sel_title,
            sel_url,
            sel_text,
            mode=args.input_mode,
            max_chars=max_chars,
        )

    # Extract labels STRICTLY for fit_uids (never reading category for test_uids!).
    fit_labels_by_uid: Dict[str, str] = {
        uid: _canonicalize_label(gold_by_uid[uid].get("category"), context=f"gold[{uid}].category")
        for uid in fit_uids
    }

    inputs_sha256[str(_LSJ_RULES_PATH)] = _sha256_file(_LSJ_RULES_PATH)
    models_meta: Dict[str, Any] = {}

    # 1. tier0_rules -> tier0.jsonl (matches run_paper_experiments.py _load_routing_bundle)
    t0_rows, t0_meta = _run_tier0_rules(eval_uids, features_by_uid, max_chars=max_chars)
    t0_path = out_dir / "tier0.jsonl"
    _write_jsonl(t0_path, t0_rows)
    t0_meta["output_file"] = t0_path.name
    t0_meta["output_sha256"] = _sha256_file(t0_path)
    t0_meta["n_predictions"] = len(t0_rows)
    models_meta["tier0_rules"] = t0_meta

    # 2. tier1_mnb_chargram -> tier1_mnb_chargram.jsonl
    mnb_rows, mnb_meta = _run_tier1_mnb(
        fit_uids,
        fit_labels_by_uid,
        eval_uids,
        formatted_texts_by_uid,
        alpha=float(args.alpha),
        train_split_used=train_split_used,
    )
    mnb_path = out_dir / "tier1_mnb_chargram.jsonl"
    _write_jsonl(mnb_path, mnb_rows)
    mnb_meta["output_file"] = mnb_path.name
    mnb_meta["output_sha256"] = _sha256_file(mnb_path)
    mnb_meta["n_predictions"] = len(mnb_rows)
    models_meta["tier1_mnb_chargram"] = mnb_meta

    # 3. Optional tier1_onnx -> tier1_onnx.jsonl
    if onnx_dir_arg:
        onnx_rows, onnx_meta = _run_tier1_onnx(
            Path(onnx_dir_arg),
            eval_uids,
            formatted_texts_by_uid,
            max_length=int(args.onnx_max_length),
            batch_size=int(args.onnx_batch_size),
        )
        onnx_path = out_dir / "tier1_onnx.jsonl"
        _write_jsonl(onnx_path, onnx_rows)
        onnx_meta["output_file"] = onnx_path.name
        onnx_meta["output_sha256"] = _sha256_file(onnx_path)
        onnx_meta["n_predictions"] = len(onnx_rows)
        inputs_sha256[onnx_meta["onnx_file"]] = onnx_meta["onnx_file_sha256"]
        models_meta["tier1_onnx"] = onnx_meta

    # 4. Optional loopback-only tier2_ollama -> tier2_ollama.jsonl
    if validated_ollama_url:
        ol_rows, ol_meta = _run_tier2_ollama(
            validated_ollama_url,
            ollama_model_arg,
            eval_uids,
            formatted_texts_by_uid,
            timeout_sec=float(args.ollama_timeout),
        )
        ol_path = out_dir / "tier2_ollama.jsonl"
        _write_jsonl(ol_path, ol_rows)
        ol_meta["output_file"] = ol_path.name
        ol_meta["output_sha256"] = _sha256_file(ol_path)
        ol_meta["n_predictions"] = len(ol_rows)
        models_meta["tier2_ollama"] = ol_meta

    data_regime = SMOKE_STAMP if smoke_only else FROZEN_STAMP
    banner = (
        f"{SMOKE_STAMP}: synthetic/smoke baseline run for pipeline verification only; "
        "NEVER report these outputs as empirical paper results."
        if smoke_only
        else f"{FROZEN_STAMP}: baseline predictions generated from supplied frozen inputs; verify leakage_audit before publication."
    )
    git_meta = _git_provenance()
    wall_sec = round(time.perf_counter() - t_start, 6)

    provenance: Dict[str, Any] = {
        "data_regime": data_regime,
        "smoke_only": smoke_only,
        "banner": banner,
        "started_at_utc": started_at,
        "wall_clock_sec": wall_sec,
        "seed": int(args.seed),
        "input_mode": args.input_mode,
        "max_chars": max_chars,
        "canonical_labels": list(CANONICAL_LABELS),
        "train_split_used": train_split_used,
        "fallback_trained_on_cal": fallback_trained_on_cal,
        "test_overlap_checked": True,
        "split_counts": {
            "train": len(train_uids),
            "cal": len(cal_uids),
            "test": len(test_uids),
            "evaluated_total": len(eval_uids),
        },
        "warnings": warnings,
        "inputs_sha256": inputs_sha256,
        "models": models_meta,
        "environment": {
            "python": sys.version.split()[0],
            "os": platform.platform(),
            "cpu": platform.processor() or platform.machine(),
            "cpu_count": os.cpu_count(),
            "onnxruntime_available": importlib.util.find_spec("onnxruntime") is not None,
            "git_sha": git_meta["git_sha"],
            "git_dirty": git_meta["git_dirty"],
        },
    }
    prov_path = out_dir / "harness_provenance.json"
    _write_json(prov_path, provenance)
    print(
        f"[{data_regime}] Wrote {len(models_meta)} baseline file(s) + harness_provenance.json "
        f"to {out_dir} ({wall_sec:.3f}s)"
    )
    return provenance


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Zero-leakage baseline prediction generator for run_paper_experiments.py"
    )
    parser.add_argument("--gold", default="", help="Frozen gold.jsonl path")
    parser.add_argument("--splits", default="", help="Zero-leakage splits.json path")
    parser.add_argument("--out-dir", required=True, help="Output directory for prediction JSONLs and harness_provenance.json")
    parser.add_argument("--input-mode", default="title_url_text", choices=list(VALID_INPUT_MODES))
    parser.add_argument("--max-chars", type=int, default=1000, help="Character cap matching readability.js (default 1000)")
    parser.add_argument("--alpha", type=float, default=1.0, help="Laplace/Lidstone smoothing alpha for tier1_mnb_chargram")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--onnx-model-dir", default="", help="Optional local ONNX model directory (requires onnxruntime)")
    parser.add_argument("--onnx-max-length", type=int, default=128)
    parser.add_argument("--onnx-batch-size", type=int, default=32)
    parser.add_argument("--ollama-url", default="", help="Optional loopback-only Ollama base URL (127.0.0.1 / localhost / [::1])")
    parser.add_argument("--ollama-model", default="", help="Optional Ollama model tag (requires --ollama-url)")
    parser.add_argument("--ollama-timeout", type=float, default=30.0)
    parser.add_argument(
        "--smoke-synthetic",
        action="store_true",
        help="Stamp harness_provenance.json with SYNTHETIC_SMOKE_ONLY (and synthesize bilingual inputs if --gold/--splits omitted)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        run_harness(args)
        return 0
    except HarnessError as exc:
        print(f"[paper_ml_baseline_runner] ERROR: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
