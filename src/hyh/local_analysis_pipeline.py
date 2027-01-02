"""Zero-heavy-dependency local experimental analysis pipeline (ONNX + Rule/Lexicon).

Used automatically when legacy optional packages (``jieba`` / ``scikit-learn`` /
``cntext``) are absent from the minimal runtime environment, while preserving:
1. First-class ONNX Runtime classification & sentiment inference when local
   ``.onnx`` models are configured or placed in ``<db_dir>/models/``;
2. Exact rule-priority compatibility with ``default_classify_rules.json``;
3. Explicit ``experimental=True`` labeling and truthful missing-data semantics;
4. Strict failure propagation when an explicitly configured model path cannot load.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
import json
import logging
import math
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Pattern, Sequence, Tuple
from urllib.parse import urlsplit

from .adaptive_routing import format_classifier_input
from .ingestion_parsers import _embedding_input_text
from .local_inference import (
    OnnxSequenceClassifier,
    _MODEL_LOCK,
    _default_models_root,
    _onnx_model_fingerprint,
    embed_texts,
    resolve_onnx_file,
)
from .security import is_symlink_or_reparse_point
from .taste_curation import get_curated_category_map

try:
    import pandas as _pd  # type: ignore
except ImportError:
    _pd = None

_ASCII_WORD_RE = re.compile(r"^[a-z0-9](?:[a-z0-9 _+-]*[a-z0-9])?$")
_DOMAIN_RULE_RE = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s]*)?$")
_NON_HOST_SCHEME_RE = re.compile(
    r"^(?:mailto|javascript|data|about|blob|chrome|edge|file|view-source):",
    re.IGNORECASE,
)
logger = logging.getLogger(__name__)

# Canonical alphabetical order matching classifier_train.build_label_mappings() and classifier.py.
DEFAULT_CLASSIFIER_ID2LABEL: Dict[int, str] = {
    0: "Entertainment",
    1: "Learning",
    2: "News",
    3: "Other",
    4: "Shopping",
    5: "Social",
    6: "Tools",
}

_CHANNEL_CATEGORY_FALLBACK = {
    "edu": "Learning",
    "learning": "Learning",
    "学习": "Learning",
    "ent": "Entertainment",
    "entertainment": "Entertainment",
    "娱乐": "Entertainment",
    "news": "News",
    "新闻": "News",
    "soc": "Social",
    "social": "Social",
    "社交": "Social",
    "shopping": "Shopping",
    "tools": "Tools",
}

_POS_TERMS = (
    "突破", "优化", "提升", "高效", "严谨", "可靠", "清晰", "深入", "创新", "成功",
    "优秀", "出色", "完善", "稳定", "流畅", "精准", "治愈", "干货", "推荐", "受益",
    "开源", "安全", "提速", "实用", "精读", "解决", "进步", "高质量", "喜悦", "认可",
    "精妙", "克制", "轻盈", "从容", "温润", "充实", "宁静", "扎实", "优雅", "深刻",
    "迷人", "动人", "惊艳", "纯粹", "透彻", "丰沛", "耐读", "值得", "回味", "典范",
    "务实", "可贵", "舒缓", "启发", "洞见", "匠心", "赞叹", "欣喜", "温暖", "舒适",
    "精彩", "出彩", "难忘", "酣畅", "清爽", "焦香", "多汁", "精致", "宏大", "安静细看",
    "breakthrough", "improved", "efficient", "reliable", "robust", "clear", "innovative",
    "excellent", "accurate", "helpful", "solved", "fast", "clean", "secure", "effective",
    "success", "great", "insightful", "recommended", "optimal",
    "thoughtful", "graceful", "gracefully", "compelling", "nuanced", "lucid", "elegant",
    "illuminating", "rewarding", "refreshing", "inspiring", "serene", "resonant", "masterful",
    "craftsmanship", "pragmatic", "delightful", "beautiful", "enriching", "nourishing",
    "constructive", "meaningful", "wonderful", "impressive", "remarkable", "admirable",
    "praised", "superb", "brilliant", "engaging", "enjoyable", "captivating", "eloquent",
    "coherent", "satisfying", "memorable", "restful", "restrained", "durability",
)
_NEG_TERMS = (
    "焦虑", "崩溃", "愤怒", "谣言", "震惊", "骂战", "骗局", "灾难", "恶化", "暴跌",
    "失败", "漏洞", "故障", "瘫痪", "泄露", "违规", "槽点", "垃圾", "坑人", "窒息",
    "绝望", "恐慌", "低俗", "标题党", "翻车", "烂尾", "维权", "虚假", "毒性", "疲劳",
    "引战", "煽动", "疯传", "吵翻", "指责", "站队", "虚标", "敷衍", "倦怠", "疲惫",
    "浮躁", "哗众取宠", "博眼球", "割韭菜", "智商税", "带节奏", "网暴", "互撕", "撕逼",
    "拉踩", "捧杀", "口水战", "水军", "造谣", "传谣", "失实", "夸大", "耸人听闻", "危言耸听",
    "惨败", "暴雷", "爆雷", "血亏", "避雷", "劝退", "失望", "混乱", "糟糕", "恶劣",
    "刺耳", "压抑", "内耗", "失控", "荒谬", "离谱", "炸锅", "怒斥", "惊掉下巴", "真假难辨",
    "不忍直视", "反感", "烂片", "差评", "毫无底线", "八卦", "传闻", "过载", "麻木",
    "crisis", "outage", "vulnerability", "crash", "leak", "fraud", "scam", "toxic",
    "anxiety", "outrage", "panic", "failure", "broken", "harmful", "worst", "angry",
    "disaster", "corrupt", "misleading", "fatal",
    "clickbait", "rage-bait", "ragebait", "hostile", "burnout", "exhausting", "exhausted",
    "obsolete", "shocking", "furious", "infuriating", "divisive", "polarized", "backlash",
    "scandal", "shameful", "absurd", "ridiculous", "pathetic", "disappointing", "disappointed",
    "mediocre", "bloated", "slop", "doomscrolling", "manipulative", "sensational", "alarmist",
    "fearmongering", "deceptive", "overhyped", "unverified", "rumor", "rumors", "gossip",
    "rant", "relentless", "overwhelming", "frustrating", "frustrated", "dread", "bleak",
    "grim", "terrible", "horrible", "awful", "unpaid", "slams", "destroys", "endless",
)
_CLAUSE_SPLIT_RE = re.compile(r"[，。！？；：,.!?;:\n]")
_SENTIMENT_MAX_CHARS = 32_000
# Linear-time bounded English negation pattern (contractions + optional linking verb & degree adverb).
_ASCII_NEGATION_PREFIX_RE = re.compile(
    r"(?<![a-z])(?:not|never|no|without|zero|hardly|barely|neither|nor|"
    r"isn't|aren't|wasn't|weren't|don't|doesn't|didn't|won't|wouldn't|"
    r"can't|cannot|couldn't|lacks?|lack of|far from|failed to|free of)"
    r"\s+(?:(?:be|seem|look|feel|appear|sound|become|stay|remain)\s+)?"
    r"(?:(?:very|really|truly|quite|so|too|ever|particularly|especially|remotely|at all)\s+)?$"
)
_CJK_NON_NEGATION_COMPOUNDS = (
    "不错", "不少", "不过", "不断", "不愧", "不赖", "不凡", "不仅", "不止", "不妨",
    "不同", "不均",
    "未来", "未必", "未尝",
    "无人机", "无限", "无缝", "无损", "无论", "无疑", "无数", "无敌", "无忧", "无妨",
    "无条件", "无偿", "无障碍", "无聊", "无关", "无奈",
    "没事", "没错",
)
_CJK_NON_NEGATION_RE = re.compile(
    r"不足(?!以)|" + "|".join(re.escape(w) for w in _CJK_NON_NEGATION_COMPOUNDS)
)
_CJK_NEGATION_PREFIX_RE = re.compile(
    r"(?:(?:并非|毫无|不足以|没有|不|没|未|无)(?:太|够|很|算|真|特别|明显|容易|可能|可|能|会|再|再也)?|"
    r"(?:对抗|摆脱|避免|告别|拒绝)[\u4e00-\u9fff]{0,5})$"
)
# Linear-time concessive/contrastive discourse clause cues (discounts pre-pivot setup, boosts post-pivot verdict).
_CONCESSIVE_CLAUSE_RE = re.compile(
    r"虽然|尽管|虽说|固然|表面(?:上)?|(?<![a-z])(?:although|though|while|despite|admittedly|superficially)(?![a-z])"
)
# Anchored via `.match(lowered, start, end)` at each clause start (zero substring allocation).
_CONTRAST_PIVOT_RE = re.compile(
    r"(?:但是|但|实则|然而|却|不过|反而|实际上|其实|(?:but|however|yet|actually|instead|nevertheless)(?![a-z]))"
)
# Precompiled single-pass ASCII lexicon patterns (word-boundary isolated, linear-time, O(N) total scan).
_POS_ASCII_TERMS = tuple(sorted((t for t in _POS_TERMS if t.isascii()), key=len, reverse=True))
_POS_CJK_TERMS = tuple(t for t in _POS_TERMS if not t.isascii())
_NEG_ASCII_TERMS = tuple(sorted((t for t in _NEG_TERMS if t.isascii()), key=len, reverse=True))
_NEG_CJK_TERMS = tuple(t for t in _NEG_TERMS if not t.isascii())
_POS_ASCII_RE = re.compile(
    r"(?<![a-z])(?:" + "|".join(re.escape(t) for t in _POS_ASCII_TERMS) + r")(?![a-z])"
)
_NEG_ASCII_RE = re.compile(
    r"(?<![a-z])(?:" + "|".join(re.escape(t) for t in _NEG_ASCII_TERMS) + r")(?![a-z])"
)
# Linear-time 4-channel clickbait / outrage framing intensity cues (strictly bounded, zero ReDoS).
_CLICKBAIT_OUTRAGE_RE = re.compile(
    r"won't believe|you need to see|worst in history|"
    r"every [a-z0-9_-]{1,24} (?:you use )?is dead|"
    r"震惊[！!]|惊呆了|内幕曝光|彻底凉了|全网怒了|炸锅了?|彻底吵翻|史上最[差烂惨]|"
    r"[!！]{2,}|[?？][!！]|[!！][?？]"
)
_DISALLOWED_MODEL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")

# Multi-purpose platform intent resolution helpers (linear-time, precompiled).
_VIDEO_PLATFORM_HOSTS = frozenset({"bilibili.com", "youtube.com", "youtu.be"})
_ZHIHU_COLUMN_HOST = "zhuanlan.zhihu.com"
_VIDEO_LEARNING_STRONG_RE = re.compile(
    r"科普|公开课|教程|教学|讲义|课程|原理|精读|论文|天体物理|天文科普|物理课|数学课|"
    r"编程|源码|算法讲解|系统架构|微积分|线性代数|量子力学|分子生物|深度学习|机器学习|"
    r"(?<![a-z0-9])(?:tutorial|course|lecture|masterclass|how it works|explained|"
    r"astrophysics|physics|mathematics|computer science|programming|algorithm|calculus|chemistry|neuroscience)(?![a-z0-9])",
    re.IGNORECASE,
)
_VIDEO_ENTERTAINMENT_GUARD_RE = re.compile(
    r"游戏|独立游戏|影评|电影|烂片|番剧|动漫|综艺|八卦|明星|穿搭|搞笑|纪录片|演唱会|翻唱|vlog|开箱|"
    r"(?<![a-z0-9])(?:game|gaming|cinema|movie|film|films|miyazaki|ghibli|anime|documentary|wildlife|music|concert|gameplay|trailer|comedy)(?![a-z0-9])",
    re.IGNORECASE,
)
_PLATFORM_SELF_MENTION_RE = re.compile(r"知乎|(?<![a-z0-9-])zhihu\.com(?![a-z0-9-])", re.IGNORECASE)
_CLASSIFY_MAX_CHARS = 16_000


def _sanitize_model_text(value: str) -> str:
    return _DISALLOWED_MODEL_CTRL_RE.sub("", value or "")

_COMPILED_DEFAULT_RULES: Optional[
    Tuple[List[Tuple[str, str, str, Pattern[str]]], List[Tuple[str, Pattern[str]]]]
] = None


def _keyword_regex_fragment(keyword: str) -> str:
    lowered = keyword.strip().lower()
    if not lowered:
        return ""
    escaped = re.escape(lowered)
    if _DOMAIN_RULE_RE.fullmatch(lowered):
        return rf"(?<![a-z0-9-]){escaped}(?![a-z0-9-]|\.[a-z0-9])"
    if _ASCII_WORD_RE.fullmatch(lowered):
        return rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return escaped


def _load_compiled_default_rules() -> Tuple[
    List[Tuple[str, str, str, Pattern[str]]], List[Tuple[str, Pattern[str]]]
]:
    global _COMPILED_DEFAULT_RULES
    if _COMPILED_DEFAULT_RULES is not None:
        return _COMPILED_DEFAULT_RULES

    rules_path = (
        Path(__file__).resolve().parents[1]
        / "lsj"
        / "src"
        / "algorithms"
        / "rules"
        / "default_classify_rules.json"
    )
    ordered_keys = ("Social", "Learning", "Shopping", "Entertainment", "News", "Tools", "Other")
    domain_entries: List[Tuple[int, int, str, str, str, Pattern[str]]] = []
    text_rules: List[Tuple[str, Pattern[str]]] = []
    if rules_path.is_file():
        raw = json.loads(rules_path.read_text(encoding="utf-8"))
        for order_idx, cat in enumerate(ordered_keys):
            kws = raw.get(cat) or []
            text_frags: List[str] = []
            for k in kws:
                lowered = str(k).strip().lower() if k is not None else ""
                if not lowered:
                    continue
                if _DOMAIN_RULE_RE.fullmatch(lowered):
                    if "/" in lowered:
                        d_host, rest = lowered.split("/", 1)
                        d_path = f"/{rest.rstrip('/')}" if rest.strip("/") else ""
                    else:
                        d_host, d_path = lowered, ""
                    dom_key = f"{d_host}{d_path}"
                    dom_pat = re.compile(
                        rf"(?<![a-z0-9-]){re.escape(dom_key)}(?![a-z0-9-]|\.[a-z0-9])",
                        re.IGNORECASE,
                    )
                    domain_entries.append(
                        (-len(d_host) - len(d_path), order_idx, cat, d_host, d_path, dom_pat)
                    )
                    continue
                frag = _keyword_regex_fragment(lowered)
                if frag:
                    text_frags.append(frag)
            if text_frags:
                text_rules.append((cat, re.compile("|".join(text_frags), re.IGNORECASE)))
    else:
        logger.warning(
            "Default classification rules file is missing (%s); rule-based classification disabled",
            rules_path.name,
        )
    # Longest domain/path rule wins; ties break by original rule order (matching classifier.py).
    domain_entries.sort(key=lambda item: (item[0], item[1]))
    domain_rules = [
        (cat, d_host, d_path, dom_pat)
        for _neg_len, _order_idx, cat, d_host, d_path, dom_pat in domain_entries
    ]
    _COMPILED_DEFAULT_RULES = (domain_rules, text_rules)
    return _COMPILED_DEFAULT_RULES


def _parse_url_host_path(url: str) -> Tuple[str, str]:
    raw = url.strip()
    if not raw or _NON_HOST_SCHEME_RE.match(raw):
        return ("", "")
    candidate = (
        raw
        if "://" in raw or raw.startswith("//")
        else (f"//{raw}" if "." in raw and " " not in raw else "")
    )
    if not candidate:
        return ("", "")
    try:
        parts = urlsplit(candidate)
        host = (parts.hostname or "").strip().lower().rstrip(".")
        path = (parts.path or "").lower()
        return (host, path)
    except ValueError:
        return ("", "")


def _host_matches(host: str, target_host: str) -> bool:
    return host == target_host or host.endswith(f".{target_host}")


def _vote_text_category(
    title_lower: str,
    body_lower: str,
    text_rules: Sequence[Tuple[str, Pattern[str]]],
    *,
    exclude_categories: Optional[Sequence[str]] = None,
) -> Optional[str]:
    excluded = set(exclude_categories or ())
    best_cat: Optional[str] = None
    best_score = 0.0
    for category, text_pat in text_rules:
        if category in excluded:
            continue
        score = 0.0
        if title_lower:
            title_hits = {m.lower() for m in text_pat.findall(title_lower)}
            score += 2.0 * len(title_hits)
        if body_lower:
            body_hits = {m.lower() for m in text_pat.findall(body_lower)}
            score += 1.0 * len(body_hits)
        if score > best_score:
            best_score = score
            best_cat = category
    return best_cat


def _classify_by_rules(url: str, title: str, body: str) -> Optional[str]:
    domain_rules, text_rules = _load_compiled_default_rules()
    url_lower = (url or "").lower()
    title_lower = (title or "")[:_CLASSIFY_MAX_CHARS].lower()
    body_lower = (body or "")[:_CLASSIFY_MAX_CHARS].lower()

    coarse_platform_fallback: Optional[str] = None
    if url_lower:
        host, path = _parse_url_host_path(url_lower)
        if host:
            # Stage 1A: Multi-purpose platform subpath overrides before coarse root-domain fallback.
            if _host_matches(host, "github.com"):
                path_segments = [seg for seg in path.split("/") if seg]
                if "discussions" in path_segments:
                    return "Social"

            # Stage 1B: Defer coarse multi-purpose platforms to content-intent refinement.
            if host == _ZHIHU_COLUMN_HOST:
                cleaned_title = _PLATFORM_SELF_MENTION_RE.sub(" ", title_lower)
                cleaned_body = _PLATFORM_SELF_MENTION_RE.sub(" ", body_lower)
                intent_cat = _vote_text_category(cleaned_title, cleaned_body, text_rules)
                if intent_cat is not None:
                    return intent_cat
                coarse_platform_fallback = "Social"
            elif any(_host_matches(host, vh) for vh in _VIDEO_PLATFORM_HOSTS):
                learn_title = len(set(_VIDEO_LEARNING_STRONG_RE.findall(title_lower))) if title_lower else 0
                learn_body = len(set(_VIDEO_LEARNING_STRONG_RE.findall(body_lower))) if body_lower else 0
                ent_title = len(set(_VIDEO_ENTERTAINMENT_GUARD_RE.findall(title_lower))) if title_lower else 0
                ent_body = len(set(_VIDEO_ENTERTAINMENT_GUARD_RE.findall(body_lower))) if body_lower else 0
                learn_score = 2 * learn_title + learn_body
                ent_score = 2 * ent_title + ent_body
                if learn_score >= 2 and (ent_score == 0 or learn_score >= ent_score + 2):
                    return "Learning"
                coarse_platform_fallback = "Entertainment"
            else:
                for category, d_host, d_path, _dom_pat in domain_rules:
                    if _host_matches(host, d_host):
                        if not d_path or path == d_path or path.startswith(f"{d_path}/"):
                            return category

    if coarse_platform_fallback is not None:
        return coarse_platform_fallback

    # Stage 4: Unlisted domains — check domain references in title/body, then weighted multi-hit text vote.
    for field_val in (title_lower, body_lower):
        if not field_val:
            continue
        for category, _d_host, _d_path, dom_pat in domain_rules:
            if dom_pat.search(field_val):
                return category
    return _vote_text_category(title_lower, body_lower, text_rules)


def _is_negated(lowered: str, idx: int) -> bool:
    raw_prefix = lowered[max(0, idx - 28) : idx]
    parts = _CLAUSE_SPLIT_RE.split(raw_prefix)
    clause_prefix = parts[-1] if parts else raw_prefix
    if _ASCII_NEGATION_PREFIX_RE.search(clause_prefix):
        return True
    cjk_window = clause_prefix[-12:]
    cleaned_cjk = _CJK_NON_NEGATION_RE.sub(lambda m: " " * len(m.group(0)), cjk_window).rstrip()
    return bool(_CJK_NEGATION_PREFIX_RE.search(cleaned_cjk))


def _build_clause_weight_index(lowered: str) -> Tuple[List[int], List[float]]:
    """Build O(N) clause start offsets and discourse weights with zero substring allocation."""
    starts: List[int] = []
    ends: List[int] = []
    n = len(lowered)
    pos = 0
    for sep in _CLAUSE_SPLIT_RE.finditer(lowered):
        seg_start = pos
        seg_end = sep.start()
        while seg_start < seg_end and lowered[seg_start].isspace():
            seg_start += 1
        if seg_start < seg_end:
            starts.append(seg_start)
            ends.append(seg_end)
        pos = sep.end()
    if pos < n:
        seg_start = pos
        while seg_start < n and lowered[seg_start].isspace():
            seg_start += 1
        if seg_start < n:
            starts.append(seg_start)
            ends.append(n)

    num_clauses = len(starts)
    if num_clauses == 0:
        return ([], [])

    weights = [1.0] * num_clauses
    for i in range(num_clauses):
        s_idx = starts[i]
        e_idx = ends[i]
        if _CONTRAST_PIVOT_RE.match(lowered, s_idx, e_idx) is not None:
            weights[i] = 1.55
            if i > 0:
                weights[i - 1] = 0.55
        elif i + 1 < num_clauses and _CONCESSIVE_CLAUSE_RE.search(lowered, s_idx, e_idx) is not None:
            weights[i] = 0.55
            if weights[i + 1] == 1.0:
                weights[i + 1] = 1.35
    return (starts, weights)


def _scan_lexicon_match_indices(
    lowered: str,
    ascii_pattern: Pattern[str],
    cjk_terms: Sequence[str],
) -> List[int]:
    """Scan full text once (O(N)) rather than per-clause, preventing O(clauses x terms) blowup."""
    indices: List[int] = [m.start() for m in ascii_pattern.finditer(lowered)]
    for term in cjk_terms:
        idx = lowered.find(term)
        while idx != -1:
            indices.append(idx)
            idx = lowered.find(term, idx + len(term))
    return indices


def _score_bilingual_sentiment_with_hits(text: str) -> Tuple[Optional[str], Optional[float], bool, int]:
    cleaned = (text or "").strip()
    if not cleaned:
        return (None, None, False, 0)
    lowered = cleaned[:_SENTIMENT_MAX_CHARS].lower()

    pos_indices = _scan_lexicon_match_indices(lowered, _POS_ASCII_RE, _POS_CJK_TERMS)
    neg_indices = _scan_lexicon_match_indices(lowered, _NEG_ASCII_RE, _NEG_CJK_TERMS)
    clickbait_hits = len(_CLICKBAIT_OUTRAGE_RE.findall(lowered))

    if not pos_indices and not neg_indices and clickbait_hits == 0:
        # Preserve Neutral/valid contract for zero-hit lexicon entries (locked by test_step2_onnx_and_inference.py).
        return ("Neutral", 0.0, True, 0)

    clause_starts, clause_weights = (
        _build_clause_weight_index(lowered) if (pos_indices or neg_indices) else ([], [])
    )

    def _clause_info_at(match_idx: int) -> Tuple[int, float]:
        if not clause_starts:
            return (0, 1.0)
        slot = bisect_right(clause_starts, match_idx) - 1
        if 0 <= slot < len(clause_weights):
            return (clause_starts[slot], clause_weights[slot])
        return (0, 1.0)

    pos_score = 0.0
    neg_score = 0.0
    hit_count = len(pos_indices) + len(neg_indices)

    for idx in pos_indices:
        c_start, w = _clause_info_at(idx)
        if idx > c_start and _is_negated(lowered, idx):
            neg_score += 1.0 * w
        else:
            pos_score += 1.0 * w

    for idx in neg_indices:
        c_start, w = _clause_info_at(idx)
        if idx > c_start and _is_negated(lowered, idx):
            pos_score += 0.7 * w
        else:
            neg_score += 1.0 * w

    # Bounded high-arousal clickbait / outrage framing boost (zero impact on neutral docs).
    if clickbait_hits > 0:
        capped_cb = min(clickbait_hits, 4)
        hit_count += capped_cb
        neg_score += 0.85 * capped_cb

    total = pos_score + neg_score
    if total == 0.0:
        return ("Neutral", 0.0, True, 0)
    raw_polarity = (pos_score - neg_score) / (total + 1.0)
    if not math.isfinite(raw_polarity):
        return (None, None, False, hit_count)
    polarity = round(max(-1.0, min(1.0, raw_polarity)), 6)
    if polarity > 0.12:
        return ("Positive", polarity, True, hit_count)
    if polarity < -0.12:
        return ("Negative", polarity, True, hit_count)
    return ("Neutral", polarity, True, hit_count)


def _score_bilingual_sentiment(text: str) -> Tuple[Optional[str], Optional[float], bool]:
    label, polarity, is_valid, _hit_count = _score_bilingual_sentiment_with_hits(text)
    return (label, polarity, is_valid)


class _ColumnView:
    """Minimal pandas.Series stand-in when running in minimal runtime without pandas."""

    def __init__(self, values: List[Any]):
        self._values = values

    def tolist(self) -> List[Any]:
        return list(self._values)

    def fillna(self, default: Any) -> "_ColumnView":
        return _ColumnView([default if v is None else v for v in self._values])

    def astype(self, tp: Any) -> "_ColumnView":
        return _ColumnView([tp(v) for v in self._values])

    def value_counts(self) -> "_CountsView":
        return _CountsView(Counter(self._values))


class _CountsView:
    def __init__(self, counts: Counter[Any]):
        self._counts = dict(counts)

    def to_dict(self) -> Dict[Any, int]:
        return dict(self._counts)


class _LightweightFrame:
    """Zero-dependency DataFrame adapter satisfying _run_lsj_pipeline & visualization_metrics."""

    def __init__(self, records: List[Dict[str, Any]]):
        self._records = records

    def __len__(self) -> int:
        return len(self._records)

    def __getitem__(self, key: str) -> _ColumnView:
        return _ColumnView([r.get(key) for r in self._records])

    def to_dict(self, orient: str = "records") -> Any:
        if orient != "records":
            raise ValueError("Only orient='records' is supported")
        return [dict(r) for r in self._records]


class _LocalReportWrapper:
    def __init__(self, payload: Dict[str, Any]):
        self._payload = payload

    def to_dict(self) -> Dict[str, Any]:
        return dict(self._payload)


class _LocalDietEvaluator:
    """Deterministic experimental diet quality evaluator without scipy/sklearn/cntext."""

    def __init__(self, *, classifier_engine: str, sentiment_engine: str, embedding_model: str):
        self.classifier_engine = classifier_engine
        self.sentiment_engine = sentiment_engine
        self.embedding_model = embedding_model

    def _compute(self, frame: Any) -> Dict[str, Any]:
        records = frame.to_dict("records")
        n = len(records)
        cat_counts = Counter(str(r.get("category") or "Other") for r in records)
        entropy = 0.0
        if n > 0 and len(cat_counts) > 1:
            for cnt in cat_counts.values():
                p = cnt / n
                if p > 0:
                    entropy -= p * math.log2(p)
            max_ent = math.log2(7.0)
            cat_div = round(min(1.0, entropy / max_ent), 4)
        else:
            cat_div = 0.0

        sims: List[float] = []
        for idx, r in enumerate(records):
            if idx <= 0 or r.get("similarity_valid") is not True:
                continue
            raw_sim = r.get("similarity")
            if isinstance(raw_sim, bool) or not isinstance(raw_sim, (int, float)):
                continue
            sim_val = float(raw_sim)
            if math.isfinite(sim_val) and 0.0 <= sim_val <= 1.0:
                sims.append(sim_val)
        if sims:
            avg_sim: Optional[float] = round(math.fsum(sims) / len(sims), 4)
            dup_ratio: Optional[float] = round(sum(1 for s in sims if s >= 0.85) / len(sims), 4)
            content_div: Optional[float] = round(max(0.0, min(1.0, 1.0 - avg_sim)), 4)
        else:
            avg_sim = None
            dup_ratio = None
            content_div = None

        valid_sents = [
            r
            for r in records
            if r.get("sentiment_valid") is True
            and isinstance(r.get("sentiment"), str)
            and r["sentiment"].strip().lower() in {"positive", "neutral", "negative"}
            and (
                r.get("polarity") is None
                or (
                    not isinstance(r.get("polarity"), bool)
                    and isinstance(r.get("polarity"), (int, float))
                    and math.isfinite(float(r["polarity"]))
                    and -1.0 <= float(r["polarity"]) <= 1.0
                )
            )
        ]
        if not valid_sents:
            raise ValueError("Incomplete valid sentiment measurements")
        neg_cnt = sum(1 for r in valid_sents if r["sentiment"].strip().lower() == "negative")
        pos_cnt = sum(1 for r in valid_sents if r["sentiment"].strip().lower() == "positive")
        neu_cnt = len(valid_sents) - neg_cnt - pos_cnt
        neg_ratio = round(neg_cnt / len(valid_sents), 4)
        sent_health = round(max(0.0, min(1.0, 1.0 - neg_ratio * 0.8)), 4)
        hit_counts = [
            int(r["lexicon_hit_count"])
            for r in records
            if isinstance(r.get("lexicon_hit_count"), int) and not isinstance(r.get("lexicon_hit_count"), bool)
        ]
        lexicon_hit_total: Optional[int] = sum(hit_counts) if hit_counts else None
        lexicon_zero_hit_count: Optional[int] = (
            sum(1 for c in hit_counts if c == 0) if hit_counts else None
        )

        if content_div is not None and dup_ratio is not None:
            novelty_score = round(max(0.0, min(1.0, 1.0 - dup_ratio)), 4)
            quality_score: Optional[float] = round(
                max(0.0, min(1.0, 0.35 * content_div + 0.35 * novelty_score + 0.30 * sent_health)),
                4,
            )
            overall_score = round(
                100.0 * (0.30 * ((cat_div + content_div) / 2.0) + 0.30 * sent_health + 0.40 * quality_score),
                2,
            )
        else:
            # No adjacent similarity pairs measured: omit similarity-derived scores and renormalize
            # over the measured components (category diversity + sentiment health) without double-counting.
            quality_score = None
            overall_score = round(100.0 * ((0.30 * cat_div + 0.30 * sent_health) / 0.60), 2)
        level = (
            "优秀" if overall_score >= 85
            else ("良好" if overall_score >= 70 else ("一般" if overall_score >= 55 else "警告"))
        )
        return {
            "overall_score": overall_score,
            "health_level": level,
            "engine": {
                "classifier": self.classifier_engine,
                "sentiment": self.sentiment_engine,
                "embedding": self.embedding_model,
                "experimental": True,
            },
            "diversity": {
                "category_diversity_score": cat_div,
                "category_entropy": round(entropy, 4),
                "similarity_count": len(sims),
                "content_diversity_score": content_div,
                "avg_similarity": avg_sim,
                "duplicate_ratio": dup_ratio,
            },
            "sentiment": {
                "sentiment_health_score": sent_health,
                "positive_count": pos_cnt,
                "neutral_count": neu_cnt,
                "negative_count": neg_cnt,
                "negative_ratio": neg_ratio,
                "lexicon_hit_count": lexicon_hit_total,
                "lexicon_zero_hit_count": lexicon_zero_hit_count,
            },
            "content_quality": {
                "content_quality_score": quality_score,
                "category_distribution": dict(cat_counts),
            },
        }

    def quick_evaluate(self, frame: Any) -> Dict[str, Any]:
        summary = self._compute(frame)
        return {
            "overall_score": summary["overall_score"],
            "health_level": summary["health_level"],
            "engine": summary["engine"],
        }

    def evaluate(self, frame: Any, detailed: bool = False) -> _LocalReportWrapper:
        return _LocalReportWrapper(self._compute(frame))


_CACHED_ONNX_CLASSIFIERS: Dict[str, Tuple[Tuple[Any, ...], OnnxSequenceClassifier]] = {}


def _load_optional_onnx_classifier(
    env_var: str, default_subdir: str, default_labels: Dict[int, str], db_path: Path
) -> Optional[OnnxSequenceClassifier]:
    explicit = (os.environ.get(env_var) or "").strip()
    if explicit:
        target = Path(explicit).expanduser()
        resolved_file = resolve_onnx_file(target)
        if resolved_file is None:
            with _MODEL_LOCK:
                _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
            raise RuntimeError(f"Configured {default_subdir} model could not be loaded")
        try:
            cache_key: Tuple[Any, ...] = (
                OnnxSequenceClassifier,
                str(resolved_file.resolve()),
                _onnx_model_fingerprint(resolved_file),
                tuple(sorted(default_labels.items())),
            )
        except OSError as exc:
            with _MODEL_LOCK:
                _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
            raise RuntimeError(
                f"Configured {default_subdir} model could not be loaded ({type(exc).__name__})"
            ) from None
        with _MODEL_LOCK:
            cached = _CACHED_ONNX_CLASSIFIERS.get(default_subdir)
            if cached is not None and cached[0] == cache_key:
                return cached[1]
            try:
                model = OnnxSequenceClassifier(target, default_id2label=default_labels)
            except Exception:
                _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
                raise
            _CACHED_ONNX_CLASSIFIERS[default_subdir] = (cache_key, model)
            return model

    default_root = _default_models_root(db_path)
    if is_symlink_or_reparse_point(default_root):
        with _MODEL_LOCK:
            _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
        return None
    candidate = default_root / default_subdir
    resolved_file = resolve_onnx_file(candidate)
    if resolved_file is not None:
        try:
            cache_key = (
                OnnxSequenceClassifier,
                str(resolved_file.resolve()),
                _onnx_model_fingerprint(resolved_file),
                tuple(sorted(default_labels.items())),
            )
            with _MODEL_LOCK:
                cached = _CACHED_ONNX_CLASSIFIERS.get(default_subdir)
                if cached is not None and cached[0] == cache_key:
                    return cached[1]
                model = OnnxSequenceClassifier(candidate, default_id2label=default_labels)
                _CACHED_ONNX_CLASSIFIERS[default_subdir] = (cache_key, model)
                return model
        except Exception as exc:
            with _MODEL_LOCK:
                _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
            logger.warning(
                "Default %s ONNX model failed to load (%s); falling back to rules",
                default_subdir,
                type(exc).__name__,
            )
            return None
    with _MODEL_LOCK:
        _CACHED_ONNX_CLASSIFIERS.pop(default_subdir, None)
    return None


_CANONICAL_CATEGORY_KEYS = {
    "news": "news",
    "entertainment": "entertainment",
    "learning": "learning",
    "social": "social",
    "shopping": "shopping",
    "tools": "tools",
    "other": "other",
    "ent": "entertainment",
    "edu": "learning",
    "soc": "social",
}


def _run_onnx_predict_batch(
    model: OnnxSequenceClassifier,
    inputs: Sequence[str],
    *,
    env_var: str,
    model_label: str,
) -> Optional[List[Tuple[str, float, Dict[str, float]]]]:
    """Run ONNX batch inference; re-raise for explicit config, warn & return None for default subdir."""
    explicit = bool((os.environ.get(env_var) or "").strip())
    try:
        return model.predict_batch(inputs)
    except Exception as exc:
        if explicit:
            logger.warning(
                "Configured %s ONNX inference failed (%s)",
                model_label,
                type(exc).__name__,
            )
            raise
        logger.warning(
            "Default %s ONNX inference failed (%s); falling back to rules/lexicon",
            model_label,
            type(exc).__name__,
        )
        return None


def _format_onnx_classifier_input(model: OnnxSequenceClassifier, title: str, url: str) -> str:
    sep_token = getattr(model, "sep_token", None)
    return format_classifier_input(
        _sanitize_model_text(title),
        _sanitize_model_text(url),
        mode="title_url",
        sep_token=sep_token,
    )


def classify_items_categories(
    rows: Sequence[Dict[str, Any]],
    *,
    db_path: Path,
    fallback_on_onnx_error: bool = False,
) -> List[str]:
    """Classify item rows into the 7 canonical lowercase dashboard category keys."""
    if not rows:
        return []
    try:
        cls_onnx = _load_optional_onnx_classifier(
            "IDM_CLASSIFIER_MODEL_PATH",
            "classifier",
            DEFAULT_CLASSIFIER_ID2LABEL,
            db_path,
        )
    except (RuntimeError, OSError, ValueError) as exc:
        if not fallback_on_onnx_error:
            raise
        logger.warning(
            "Configured classifier ONNX model failed to load (%s); falling back to rules/channel",
            type(exc).__name__,
        )
        cls_onnx = None

    curated_cats = get_curated_category_map(
        db_path,
        [int(r["id"]) for r in rows if r.get("id") is not None],
    )
    results: List[str] = []
    unmatched_indices: List[int] = []
    unmatched_inputs: List[str] = []

    for idx, r in enumerate(rows):
        row_id = int(r["id"]) if r.get("id") is not None else -1
        if row_id in curated_cats:
            results.append(_CANONICAL_CATEGORY_KEYS.get(curated_cats[row_id].lower(), "other"))
            continue
        title = str(r.get("title") or "")
        raw_text = r.get("text")
        text = str(raw_text) if raw_text is not None else title
        analysis_text = text if text.strip() else title
        url = str(r.get("url") or "")
        channel = str(r.get("channel") or "other")

        rule_cat = _classify_by_rules(url, title, analysis_text)
        if rule_cat is None and cls_onnx is not None:
            unmatched_indices.append(idx)
            unmatched_inputs.append(_format_onnx_classifier_input(cls_onnx, title, url))
        fallback_cat = rule_cat or _CHANNEL_CATEGORY_FALLBACK.get(channel.strip().lower(), "Other")
        results.append(_CANONICAL_CATEGORY_KEYS.get(fallback_cat.strip().lower(), "other"))

    if cls_onnx is not None and unmatched_indices:
        try:
            preds = _run_onnx_predict_batch(
                cls_onnx,
                unmatched_inputs,
                env_var="IDM_CLASSIFIER_MODEL_PATH",
                model_label="classifier",
            )
        except Exception as exc:
            if not fallback_on_onnx_error:
                raise
            logger.warning(
                "Configured classifier ONNX inference failed (%s); falling back to rules/channel",
                type(exc).__name__,
            )
            preds = None
        if preds is not None:
            unknown_count = 0
            for row_idx, (pred_label, _pred_conf, _dist) in zip(unmatched_indices, preds):
                norm_cat = _CANONICAL_CATEGORY_KEYS.get(str(pred_label or "").strip().lower())
                if norm_cat is None:
                    norm_cat = "other"
                    unknown_count += 1
                results[row_idx] = norm_cat
            if unknown_count:
                logger.warning(
                    "ONNX classifier returned %d unknown label(s); normalized to 'other'",
                    unknown_count,
                )

    return results


def execute_local_lightweight_pipeline(
    rows: Sequence[Dict[str, Any]], *, db_path: Path
) -> Dict[str, Any]:
    """Run ONNX-enabled or zero-dependency experimental pipeline over ordered item rows."""
    if not rows:
        return {"ok": True, "input_count": 0}

    cls_onnx = _load_optional_onnx_classifier(
        "IDM_CLASSIFIER_MODEL_PATH",
        "classifier",
        DEFAULT_CLASSIFIER_ID2LABEL,
        db_path,
    )
    sent_onnx = _load_optional_onnx_classifier(
        "IDM_SENTIMENT_MODEL_PATH",
        "sentiment",
        {0: "Negative", 1: "Neutral", 2: "Positive"},
        db_path,
    )

    curated_cats = get_curated_category_map(
        db_path,
        [int(r["id"]) for r in rows if r.get("id") is not None],
    )
    prepared: List[Dict[str, Any]] = []
    unmatched_indices: List[int] = []
    unmatched_inputs: List[str] = []
    analysis_texts: List[str] = []
    embed_inputs: List[str] = []

    for idx, r in enumerate(rows):
        row_id = int(r["id"]) if r.get("id") is not None else -1
        human_cat = curated_cats.get(row_id)
        title = str(r.get("title") or "")
        raw_text = r.get("text")
        text = str(raw_text) if raw_text is not None else title
        analysis_text = text if text.strip() else title
        url = str(r.get("url") or "")
        channel = str(r.get("channel") or "unknown")

        rule_cat = human_cat or _classify_by_rules(url, title, analysis_text)
        if rule_cat is None and cls_onnx is not None:
            unmatched_indices.append(idx)
            unmatched_inputs.append(_format_onnx_classifier_input(cls_onnx, title, url))

        fallback_cat = rule_cat or _CHANNEL_CATEGORY_FALLBACK.get(channel.strip().lower(), "Other")
        analysis_texts.append(analysis_text)
        embed_inputs.append(_embedding_input_text(title, analysis_text))
        prepared.append({
            "id": r["id"],
            "ts": r["ts"],
            "title": title,
            "url": url,
            "channel": channel,
            "analysis_text": analysis_text,
            "category": fallback_cat,
            "confidence": 1.0 if rule_cat else 0.6,
            "lexicon_hit_count": None,
        })

    active_cls_engine = "rules-domain-v2"
    if cls_onnx is not None and unmatched_indices:
        canonical_map = {
            "news": "News",
            "entertainment": "Entertainment",
            "learning": "Learning",
            "social": "Social",
            "shopping": "Shopping",
            "tools": "Tools",
            "other": "Other",
            "ent": "Entertainment",
            "edu": "Learning",
            "soc": "Social",
        }
        preds = _run_onnx_predict_batch(
            cls_onnx,
            unmatched_inputs,
            env_var="IDM_CLASSIFIER_MODEL_PATH",
            model_label="classifier",
        )
        if preds is not None:
            active_cls_engine = "onnxruntime"
            unknown_count = 0
            for row_idx, (pred_label, pred_conf, _dist) in zip(unmatched_indices, preds):
                norm_cat = canonical_map.get(str(pred_label or "").strip().lower())
                if norm_cat is None:
                    norm_cat = "Other"
                    unknown_count += 1
                prepared[row_idx]["category"] = norm_cat
                prepared[row_idx]["confidence"] = float(pred_conf)
            if unknown_count:
                logger.warning(
                    "ONNX classifier returned %d unknown label(s); normalized to 'Other'",
                    unknown_count,
                )

    active_sent_engine = "bilingual-lexicon-v2"
    sent_preds: Optional[List[Tuple[str, float, Dict[str, float]]]] = None
    non_empty_indices: List[int] = []
    if sent_onnx is not None:
        sanitized_sent_texts = [_sanitize_model_text(t) for t in analysis_texts]
        non_empty_indices = [i for i, t in enumerate(sanitized_sent_texts) if t.strip()]
        non_empty_texts = [sanitized_sent_texts[i] for i in non_empty_indices]
        if non_empty_texts:
            sent_preds = _run_onnx_predict_batch(
                sent_onnx,
                non_empty_texts,
                env_var="IDM_SENTIMENT_MODEL_PATH",
                model_label="sentiment",
            )
        else:
            sent_preds = []

    if sent_onnx is not None and sent_preds is not None:
        active_sent_engine = "onnxruntime"
        by_idx = dict(zip(non_empty_indices, sent_preds))
        for i in range(len(prepared)):
            if i not in by_idx:
                prepared[i]["sentiment"] = None
                prepared[i]["polarity"] = None
                prepared[i]["sentiment_valid"] = False
            else:
                lbl, _conf, dist = by_idx[i]
                canonical_sent = {
                    "positive": "Positive",
                    "neutral": "Neutral",
                    "negative": "Negative",
                }.get(str(lbl or "").strip().lower())
                dist_lower: Dict[str, float] = {}
                dist_ok = True
                for raw_k, raw_v in dist.items():
                    if isinstance(raw_v, bool) or not isinstance(raw_v, (int, float)):
                        dist_ok = False
                        break
                    fv = float(raw_v)
                    if not math.isfinite(fv):
                        dist_ok = False
                        break
                    lk = str(raw_k or "").strip().lower()
                    dist_lower[lk] = dist_lower.get(lk, 0.0) + fv
                if canonical_sent is None or not dist_ok:
                    prepared[i]["sentiment"] = None
                    prepared[i]["polarity"] = None
                    prepared[i]["sentiment_valid"] = False
                else:
                    p_pos = dist_lower.get("positive", 0.0)
                    p_neg = dist_lower.get("negative", 0.0)
                    diff = p_pos - p_neg
                    if not math.isfinite(diff):
                        prepared[i]["sentiment"] = None
                        prepared[i]["polarity"] = None
                        prepared[i]["sentiment_valid"] = False
                    else:
                        prepared[i]["sentiment"] = canonical_sent
                        prepared[i]["polarity"] = round(max(-1.0, min(1.0, diff)), 6)
                        prepared[i]["sentiment_valid"] = True
    else:
        for i, txt in enumerate(analysis_texts):
            title_part = str(prepared[i]["title"] or "").strip()
            body_part = str(txt or "").strip()
            if title_part and title_part.lower() not in body_part.lower():
                lex_input = f"{title_part}。{body_part}" if body_part else title_part
            else:
                lex_input = body_part
            lbl, pol, is_valid, hit_count = _score_bilingual_sentiment_with_hits(lex_input)
            prepared[i]["sentiment"] = lbl
            prepared[i]["polarity"] = pol
            prepared[i]["sentiment_valid"] = is_valid
            prepared[i]["lexicon_hit_count"] = hit_count

    vectors, embed_model_id, _dim = embed_texts(embed_inputs, db_path=db_path)
    for i in range(len(prepared)):
        if i == 0:
            prepared[i]["similarity"] = 0.0
            prepared[i]["similarity_valid"] = False
            continue
        prev_vec = vectors[i - 1]
        curr_vec = vectors[i]
        prev_finite = all(
            not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))
            for v in prev_vec
        )
        curr_finite = all(
            not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))
            for v in curr_vec
        )
        prev_has_norm = prev_finite and any(float(v) != 0.0 for v in prev_vec)
        curr_has_norm = curr_finite and any(float(v) != 0.0 for v in curr_vec)
        if not prev_has_norm or not curr_has_norm:
            prepared[i]["similarity"] = None
            prepared[i]["similarity_valid"] = False
        else:
            dot = math.fsum(float(a) * float(b) for a, b in zip(prev_vec, curr_vec))
            if not math.isfinite(dot):
                prepared[i]["similarity"] = None
                prepared[i]["similarity_valid"] = False
            else:
                prepared[i]["similarity"] = round(max(0.0, min(1.0, dot)), 6)
                prepared[i]["similarity_valid"] = True

    frame = _pd.DataFrame(prepared) if _pd is not None else _LightweightFrame(prepared)
    evaluator = _LocalDietEvaluator(
        classifier_engine=active_cls_engine,
        sentiment_engine=active_sent_engine,
        embedding_model=embed_model_id,
    )
    return {
        "ok": True,
        "input_count": int(len(prepared)),
        "evaluator": evaluator,
        "df3": frame,
    }
