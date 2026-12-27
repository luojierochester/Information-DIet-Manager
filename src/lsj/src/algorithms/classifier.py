"""
文本分类模块。

职责：
    基于浏览记录的标题与 URL 输出业务类别标签。

分类策略：
    1. 先执行关键词规则，优先处理高确定性样本；
    2. 规则未命中时，再调用 Transformer 模型兜底；
    3. 输入为空、模型未加载或推理失败时，统一回退为 Other。
"""
import errno
import importlib.util as _ilu
import json
import math
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Dict, List, Optional, Pattern, Tuple, Union
from urllib.parse import urlsplit

import pandas as pd

from utils.logger import setup_logger

logger = setup_logger(__name__, '../../logs/classifier.log')

torch = None
AutoModelForSequenceClassification = None
AutoTokenizer = None
TRANSFORMERS_AVAILABLE = False
try:
    import torch  # type: ignore
    from transformers import AutoModelForSequenceClassification, AutoTokenizer  # type: ignore
    TRANSFORMERS_AVAILABLE = True
except Exception as _import_err:
    logger.info("Transformer 依赖未启用，分类器默认使用本地规则路径 (%s)", type(_import_err).__name__)

_SHORT_ASCII_TOKEN_RE = re.compile(r"^[a-z0-9]{1,4}$")
_DOMAIN_RULE_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+(?:/[^\s?#]*)?$"
)
_NON_HOST_SCHEME_RE = re.compile(
    r"^(?:mailto|javascript|data|about|blob|chrome|edge|file|view-source):",
    re.IGNORECASE,
)
_HF_DEFAULT_LABEL_RE = re.compile(r"^LABEL_\d+$", re.IGNORECASE)
_STRICT_NONNEG_INT_KEY_RE = re.compile(r"^[0-9]+\Z")
_DISALLOWED_MODEL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_DEFAULT_RULES_CACHE: Optional[Dict[str, List[str]]] = None
_FORMAT_CLASSIFIER_INPUT_FN = None
_FORMAT_CLASSIFIER_INPUT_LOADED = False


def _fsync_directory(path: Path) -> None:
    """Flush directory entry metadata on POSIX (no-op on Windows)."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in {errno.EINVAL, errno.EBADF, errno.EROFS}:
            return
        raise
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in {errno.EINVAL, errno.EBADF, errno.EROFS}:
                raise
    finally:
        os.close(fd)


def _load_local_inference_module():
    """Load local_inference once and reuse via sys.modules when spec loader is unpatched."""
    li_path = Path(__file__).resolve().parents[3] / "hyh" / "local_inference.py"
    spec_fn = _ilu.spec_from_file_location
    is_stdlib_loader = getattr(spec_fn, "__module__", "") in {
        "importlib.util",
        "importlib._bootstrap_external",
        "_frozen_importlib_external",
    }
    if is_stdlib_loader:
        existing = sys.modules.get("src.hyh.local_inference") or sys.modules.get("_idm_local_inference")
        if existing is not None:
            return existing
    spec = spec_fn("_idm_local_inference", li_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("local_inference module unavailable")
    li_mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(li_mod)
    if is_stdlib_loader:
        sys.modules.setdefault("_idm_local_inference", li_mod)
    return li_mod


def _create_private_temp_file(target_path: Path) -> Tuple[Path, int]:
    """Create a unique sibling temp file with O_EXCL and mode 0o600."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    for _ in range(32):
        candidate = target_path.with_name(f".{target_path.name}.{secrets.token_hex(8)}.tmp")
        try:
            fd = os.open(candidate, flags, 0o600)
        except FileExistsError:
            continue
        return candidate, fd
    raise RuntimeError(f"Failed to allocate unique temp file for {target_path.name}")


def _get_format_classifier_input():
    global _FORMAT_CLASSIFIER_INPUT_FN, _FORMAT_CLASSIFIER_INPUT_LOADED
    if _FORMAT_CLASSIFIER_INPUT_LOADED:
        return _FORMAT_CLASSIFIER_INPUT_FN
    _FORMAT_CLASSIFIER_INPUT_LOADED = True
    try:
        import importlib.util as _ilu

        ar_path = Path(__file__).resolve().parents[3] / "hyh" / "adaptive_routing.py"
        if ar_path.is_file():
            spec = _ilu.spec_from_file_location("_idm_adaptive_routing", ar_path)
            if spec is not None and spec.loader is not None:
                ar_mod = _ilu.module_from_spec(spec)
                spec.loader.exec_module(ar_mod)
                fn = getattr(ar_mod, "format_classifier_input", None)
                if callable(fn):
                    _FORMAT_CLASSIFIER_INPUT_FN = fn
    except Exception as exc:
        logger.warning("adaptive_routing unavailable; using fallback formatter (%s)", type(exc).__name__)
    return _FORMAT_CLASSIFIER_INPUT_FN


def _parse_id2label_json(raw_obj: object, *, source_name: str) -> Optional[Dict[int, str]]:
    if not isinstance(raw_obj, dict) or not raw_obj:
        logger.warning("Ignoring invalid %s payload (expected non-empty dict)", source_name)
        return None
    parsed: Dict[int, str] = {}
    seen_labels = set()
    for k, v in raw_obj.items():
        if isinstance(k, bool):
            logger.warning("Ignoring boolean key in %s", source_name)
            return None
        if isinstance(k, int):
            idx = k
        elif isinstance(k, str) and _STRICT_NONNEG_INT_KEY_RE.fullmatch(k):
            idx = int(k)
        else:
            logger.warning("Ignoring non-integer key in %s", source_name)
            return None
        if idx < 0:
            logger.warning("Ignoring negative label id in %s", source_name)
            return None
        if idx in parsed:
            logger.warning("Ignoring duplicate label id in %s", source_name)
            return None
        if not isinstance(v, str) or not v.strip():
            logger.warning("Ignoring empty or non-string label in %s", source_name)
            return None
        label = v.strip()
        if label in seen_labels:
            logger.warning("Ignoring duplicate label name in %s", source_name)
            return None
        seen_labels.add(label)
        parsed[idx] = label
    return parsed


def _parse_label2id_json(raw_obj: object, *, source_name: str) -> Optional[Dict[str, int]]:
    if not isinstance(raw_obj, dict) or not raw_obj:
        logger.warning("Ignoring invalid %s payload (expected non-empty dict)", source_name)
        return None
    parsed: Dict[str, int] = {}
    seen_ids = set()
    for k, v in raw_obj.items():
        if not isinstance(k, str):
            logger.warning("Ignoring non-string label in %s", source_name)
            return None
        label = k.strip()
        if not label:
            logger.warning("Ignoring empty label in %s", source_name)
            return None
        if isinstance(v, bool):
            logger.warning("Ignoring boolean label id in %s", source_name)
            return None
        try:
            idx = int(str(v).strip()) if isinstance(v, str) else v
        except (ValueError, TypeError):
            logger.warning("Ignoring non-integer label id in %s", source_name)
            return None
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0:
            logger.warning("Ignoring invalid label id in %s", source_name)
            return None
        if idx in seen_ids:
            logger.warning("Ignoring duplicate label id in %s", source_name)
            return None
        seen_ids.add(idx)
        parsed[label] = idx
    return parsed


def _is_hf_default_label_map(label_map: Dict[int, str]) -> bool:
    return bool(label_map) and all(_HF_DEFAULT_LABEL_RE.fullmatch(v.strip()) for v in label_map.values())

DomainRule = Tuple[str, str, str, int, Pattern[str]]


def _extract_host_and_path(raw_url: str) -> Tuple[str, str]:
    """Parse hostname and lowercase path from a URL without trusting query/path text."""
    cleaned = raw_url.strip()
    if not cleaned or _NON_HOST_SCHEME_RE.match(cleaned):
        return "", ""
    if "://" in cleaned or cleaned.startswith("//"):
        candidate = cleaned
    else:
        candidate = f"//{cleaned}"
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return "", ""
    hostname = (parsed.hostname or "").lower().rstrip(".")
    path = (parsed.path or "").lower()
    return hostname, path


def _parse_domain_rule(keyword: str) -> Optional[Tuple[str, str, int]]:
    lowered = keyword.strip().lower()
    if not _DOMAIN_RULE_RE.fullmatch(lowered):
        return None
    host, sep, rest = lowered.partition("/")
    rule_path = f"/{rest.rstrip('/')}" if sep and rest.strip("/") else ""
    return host, rule_path, len(host) + len(rule_path)


def _optional_no_grad(fn):
    if torch is not None and callable(getattr(torch, "no_grad", None)):
        return torch.no_grad()(fn)
    return fn


def _keyword_regex_fragment(keyword: str) -> str:
    lowered = keyword.strip().lower()
    if not lowered:
        return ""
    escaped = re.escape(lowered)
    if _SHORT_ASCII_TOKEN_RE.fullmatch(lowered):
        return rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return escaped


def _compile_category_pattern(keywords: List[str]) -> Optional[Pattern[str]]:
    fragments = [_keyword_regex_fragment(kw) for kw in keywords if kw and str(kw).strip()]
    fragments = [frag for frag in fragments if frag]
    if not fragments:
        return None
    return re.compile("|".join(fragments), re.IGNORECASE)

class ContentClassifier:
    """
    浏览记录内容分类器。

    设计上将“可解释的规则匹配”与“泛化能力更强的模型预测”结合，
    使高频常见样本走低成本路径，长尾样本交由模型处理。
    """

    CATEGORY_NEWS = "News"
    CATEGORY_ENTERTAINMENT = "Entertainment"
    CATEGORY_LEARNING = "Learning"
    CATEGORY_SOCIAL = "Social"
    CATEGORY_SHOPPING = "Shopping"
    CATEGORY_TOOLS = "Tools"
    CATEGORY_OTHER = "Other"

    def __init__(
        self,
        keyword_dict: Optional[Dict[str, List[str]]] = None,
        model_path: Optional[str] = None,
        pretrained_model_name: str = "xlm-roberta-base",
        max_length: int = 128,
        inference_batch_size: int = 8,
        device: Optional[str] = None,
    ):
        self.rules = keyword_dict if keyword_dict is not None else self._load_default_rules()
        self.categories = list(self.rules.keys())
        self._compiled_domain_rules, self._compiled_rules = self._build_compiled_rule_sets(self.rules)
        self._compiled_rules_source = self.rules

        if isinstance(max_length, bool) or not isinstance(max_length, int):
            raise ValueError("max_length must be an int (not bool)")
        if isinstance(inference_batch_size, bool) or not isinstance(inference_batch_size, int):
            raise ValueError("inference_batch_size must be an int (not bool)")
        self.pretrained_model_name = pretrained_model_name
        self.max_length = max_length if max_length > 0 else 128
        self.inference_batch_size = inference_batch_size if inference_batch_size > 0 else 8

        if torch is not None and callable(getattr(torch, "device", None)):
            cuda_ok = bool(getattr(getattr(torch, "cuda", None), "is_available", lambda: False)())
            try:
                self.device = torch.device(device or ("cuda" if cuda_ok else "cpu"))
            except Exception:
                logger.warning("传入的 device 非法，自动回退到可用设备")
                self.device = torch.device("cuda" if cuda_ok else "cpu")
        else:
            self.device = device or "cpu"

        self.model = None
        self.tokenizer = None
        self._onnx_classifier = None
        self.label2id: Dict[str, int] = {}
        self.id2label: Dict[int, str] = {}

        if model_path:
            self.load_model(model_path)

        logger.info(f"ContentClassifier 初始化完成，设备: {self.device}")

    @staticmethod
    def _build_compiled_rule_sets(
        rules: Dict[str, List[str]]
    ) -> Tuple[List[DomainRule], List[Tuple[str, Pattern[str]]]]:
        domain_entries: List[Tuple[int, int, str, str, str, Pattern[str]]] = []
        keyword_compiled: List[Tuple[str, Pattern[str]]] = []
        for order_idx, (category, keywords) in enumerate((rules or {}).items()):
            if not keywords:
                continue
            kw_only: List[str] = []
            for raw_kw in keywords:
                if not raw_kw or not str(raw_kw).strip():
                    continue
                kw = str(raw_kw).strip()
                parsed_domain = _parse_domain_rule(kw)
                if parsed_domain is not None:
                    rule_host, rule_path, match_len = parsed_domain
                    lowered = f"{rule_host}{rule_path}"
                    text_pattern = re.compile(
                        rf"(?<![a-z0-9-]){re.escape(lowered)}(?!(?:[a-z0-9-]|\.[a-z0-9]))",
                        re.IGNORECASE,
                    )
                    domain_entries.append(
                        (-match_len, order_idx, category, rule_host, rule_path, text_pattern)
                    )
                else:
                    kw_only.append(kw)
            if kw_only:
                pattern = _compile_category_pattern(kw_only)
                if pattern is not None:
                    keyword_compiled.append((category, pattern))

        # Longest domain/path rule wins; ties break by original rule order.
        domain_entries.sort(key=lambda item: (item[0], item[1]))
        domain_compiled: List[DomainRule] = [
            (cat, host, path, -neg_len, pat)
            for neg_len, _order_idx, cat, host, path, pat in domain_entries
        ]
        return domain_compiled, keyword_compiled

    @classmethod
    def _build_compiled_rules(cls, rules: Dict[str, List[str]]) -> List[Tuple[str, Pattern[str]]]:
        _domain_rules, keyword_rules = cls._build_compiled_rule_sets(rules)
        return keyword_rules

    @staticmethod
    def _match_url_domain_rule(raw_url: str, domain_rules: List[DomainRule]) -> Optional[str]:
        hostname, path = _extract_host_and_path(raw_url)
        if not hostname:
            return None
        for category, rule_host, rule_path, _match_len, _pattern in domain_rules:
            if hostname == rule_host or hostname.endswith(f".{rule_host}"):
                if not rule_path or path == rule_path or path.startswith(f"{rule_path}/"):
                    return category
        return None

    @staticmethod
    def _match_text_domain_rule(content: str, domain_rules: List[DomainRule]) -> Optional[str]:
        if not content:
            return None
        for category, _rule_host, _rule_path, _match_len, pattern in domain_rules:
            if pattern.search(content):
                return category
        return None

    def _get_compiled_rule_sets(self) -> Tuple[List[DomainRule], List[Tuple[str, Pattern[str]]]]:
        cached_kw = getattr(self, "_compiled_rules", None)
        cached_dom = getattr(self, "_compiled_domain_rules", None)
        cached_source = getattr(self, "_compiled_rules_source", None)
        current_rules = getattr(self, "rules", {}) or {}
        if cached_kw is None or cached_dom is None or cached_source is not current_rules:
            cached_dom, cached_kw = self._build_compiled_rule_sets(current_rules)
            self._compiled_domain_rules = cached_dom
            self._compiled_rules = cached_kw
            self._compiled_rules_source = current_rules
        return cached_dom, cached_kw

    def _get_compiled_rules(self) -> List[Tuple[str, Pattern[str]]]:
        _domain_rules, keyword_rules = self._get_compiled_rule_sets()
        return keyword_rules

    def _load_default_rules(self) -> Dict[str, List[str]]:
        """加载默认分类规则并做模块级缓存，将配置文件中的类别键映射为类内统一常量。"""
        global _DEFAULT_RULES_CACHE
        if _DEFAULT_RULES_CACHE is not None:
            return {k: list(v) for k, v in _DEFAULT_RULES_CACHE.items()}

        current_dir = Path(__file__).parent
        config_path = current_dir.joinpath("rules", "default_classify_rules.json")

        try:
            with open(config_path, 'r', encoding="utf-8") as f:
                raw_data = json.load(f)

            category_mapping = {
                "Social": self.CATEGORY_SOCIAL,
                "Learning": self.CATEGORY_LEARNING,
                "Shopping": self.CATEGORY_SHOPPING,
                "Entertainment": self.CATEGORY_ENTERTAINMENT,
                "News": self.CATEGORY_NEWS,
                "Tools": self.CATEGORY_TOOLS,
                "Other": self.CATEGORY_OTHER,
            }

            result = {}
            for key, category_const in category_mapping.items():
                result[category_const] = list(raw_data.get(key, []))

            _DEFAULT_RULES_CACHE = result
            return {k: list(v) for k, v in result.items()}

        except FileNotFoundError:
            logger.error(f"配置文件 {config_path} 未找到，使用空规则")
            return {}
        except json.JSONDecodeError:
            logger.error(f"配置文件 {config_path} 格式错误，请检查 JSON 语法")
            return {}
        except Exception as e:
            logger.error(f"出现异常错误: {e}")
            return {}

    def _normalize_text(self, text: Optional[str]) -> str:
        """将输入统一转为可安全处理的字符串，拒绝将 NaN/NA 转为 'nan'。"""
        if text is None:
            return ""
        try:
            if pd.isna(text):
                return ""
        except (TypeError, ValueError):
            pass
        return str(text).strip()

    def _resolve_sep_token(self) -> Optional[str]:
        onnx_clf = getattr(self, "_onnx_classifier", None)
        if onnx_clf is not None:
            return getattr(onnx_clf, "sep_token", None)
        if self.tokenizer is not None:
            sep_tok = getattr(self.tokenizer, "sep_token", None)
            if isinstance(sep_tok, str) and sep_tok:
                return sep_tok
        return None

    def _prepare_text_for_model(self, text: Optional[str], url: Optional[str] = None) -> str:
        """构造模型输入文本；优先复用 adaptive_routing.format_classifier_input，避免硬编码 [SEP]。"""
        normalized_text = _DISALLOWED_MODEL_CTRL_RE.sub("", self._normalize_text(text))
        normalized_url = _DISALLOWED_MODEL_CTRL_RE.sub("", self._normalize_text(url))
        sep_token = self._resolve_sep_token()
        formatter = _get_format_classifier_input()
        if formatter is not None:
            return formatter(
                normalized_text,
                normalized_url,
                mode="title_url",
                sep_token=sep_token,
            )

        sep = sep_token if sep_token else "\n"
        if normalized_text and normalized_url:
            return f"{normalized_text}{sep}{normalized_url}"
        if normalized_text:
            return normalized_text
        if normalized_url:
            return normalized_url
        return ""

    def _predict_by_model(self, text: str, url: Optional[str] = None) -> Tuple[str, float]:
        """使用 ONNX Runtime 或 Transformer 模型预测单条样本；模型不可用或输入为空时返回兜底结果。"""
        if getattr(self, "_onnx_classifier", None) is None and (self.model is None or self.tokenizer is None):
            logger.warning("分类模型未加载，无法预测")
            return self.CATEGORY_OTHER, 0.0

        prepared_text = self._prepare_text_for_model(text=text, url=url)
        if not prepared_text:
            return self.CATEGORY_OTHER, 0.0

        labels, confidences = self.predict_texts(
            [prepared_text],
            return_confidence=True,
            batch_size=1,
        )
        if not labels:
            return self.CATEGORY_OTHER, 0.0
        return labels[0], confidences[0]

    def _batch_predict_by_rules_vectorized(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        使用 pandas 向量化正则执行规则分类，严格对齐单条预测优先级：
        1. 先按规则顺序匹配 URL（站点域名信号最稳定）；
        2. 未命中样本再按规则顺序匹配标题；
        3. 仍未命中且存在正文列（analysis_text / text）时，按规则顺序匹配正文。
        """
        df = df.copy()
        df['category'] = None
        df['confidence'] = None

        df['title'] = df['title'].fillna('').astype(str)
        df['url'] = df['url'].fillna('').astype(str)
        domain_rules, keyword_rules = self._get_compiled_rule_sets()

        # 1. URL: anchored hostname/path domain rules (longest match wins), then keyword rules.
        unmatched = df['category'].isna()
        if unmatched.any() and domain_rules:
            url_dom_hits = df.loc[unmatched, 'url'].map(
                lambda val: self._match_url_domain_rule(val, domain_rules)
            )
            hit_mask = url_dom_hits.notna()
            if hit_mask.any():
                hit_index = url_dom_hits.index[hit_mask]
                df.loc[hit_index, 'category'] = url_dom_hits.loc[hit_index]
                df.loc[hit_index, 'confidence'] = 1.0

        field_series: List[pd.Series] = [df['url'].str.lower(), df['title'].str.lower()]
        if 'analysis_text' in df.columns:
            field_series.append(df['analysis_text'].fillna('').astype(str).str.lower())
        elif 'text' in df.columns:
            field_series.append(df['text'].fillna('').astype(str).str.lower())

        for field_idx, series in enumerate(field_series):
            if df['category'].notna().all():
                break
            if field_idx > 0 and domain_rules:
                unmatched = df['category'].isna()
                if unmatched.any():
                    dom_hits = series.loc[unmatched].map(
                        lambda val: self._match_text_domain_rule(val, domain_rules)
                    )
                    hit_mask = dom_hits.notna()
                    if hit_mask.any():
                        hit_index = dom_hits.index[hit_mask]
                        df.loc[hit_index, 'category'] = dom_hits.loc[hit_index]
                        df.loc[hit_index, 'confidence'] = 1.0
            for category, pattern in keyword_rules:
                unmatched = df['category'].isna()
                if not unmatched.any():
                    break
                try:
                    matched = series.loc[unmatched].str.contains(pattern, na=False, regex=True)
                    hit_index = matched.index[matched]
                    if len(hit_index) > 0:
                        df.loc[hit_index, 'category'] = category
                        df.loc[hit_index, 'confidence'] = 1.0
                except Exception as e:
                    logger.warning(f"类别 {category} 的规则匹配失败: {e}")
                    continue

        return df

    def predict_by_rules(
        self,
        text: str,
        url: Optional[str] = None,
        body_text: Optional[str] = None,
    ) -> Optional[str]:
        """按“URL -> 标题 -> 可选正文”的三级顺序执行规则匹配，与批量预测保持完全一致。"""
        domain_rules, keyword_rules = self._get_compiled_rule_sets()
        url_str = str(url) if url else ""
        if url_str and domain_rules:
            matched_cat = self._match_url_domain_rule(url_str, domain_rules)
            if matched_cat:
                logger.info(f"URL域名匹配成功 -> {matched_cat}")
                return matched_cat

        candidates = (
            ("URL", url_str.lower() if url_str else ""),
            ("标题", str(text).lower() if text else ""),
            ("正文", str(body_text).lower() if body_text else ""),
        )
        for label, content in candidates:
            if not content:
                continue
            if label != "URL" and domain_rules:
                matched_cat = self._match_text_domain_rule(content, domain_rules)
                if matched_cat:
                    logger.info(f"{label}域名匹配成功 -> {matched_cat}")
                    return matched_cat
            for category, pattern in keyword_rules:
                match = pattern.search(content)
                if match:
                    logger.info(f"{label}匹配成功: '{match.group(0)}' -> {category}")
                    return category

        logger.debug("规则匹配失败，返回 None")
        return None

    @_optional_no_grad
    def predict_texts(
        self,
        texts: List[str],
        return_confidence: bool = False,
        batch_size: Optional[int] = None,
    ) -> Union[List[str], Tuple[List[str], List[float]]]:
        """
        批量执行模型预测。

        返回值会根据 return_confidence 变化：
        - False：仅返回标签列表；
        - True：返回 (标签列表, 置信度列表)。
        """
        if not isinstance(texts, list):
            raise TypeError("texts 必须是字符串列表")

        if not texts:
            return ([], []) if return_confidence else []

        effective_batch_size = batch_size or self.inference_batch_size
        if effective_batch_size <= 0:
            effective_batch_size = self.inference_batch_size if self.inference_batch_size > 0 else 8

        normalized_texts = [self._normalize_text(text) for text in texts]

        onnx_clf = getattr(self, "_onnx_classifier", None)
        if onnx_clf is not None:
            onnx_results = onnx_clf.predict_batch(normalized_texts, batch_size=effective_batch_size)
            labels: List[str] = []
            confs: List[float] = []
            for lbl, conf, dist in onnx_results:
                try:
                    conf_val = float(conf)
                except (TypeError, ValueError, OverflowError):
                    conf_val = float("nan")
                dist_finite = True
                if isinstance(dist, dict):
                    try:
                        dist_finite = all(math.isfinite(float(p)) for p in dist.values())
                    except (TypeError, ValueError, OverflowError):
                        dist_finite = False
                if not math.isfinite(conf_val) or not (0.0 <= conf_val <= 1.0) or not dist_finite:
                    logger.warning("ONNX 分类输出包含非有限值，回退为 Other")
                    labels.append(self.CATEGORY_OTHER)
                    confs.append(0.0)
                else:
                    labels.append(lbl or self.CATEGORY_OTHER)
                    confs.append(conf_val)
            return (labels, confs) if return_confidence else labels

        if self.model is None or self.tokenizer is None:
            logger.warning("Transformer 模型未加载，返回 Other")
            fallback = [self.CATEGORY_OTHER] * len(texts)
            fallback_conf = [0.0] * len(texts)
            return (fallback, fallback_conf) if return_confidence else fallback

        predictions: List[str] = []
        confidences: List[float] = []

        self.model.eval()

        for start in range(0, len(normalized_texts), effective_batch_size):
            batch_texts = normalized_texts[start:start + effective_batch_size]
            if not batch_texts:
                continue

            encoded = self.tokenizer(
                batch_texts,
                truncation=True,
                padding=True,
                max_length=self.max_length,
                return_tensors="pt",
            )
            encoded = {key: value.to(self.device) for key, value in encoded.items()}

            outputs = self.model(**encoded)
            logits = outputs.logits
            finite_mask = torch.isfinite(logits).all(dim=-1).detach().cpu().tolist()
            probs = torch.softmax(logits, dim=-1)
            batch_confidences, batch_pred_ids = torch.max(probs, dim=-1)

            for is_finite, pred_id, conf in zip(
                finite_mask,
                batch_pred_ids.detach().cpu().tolist(),
                batch_confidences.detach().cpu().tolist(),
            ):
                try:
                    conf_val = float(conf)
                except (TypeError, ValueError, OverflowError):
                    conf_val = float("nan")
                if not is_finite or not math.isfinite(conf_val) or not (0.0 <= conf_val <= 1.0):
                    logger.warning("Transformer logits 包含非有限值，拒绝 argmax 并回退为 Other")
                    predictions.append(self.CATEGORY_OTHER)
                    confidences.append(0.0)
                else:
                    predictions.append(self.id2label.get(pred_id, self.CATEGORY_OTHER))
                    confidences.append(conf_val)

        return (predictions, confidences) if return_confidence else predictions

    def predict(self, text: str, url: Optional[str] = None) -> str:
        """单条预测主入口：规则优先，模型兜底。"""
        result = self.predict_by_rules(text=text, url=url)
        if result:
            logger.info(f"规则匹配成功: {result}")
            return result

        model_result, confidence = self._predict_by_model(text=text, url=url)
        logger.info(f"模型预测成功: {model_result}, confidence={confidence:.4f}")
        return model_result or self.CATEGORY_OTHER

    def predict_with_confidence(self, text: str, url: Optional[str] = None) -> Tuple[str, float]:
        """返回标签与置信度；规则命中时置信度固定为 1.0。"""
        result = self.predict_by_rules(text=text, url=url)
        if result:
            return result, 1.0
        return self._predict_by_model(text=text, url=url)

    def batch_predict(
        self,
        df: pd.DataFrame,
        use_parallel: bool = True,
        n_workers: int = None,
        batch_size: Optional[int] = None,
    ) -> pd.DataFrame:
        """
        对整批浏览记录执行分类。

        当前实现保留了并行相关参数，但核心流程仍是：
        1. 先批量规则匹配（按 URL -> title -> analysis_text/text 顺序）；
        2. 仅对未命中的样本做模型推理（模型输入固定为 title + url，与单条
           predict() / 训练输入格式一致，不拼接 analysis_text/text 正文）。
        """
        import time

        if df.empty:
            logger.warning("输入数据为空")
            return df

        if 'title' not in df.columns:
            raise ValueError("输入 DataFrame 必须包含 title 列")
        if 'url' not in df.columns:
            df = df.copy()
            df['url'] = ''
        if batch_size is not None and batch_size <= 0:
            batch_size = self.inference_batch_size

        start_time = time.time()
        logger.info(f"开始处理 {len(df)} 条数据...")

        df = self._batch_predict_by_rules_vectorized(df)

        rule_matched = df['category'].notna().sum()
        rule_ratio = rule_matched / len(df) * 100
        logger.info(f"规则匹配: {rule_matched}/{len(df)} ({rule_ratio:.1f}%)")

        need_model = df['category'].isna()
        need_model_count = int(need_model.sum())

        if need_model_count > 0:
            logger.info(f"进入 Transformer 批量推理: {need_model_count} 条")
            # 仅对规则未命中的记录做模型推理，避免对全量数据进行高成本推理。
            need_model_df = df.loc[need_model, ['title', 'url']].copy()
            prepared_texts = [
                self._prepare_text_for_model(title, url)
                for title, url in zip(need_model_df['title'].tolist(), need_model_df['url'].tolist())
            ]

            predictions, confidences = self.predict_texts(
                prepared_texts,
                return_confidence=True,
                batch_size=batch_size or self.inference_batch_size,
            )

            df.loc[need_model, 'category'] = predictions
            df.loc[need_model, 'confidence'] = confidences

        df['category'] = df['category'].fillna(self.CATEGORY_OTHER)
        # The rule path starts with an object-dtype column because it mixes
        # missing values and model outputs.  Normalize explicitly so future
        # pandas versions cannot silently change the dtype or leak a string
        # confidence into downstream metrics.
        df['confidence'] = pd.to_numeric(df['confidence'], errors='coerce').fillna(0.0)

        elapsed = time.time() - start_time
        logger.info(f"处理完成，耗时: {elapsed:.2f}秒")
        logger.info(f"平均速度: {len(df) / elapsed:.0f} 条/秒" if elapsed > 0 else "处理完成")

        return df

    def save_model(self, path: str) -> None:
        """保存模型、分词器及标签映射，保证训练产物可独立用于推理。"""
        if self.model is None or self.tokenizer is None:
            logger.error("模型未加载，无法保存")
            return

        if not path:
            logger.error("模型保存路径为空")
            return

        output_path = Path(path)
        output_path.mkdir(parents=True, exist_ok=True)

        tmp_label2id: Optional[Path] = None
        tmp_id2label: Optional[Path] = None
        label2id_fd: Optional[int] = None
        id2label_fd: Optional[int] = None
        try:
            self.model.save_pretrained(output_path)
            self.tokenizer.save_pretrained(output_path)

            label2id_path = output_path / "label2id.json"
            id2label_path = output_path / "id2label.json"

            tmp_label2id, label2id_fd = _create_private_temp_file(label2id_path)
            with os.fdopen(label2id_fd, "w", encoding="utf-8", newline="\n") as f:
                label2id_fd = None
                json.dump(self.label2id, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())

            tmp_id2label, id2label_fd = _create_private_temp_file(id2label_path)
            with os.fdopen(id2label_fd, "w", encoding="utf-8", newline="\n") as f:
                id2label_fd = None
                json.dump(
                    {str(k): v for k, v in self.id2label.items()},
                    f,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
                f.flush()
                os.fsync(f.fileno())

            os.replace(tmp_label2id, label2id_path)
            tmp_label2id = None
            os.replace(tmp_id2label, id2label_path)
            tmp_id2label = None
            _fsync_directory(output_path)

            logger.info(f"✅ Transformer 模型已保存到: {output_path}")
        except Exception as e:
            logger.error(f"模型保存失败: {e}")
        finally:
            for fd in (label2id_fd, id2label_fd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            for leftover in (tmp_label2id, tmp_id2label):
                if leftover is not None:
                    try:
                        leftover.unlink(missing_ok=True)
                    except OSError:
                        pass

    def _reset_model_state(self) -> None:
        """Atomically clear all model backends so sequential loads never leave stale state."""
        self._onnx_classifier = None
        self.model = None
        self.tokenizer = None
        self.label2id = {}
        self.id2label = {}
        self.categories = list(self.rules.keys())

    def load_model(self, path: str) -> bool:
        """
        从目录加载训练好的分类模型（优先支持轻量化 ONNX Runtime 模型，其次兼容 PyTorch Transformer）。
        """
        if not path:
            self._reset_model_state()
            logger.error("模型目录路径为空")
            return False

        model_dir = Path(path)
        has_onnx = (
            (model_dir.is_file() and model_dir.suffix.lower() == ".onnx")
            or (
                model_dir.is_dir()
                and any(
                    (model_dir / candidate).is_file()
                    for candidate in ("model_quantized.onnx", "model_int8.onnx", "model.onnx")
                )
            )
        )
        if has_onnx:
            try:
                li_mod = _load_local_inference_module()

                base_dir = model_dir.parent if model_dir.is_file() else model_dir
                # Canonical alphabetical order matching classifier_train.build_label_mappings().
                default_map = {
                    0: self.CATEGORY_ENTERTAINMENT,
                    1: self.CATEGORY_LEARNING,
                    2: self.CATEGORY_NEWS,
                    3: self.CATEGORY_OTHER,
                    4: self.CATEGORY_SHOPPING,
                    5: self.CATEGORY_SOCIAL,
                    6: self.CATEGORY_TOOLS,
                }
                id2label_path = base_dir / "id2label.json"
                if id2label_path.is_file():
                    try:
                        raw_id2label = json.loads(id2label_path.read_text(encoding="utf-8"))
                        parsed_map = _parse_id2label_json(raw_id2label, source_name="id2label.json")
                        if parsed_map is not None and not _is_hf_default_label_map(parsed_map):
                            default_map = parsed_map
                        elif parsed_map is not None:
                            logger.warning(
                                "Ignoring default LABEL_* id2label.json; keeping canonical mapping"
                            )
                    except Exception as exc:
                        logger.warning(
                            "Failed to parse id2label.json (%s); keeping canonical mapping",
                            type(exc).__name__,
                        )

                onnx_clf = li_mod.OnnxSequenceClassifier(
                    model_dir, default_id2label=default_map, max_length=self.max_length
                )
                new_id2label = dict(onnx_clf.id2label)
                new_label2id = {lbl: idx for idx, lbl in new_id2label.items()}
                self._reset_model_state()
                self._onnx_classifier = onnx_clf
                self.id2label = new_id2label
                self.label2id = new_label2id
                if self.id2label:
                    self.categories = [self.id2label[idx] for idx in sorted(self.id2label.keys())]
                logger.info("ONNX 分类模型已加载")
                return True
            except Exception as exc:
                self._reset_model_state()
                logger.error("ONNX 分类模型加载失败 (%s)", type(exc).__name__)
                return False

        if not TRANSFORMERS_AVAILABLE or AutoTokenizer is None or AutoModelForSequenceClassification is None:
            self._reset_model_state()
            logger.error("Transformer 依赖不可用，无法加载分类模型")
            return False

        if not model_dir.exists() or not model_dir.is_dir():
            self._reset_model_state()
            logger.error(f"模型目录不存在: {path}")
            return False

        try:
            label2id_path = model_dir / "label2id.json"
            id2label_path = model_dir / "id2label.json"

            new_tokenizer = AutoTokenizer.from_pretrained(
                model_dir,
                local_files_only=True,
                trust_remote_code=False,
            )
            new_model = AutoModelForSequenceClassification.from_pretrained(
                model_dir,
                local_files_only=True,
                trust_remote_code=False,
                use_safetensors=True,
            )
            new_model.to(self.device)
            new_model.eval()

            new_label2id: Optional[Dict[str, int]] = None
            new_id2label: Optional[Dict[int, str]] = None

            if label2id_path.exists():
                with open(label2id_path, 'r', encoding='utf-8') as f:
                    loaded_label2id = json.load(f)
                new_label2id = _parse_label2id_json(loaded_label2id, source_name="label2id.json")
                if new_label2id is None:
                    raise ValueError("Invalid label2id.json mapping")
            elif getattr(new_model.config, "label2id", None):
                new_label2id = _parse_label2id_json(
                    dict(new_model.config.label2id), source_name="config.label2id"
                )
                if new_label2id is None:
                    raise ValueError("Invalid config.label2id mapping")

            if id2label_path.exists():
                with open(id2label_path, 'r', encoding='utf-8') as f:
                    raw_id2label = json.load(f)
                new_id2label = _parse_id2label_json(raw_id2label, source_name="id2label.json")
                if new_id2label is None:
                    raise ValueError("Invalid id2label.json mapping")
            elif getattr(new_model.config, "id2label", None):
                new_id2label = _parse_id2label_json(
                    dict(new_model.config.id2label), source_name="config.id2label"
                )
                if new_id2label is None:
                    raise ValueError("Invalid config.id2label mapping")

            if not new_id2label and new_label2id:
                new_id2label = {idx: label for label, idx in new_label2id.items()}
            if not new_label2id and new_id2label:
                new_label2id = {label: idx for idx, label in new_id2label.items()}

            if not new_id2label or not new_label2id:
                raise ValueError("Missing valid id2label/label2id mapping")
            if _is_hf_default_label_map(new_id2label):
                raise ValueError("Default HF LABEL_* label map is not allowed")
            if len(set(new_id2label.values())) != len(new_id2label):
                raise ValueError("Duplicate label names in id2label mapping")
            if {lbl: idx for idx, lbl in new_id2label.items()} != new_label2id:
                raise ValueError("id2label and label2id mappings do not match")
            num_labels = getattr(new_model.config, "num_labels", None)
            if isinstance(num_labels, int) and not isinstance(num_labels, bool) and num_labels > 0:
                if len(new_id2label) != num_labels or set(new_id2label.keys()) != set(range(num_labels)):
                    raise ValueError("Label map does not match model num_labels")

            self._reset_model_state()
            self.tokenizer = new_tokenizer
            self.model = new_model
            self.label2id = new_label2id
            self.id2label = new_id2label
            if self.id2label:
                self.categories = [self.id2label[idx] for idx in sorted(self.id2label.keys())]

            logger.info(f"✅ Transformer 模型已加载: {path}")
            logger.info(f"当前设备: {self.device}")
            return True

        except Exception as e:
            self._reset_model_state()
            logger.error(f"模型加载失败: {e}")
            return False

    def get_category_distribution(self, df: pd.DataFrame) -> pd.Series:
        """统计分类结果分布；输入不合法时返回空 Series，便于调用方安全处理。"""
        if df.empty:
            logger.error("数据为空")
            return pd.Series(dtype='int64')

        if 'category' not in df.columns:
            logger.error("数据缺少 'category' 列")
            return pd.Series(dtype='int64')

        return df['category'].value_counts()


if __name__ == "__main__":
    classifier = ContentClassifier(
        model_path="./models/classifier_xlm_roberta"
    )

    history_df = pd.read_json('utils/output/history_data.jsonl', lines=True)
    result_df = classifier.batch_predict(history_df)
    result_df.to_csv('utils/output/result.csv', index=False)
