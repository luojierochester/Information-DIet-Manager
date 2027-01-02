"""Local ONNX Runtime inference engine & zero-dependency bilingual semantic embedder.

Architecture:
1. Tier 1 (Neural ONNX Runtime): When ``onnxruntime`` is installed and a local model
   directory contains ``model_quantized.onnx`` or ``model.onnx`` plus tokenizer
   assets (``tokenizer.json`` or ``vocab.txt``), runs true quantized/FP32 Transformer
   inference on CPU without requiring PyTorch or HuggingFace ``transformers``.
2. Tier 2 (Zero-Dependency Bilingual Concept + N-gram Embedder): Out-of-the-box
   ``hybrid-concept-v2`` (256-d) embedder combining 64 curated cross-lingual (ZH/EN)
   semantic concept projections with 192 sublinear-TF word/CJK/chargram projections.
3. Strictly offline: never initiates network requests or exposes source text in errors.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import stat
import threading
import unicodedata
from typing import Any, Dict, List, Optional, Pattern, Sequence, Tuple

from .security import is_symlink_or_reparse_point

try:
    import numpy as _np  # type: ignore
except ImportError:
    _np = None

try:
    import onnxruntime as _ort  # type: ignore
except ImportError:
    _ort = None

try:
    from tokenizers import Tokenizer as _FastTokenizer  # type: ignore
except ImportError:
    _FastTokenizer = None

DEFAULT_CONCEPT_EMBEDDING_MODEL = "hybrid-concept-v2"
DEFAULT_CONCEPT_EMBEDDING_DIM = 256
CONCEPT_DIMS = 64
LEXICAL_DIMS = DEFAULT_CONCEPT_EMBEDDING_DIM - CONCEPT_DIMS
_CONCEPT_SUBSPACE_WEIGHT = 0.72
_LEXICAL_SUBSPACE_WEIGHT = math.sqrt(1.0 - _CONCEPT_SUBSPACE_WEIGHT * _CONCEPT_SUBSPACE_WEIGHT)
_CONCEPT_EMBED_MAX_CHARS = 32_000

_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_+#.-]{2,32}")
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")
_MODEL_LOCK = threading.RLock()
logger = logging.getLogger(__name__)

# 64 curated cross-lingual (ZH/EN) semantic concept clusters mapped into dims 0..63.
# Spans technical engineering, humanities, cinema, culinary arts, psychology, nature, and daily life.
_BILINGUAL_CONCEPTS: Tuple[Tuple[int, Tuple[str, ...]], ...] = (
    (0, ("llm", "transformer", "gpt", "大模型", "小模型", "语言模型", "生成式", "注意力机制", "kv cache", "rag", "agent", "智能体", "prompt", "微调", "lora", "context compression", "attention block")),
    (1, ("machine learning", "deep learning", "neural", "机器学习", "深度学习", "神经网络", "人工智能", "梯度", "反向传播", "过拟合", "损失函数", "训练", "数据集", "embedding", "向量")),
    (2, ("inference", "quantiz", "onnx", "tensorrt", "llama.cpp", "low-latency", "edge inference", "on-device", "pruning", "推理", "量化", "蒸馏", "剪枝", "算子", "吞吐", "低延迟", "端侧", "部署优化", "int8", "fp16")),
    (3, ("rust", "tokio", "async", "concurrency", "系统编程", "异步", "协程", "并发", "多线程", "死锁", "互斥锁", "无锁", "内存安全", "生命周期", "所有权")),
    (4, ("kernel", "linux", "operating system", "windows", "win32", "macos", "simd", "avx", "内核", "操作系统", "调度器", "零拷贝", "内存池", "系统调用", "虚拟内存", "中断", "缓存行", "窗口管理", "桌面系统")),
    (5, ("database", "sqlite", "sqlite3", "postgres", "mysql", "fts5", "write-ahead", "checkpoint", "storage engine", "数据库", "索引", "事务", "存储引擎", "查询优化", "向量检索", "全文检索", "wal", "b-tree", "sql")),
    (6, ("frontend", "vue", "react", "typescript", "javascript", "css", "vite", "web api", "webapi", "前端", "组件", "渲染", "浏览器", "状态管理", "响应式", "echarts")),
    (7, ("backend", "fastapi", "microservice", "rest", "graphql", "grpc", "后端", "接口", "网关", "高并发", "限流", "幂等", "架构设计", "服务端")),
    (8, ("cloud", "kubernetes", "docker", "devops", "ci/cd", "云原生", "容器", "集群", "弹性伸缩", "监控", "可观测性", "日志", "流水线")),
    (9, ("security", "privacy", "encryption", "oauth", "zero-trust", "sandbox", "capability token", "exfiltration", "网络安全", "隐私", "加密", "鉴权", "密钥", "漏洞", "注入", "沙箱", "零信任", "主权")),
    (10, ("semiconductor", "chip", "chiplet", "cowos", "hybrid bonding", "foundry", "foundries", "transistor", "gpu", "wafer", "lithography", "euv", "半导体", "芯片", "光刻", "晶圆", "制程", "封装", "算力", "显卡")),
    (11, ("algorithm", "leetcode", "graph theory", "shortest path", "dynamic programming", "算法", "数据结构", "动态规划", "图论", "最短路", "二叉树", "复杂度", "哈希", "排序")),
    (12, ("compiler", "llvm", "jvm", "garbage collection", "python", "golang", "编译器", "虚拟机", "垃圾回收", "字节码", "类型系统", "静态分析")),
    (13, ("arxiv", "paper", "research", "ablation", "empirical study", "preprint", "benchmark", "论文", "科研", "消融实验", "对照实验", "基准测试", "综述", "学术", "期刊")),
    (14, ("biology", "genomics", "protein", "medicine", "clinical", "physiology", "生物", "基因", "蛋白质", "医学", "临床", "细胞", "药物", "健康", "生命科学")),
    (15, ("physics", "quantum", "optics", "infrared", "wavelength", "thermodynamics", "mathematics", "statistics", "物理", "量子", "光学", "红外", "散射", "热力学", "数学", "概率", "统计", "线性代数", "微积分", "拓扑", "科普")),
    (16, ("finance", "economy", "macroeconomic", "monetary", "stock", "interest rate", "inflation", "supply chain", "freight", "shipping", "container", "logistics", "金融", "宏观经济", "股市", "财报", "利率", "通胀", "货币", "投资", "估值", "供应链", "海运", "集装箱", "运价", "港口")),
    (17, ("startup", "product", "saas", "business", "market", "创业", "产品经理", "商业模式", "增长", "用户留存", "市场调研", "融资")),
    (18, ("news", "breaking", "policy", "diplomacy", "reuters", "新闻", "时事", "政策", "国际", "通报", "发布会", "社论", "深度报道")),
    (19, ("video", "bilibili", "youtube", "streaming", "film", "films", "movie", "视频", "影视", "电影", "纪录片", "番剧", "直播", "剪辑", "弹幕", "up主")),
    (20, ("game", "gaming", "steam", "raytracing", "shader", "engine", "游戏", "独立游戏", "渲染管线", "光线追踪", "着色器", "电竞", "通关", "攻略")),
    (21, ("music", "audio", "podcast", "concert", "playlist", "音乐", "播客", "歌单", "编曲", "耳机", "声学", "乐评")),
    (22, ("social", "community", "discussion", "reddit", "zhihu", "weibo", "社交", "社区", "讨论", "知乎", "微博", "热榜", "话题", "观点", "问答")),
    (23, ("attention", "minimalism", "focus", "pkm", "echo chamber", "long-form reading", "deep reading", "context switching", "注意力", "信息饮食", "信息茧房", "深度阅读", "精读", "数字极简", "知识管理", "专注", "同质化", "慢消遣")),
    (24, ("shopping", "ecommerce", "discount", "review", "unboxing", "购物", "电商", "旗舰店", "优惠", "性价比", "测评", "开箱", "下单", "促销")),
    (25, ("tools", "productivity", "email", "calendar", "notion", "obsidian", "extension", "command palette", "workflow", "shortcut", "工具", "效率", "邮箱", "日历", "插件", "工作流", "快捷键", "分屏", "办公自动化", "笔记软件")),
    (26, ("ui design", "ux design", "design system", "interaction design", "visual design", "product design", "spatial layout", "ui", "ux", "typography", "animation", "figma", "界面设计", "交互设计", "视觉设计", "产品设计", "设计系统", "交互", "排版", "配色", "动效", "用户体验")),
    (27, ("career", "interview", "resume", "engineering", "面试", "简历", "大厂", "校招", "社招", "职业发展", "代码审查", "重构")),
    (28, ("open source", "github", "license", "repository", "开源", "仓库", "社区贡献", "版本发布", "提交")),
    (29, ("local-first", "local file", "local files", "plain file", "cloud lock-in", "data ownership", "sidecar", "offline", "edge ai", "personal data", "本地优先", "本地文件", "本地存储", "纯本地", "离线", "端侧智能", "个人数据", "本地运行", "零上传", "桌面软件")),
    (30, ("anxiety", "rumor", "rumors", "gossip", "clickbait", "outrage", "hot take", "shocking", "angry", "焦虑", "谣言", "传闻", "八卦", "疯传", "标题党", "骂战", "吵翻", "站队", "引战", "愤怒", "震惊", "崩溃", "负面")),
    (31, ("tutorial", "guide", "documentation", "course", "handbook", "教程", "指南", "官方文档", "课程", "入门", "实战", "手册", "笔记")),
    (32, ("cinema", "cinematography", "auteur", "montage", "screenplay", "box office", "film essay", "video essay", "soundscape", "sound design", "ambient", "imax", "framing", "miyazaki", "ghibli", "电影美学", "长镜头", "蒙太奇", "声画", "声场", "影评", "院线", "导演", "视听语言", "视觉构图", "画幅", "空间调度")),
    (33, ("literature", "novel", "poetry", "memoir", "biography", "book review", "文学", "小说", "散文", "诗歌", "书评", "传记", "叙事", "出版", "书单")),
    (34, ("coffee", "espresso", "pour-over", "roasting", "extraction", "caffeine", "matcha", "咖啡", "手冲", "浓缩", "浅烘", "萃取", "咖啡因", "茶道", "乌龙", "风味轮")),
    (35, ("cooking", "recipe", "culinary", "fermentation", "maillard", "gastronomy", "baking", "sous-vide", "steak", "flavor", "aroma", "烹饪", "食谱", "发酵", "美拉德", "美食", "厨艺", "食材", "调味", "火候", "低温慢煮", "牛排", "焦化", "风味", "香气")),
    (36, ("psychology", "cognition", "cognitive", "cognitive arousal", "neuroscience", "dopamine", "mindfulness", "behavioral", "心理学", "认知科学", "认知", "脑科学", "大脑", "多巴胺", "正念", "行为科学", "情绪调节", "心流")),
    (37, ("sleep", "circadian", "melatonin", "metabolism", "longevity", "cardiovascular", "daylight", "screen cadence", "睡眠", "昼夜节律", "生物钟", "褪黑素", "新陈代谢", "营养学", "心血管", "免疫力", "作息")),
    (38, ("hiking", "trail", "mountaineering", "cycling", "marathon", "camping", "徒步", "露营", "登山", "骑行", "马拉松", "越野跑", "力量训练", "有氧", "户外装备")),
    (39, ("photography", "camera", "mirrorless", "aperture", "shutter", "color grading", "lens", "摄影", "相机", "微单", "镜头", "光圈", "快门", "调色", "构图", "胶片")),
    (40, ("architecture", "urbanism", "bauhaus", "interior", "spatial", "museum", "建筑", "城市规划", "包豪斯", "室内设计", "空间美学", "工业设计", "美术馆", "古建筑")),
    (41, ("history", "archaeology", "civilization", "dynasty", "archive", "anthropology", "历史", "考古", "文明", "史料", "古籍", "人类学", "博物馆", "碑刻", "近代史")),
    (42, ("philosophy", "ethics", "epistemology", "phenomenology", "stoicism", "aesthetics", "哲学", "伦理学", "认识论", "现象学", "存在主义", "斯多葛", "美学", "思辨")),
    (43, ("linguistics", "etymology", "phonetics", "grammar", "translation", "bilingual", "语言学", "词源", "语音", "语法", "翻译", "双语", "外语学习", "词汇", "语料库")),
    (44, ("ecology", "climate", "biodiversity", "renewable", "solar", "botany", "wildlife", "生态", "气候变化", "生物多样性", "新能源", "光伏", "植物学", "自然观察", "碳中和")),
    (45, ("astronomy", "astrophysics", "telescope", "spacecraft", "orbit", "exoplanet", "nebula", "interstellar", "webb", "jwst", "天文", "天体物理", "望远镜", "航天", "火箭", "轨道", "系外行星", "宇宙学", "深空", "星云", "星际", "韦伯")),
    (46, ("symphony", "orchestra", "jazz", "vinyl", "synthesizer", "acoustics", "交响乐", "古典音乐", "爵士", "黑胶", "合成器", "声学工程", "配乐", "音色", "混音")),
    (47, ("painting", "illustration", "sculpture", "contemporary art", "curator", "gallery", "绘画", "插画", "雕塑", "当代艺术", "策展", "画廊", "书法", "版画", "艺术史")),
    (48, ("travel", "itinerary", "geography", "heritage", "expedition", "island", "旅行", "游记", "地理", "铁道", "古镇", "世界遗产", "风土", "漫步")),
    (49, ("asset allocation", "etf", "dividend", "compound interest", "portfolio", "budget", "个人理财", "资产配置", "指数基金", "定投", "复利", "债券", "记账", "现金流")),
    (50, ("copyright", "patent", "antitrust", "compliance", "regulation", "jurisprudence", "法律", "合规", "版权", "知识产权", "专利", "反垄断", "监管政策", "判例")),
    (51, ("pedagogy", "curriculum", "cognitive load", "spaced repetition", "flashcard", "教育学", "终身学习", "间隔重复", "费曼学习法", "记忆曲线", "课程设计", "读书笔记")),
    (52, ("mechanical keyboard", "oled", "monitor", "multi-monitor", "ergonomic", "laptop", "nas", "dpi", "4k", "ips", "机械键盘", "显示器", "多显示器", "高分屏", "双显", "色准", "护眼", "低蓝光", "人体工学", "笔记本", "续航", "路由器", "私有云")),
    (53, ("electric vehicle", "autonomous driving", "chassis", "aerodynamics", "battery pack", "新能源汽车", "电动车", "自动驾驶", "智能座舱", "底盘", "动力电池", "试驾")),
    (54, ("sociology", "demographics", "urbanization", "remote work", "burnout", "社会学", "人口结构", "城市化", "远程办公", "职业倦怠", "田野调查", "社会观察")),
    (55, ("investigative", "documentary", "fact-check", "correspondent", "longform", "深度调查", "纪实", "特稿", "非虚构", "事实核查", "人物专访", "田野纪实")),
    (56, ("narrative design", "level design", "roguelike", "tabletop", "worldbuilding", "叙事设计", "关卡设计", "桌游", "角色扮演", "世界观设定", "交互叙事")),
    (57, ("stationery", "fountain pen", "woodworking", "ceramics", "declutter", "文具", "钢笔", "手账", "木工", "陶艺", "手作", "断舍离", "器物")),
    (58, ("feline", "canine", "veterinary", "animal behavior", "aquarium", "宠物", "猫咪", "狗狗", "动物行为", "兽医", "水族", "伴侣动物")),
    (59, ("premier league", "nba", "tennis", "badminton", "olympics", "tactics", "战术分析", "足球", "篮球", "网球", "羽毛球", "奥运会", "赛事复盘")),
    (60, ("infographic", "cartography", "color palette", "visual encoding", "visual analytics", "data visualization", "charting", "scatter", "perception", "数据可视化", "可视化", "信息图", "制图学", "字体排印", "色彩系统", "图表设计", "散点")),
    (61, ("robotics", "actuator", "microcontroller", "esp32", "raspberry pi", "3d printing", "机器人", "嵌入式", "单片机", "树莓派", "无人机", "3d打印", "传感器")),
    (62, ("sommelier", "vineyard", "whisky", "craft beer", "terroir", "tasting", "风土", "精酿", "威士忌", "葡萄酒", "品鉴", "产地", "发酵风味")),
    (63, ("information diet", "slow media", "doomscrolling", "algorithmic feed", "digital detox", "context switching", "long-form reading", "信息食谱", "信息饮食", "饮食隐喻", "慢阅读", "深层消化", "瀑布流", "信息过载", "情绪盐分", "原切全食", "算法快餐", "算法推荐")),
)


def _is_cjk_char(cp: int) -> bool:
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0x20000 <= cp <= 0x2A6DF
        or 0xF900 <= cp <= 0xFAFF
    )


def _is_punctuation(ch: str) -> bool:
    cp = ord(ch)
    if (33 <= cp <= 47) or (58 <= cp <= 64) or (91 <= cp <= 96) or (123 <= cp <= 126):
        return True
    return unicodedata.category(ch).startswith("P")


class LightweightTokenizer:
    """Offline tokenizer supporting HuggingFace ``tokenizer.json`` and BERT ``vocab.txt``."""

    def __init__(self, model_dir: Path, max_length: int = 256):
        if isinstance(max_length, bool) or not isinstance(max_length, int) or max_length < 1:
            raise ValueError("max_length must be an integer >= 1")
        self.model_dir = model_dir
        self.max_length = max(8, max_length)
        self._fast: Any = None
        self._fast_lock = threading.Lock()
        self.vocab: Dict[str, int] = {}
        self.do_lower_case = True
        self.cls_id = 101
        self.sep_id: Optional[int] = 102
        self.sep_token: Optional[str] = None
        self.pad_id = 0
        self.unk_id = 100
        self._load()

    def _read_special_token_metadata(self) -> Tuple[Optional[int], Optional[str], Optional[str]]:
        pad_id: Optional[int] = None
        pad_token: Optional[str] = None
        sep_token: Optional[str] = None
        for fname in ("tokenizer_config.json", "config.json"):
            p = self.model_dir / fname
            if not p.is_file():
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            if pad_id is None:
                raw_pid = data.get("pad_token_id")
                if isinstance(raw_pid, int) and not isinstance(raw_pid, bool) and raw_pid >= 0:
                    pad_id = raw_pid
            if fname == "tokenizer_config.json":
                if pad_token is None:
                    raw_pt = data.get("pad_token")
                    if isinstance(raw_pt, str) and raw_pt:
                        pad_token = raw_pt
                    elif isinstance(raw_pt, dict):
                        content = raw_pt.get("content")
                        if isinstance(content, str) and content:
                            pad_token = content
                if sep_token is None:
                    raw_st = data.get("sep_token")
                    if isinstance(raw_st, str) and raw_st:
                        sep_token = raw_st
                    elif isinstance(raw_st, dict):
                        content = raw_st.get("content")
                        if isinstance(content, str) and content:
                            sep_token = content
        return pad_id, pad_token, sep_token

    def _load(self) -> None:
        tok_cfg_path = self.model_dir / "tokenizer_config.json"
        if tok_cfg_path.is_file():
            try:
                cfg = json.loads(tok_cfg_path.read_text(encoding="utf-8"))
                if isinstance(cfg.get("do_lower_case"), bool):
                    self.do_lower_case = cfg["do_lower_case"]
                if isinstance(cfg.get("model_max_length"), int) and 8 <= cfg["model_max_length"] <= 8192:
                    self.max_length = min(self.max_length, cfg["model_max_length"])
            except Exception as exc:
                logger.warning(
                    "Failed to parse tokenizer_config.json (%s)",
                    type(exc).__name__,
                )

        cfg_pad_id, cfg_pad_token, cfg_sep_token = self._read_special_token_metadata()
        sep_candidates: List[str] = []
        if cfg_sep_token is not None:
            sep_candidates.append(cfg_sep_token)
        for candidate in ("[SEP]", "</s>"):
            if candidate not in sep_candidates:
                sep_candidates.append(candidate)

        tok_json = self.model_dir / "tokenizer.json"
        if _FastTokenizer is not None and tok_json.is_file():
            self._fast = _FastTokenizer.from_file(str(tok_json))
            self._fast.no_padding()
            self._fast.enable_truncation(max_length=self.max_length)
            resolved_pad: Optional[int] = cfg_pad_id
            if resolved_pad is None and cfg_pad_token is not None:
                resolved_pad = self._fast.token_to_id(cfg_pad_token)
            if resolved_pad is None:
                for candidate in ("[PAD]", "<pad>", "<|pad|>", "<|endoftext|>"):
                    cand_id = self._fast.token_to_id(candidate)
                    if cand_id is not None:
                        resolved_pad = int(cand_id)
                        break
            self.pad_id = int(resolved_pad) if resolved_pad is not None else 0
            resolved_sep_token: Optional[str] = None
            resolved_sep_id: Optional[int] = None
            for candidate in sep_candidates:
                cand_id = self._fast.token_to_id(candidate)
                if cand_id is not None:
                    resolved_sep_token = candidate
                    resolved_sep_id = int(cand_id)
                    break
            self.sep_token = resolved_sep_token
            self.sep_id = resolved_sep_id
            if self.sep_id is None:
                logger.warning("Fast tokenizer has no [SEP]/</s> separator token")
            return

        if tok_json.is_file():
            raw = json.loads(tok_json.read_text(encoding="utf-8"))
            model_obj = raw.get("model") or {}
            model_type = str(model_obj.get("type") or "").strip().lower()
            vocab_raw = model_obj.get("vocab")
            if model_type in {"bpe", "unigram"} or isinstance(vocab_raw, list):
                raise RuntimeError(
                    f"Tokenizer model type {model_type or 'unigram'!r} requires the 'tokenizers' package"
                )
            if isinstance(vocab_raw, dict):
                self.vocab = {str(k): int(v) for k, v in vocab_raw.items()}
            for added in raw.get("added_tokens") or []:
                if isinstance(added, dict) and "content" in added and "id" in added:
                    self.vocab[str(added["content"])] = int(added["id"])
        else:
            vocab_txt = self.model_dir / "vocab.txt"
            if not vocab_txt.is_file():
                raise RuntimeError("Tokenizer vocabulary not found in ONNX directory")
            lines = vocab_txt.read_text(encoding="utf-8").splitlines()
            self.vocab = {token: idx for idx, token in enumerate(lines)}

        if not self.vocab:
            raise RuntimeError("Empty tokenizer vocabulary")

        self.cls_id = self.vocab.get("[CLS]", self.vocab.get("<s>", 0))
        resolved_sep_token = None
        resolved_sep_id = None
        for candidate in sep_candidates:
            if candidate in self.vocab:
                resolved_sep_token = candidate
                resolved_sep_id = self.vocab[candidate]
                break
        self.sep_token = resolved_sep_token
        self.sep_id = resolved_sep_id
        if self.sep_id is None:
            logger.warning("Tokenizer vocabulary has no [SEP]/</s> separator token")
        if cfg_pad_id is not None:
            self.pad_id = cfg_pad_id
        elif cfg_pad_token is not None and cfg_pad_token in self.vocab:
            self.pad_id = self.vocab[cfg_pad_token]
        else:
            self.pad_id = self.vocab.get("[PAD]", self.vocab.get("<pad>", 0))
        self.unk_id = self.vocab.get("[UNK]", self.vocab.get("<unk>", 0))

    def _basic_tokens(self, text: str) -> List[str]:
        cleaned = unicodedata.normalize("NFKC", text or "")
        if self.do_lower_case:
            cleaned = cleaned.lower()
        spaced: List[str] = []
        for ch in cleaned:
            cp = ord(ch)
            if cp == 0 or cp == 0xFFFD or unicodedata.category(ch).startswith("C"):
                spaced.append(" ")
            elif _is_cjk_char(cp) or _is_punctuation(ch):
                spaced.append(f" {ch} ")
            else:
                spaced.append(ch)
        return "".join(spaced).split()

    def _wordpiece(self, token: str) -> List[int]:
        if token in self.vocab:
            return [self.vocab[token]]
        # SentencePiece leading-space fallback
        sp_tok = f"\u2581{token}"
        if sp_tok in self.vocab:
            return [self.vocab[sp_tok]]
        if len(token) > 100:
            return [self.unk_id]
        sub_ids: List[int] = []
        start = 0
        n = len(token)
        while start < n:
            end = n
            matched: Optional[int] = None
            while start < end:
                substr = token[start:end]
                cand = substr if start == 0 else f"##{substr}"
                if cand in self.vocab:
                    matched = self.vocab[cand]
                    break
                if start > 0 and substr in self.vocab:
                    matched = self.vocab[substr]
                    break
                end -= 1
            if matched is None:
                return [self.unk_id]
            sub_ids.append(matched)
            start = end
        return sub_ids

    def encode_batch(self, texts: Sequence[str], max_length: Optional[int] = None) -> Dict[str, Any]:
        if max_length is not None:
            if isinstance(max_length, bool) or not isinstance(max_length, int) or max_length < 1:
                raise ValueError("max_length must be an integer >= 1")
            cap = min(self.max_length, max_length)
        else:
            cap = self.max_length
        if self._fast is not None:
            with self._fast_lock:
                self._fast.enable_truncation(max_length=cap)
                encodings = self._fast.encode_batch([str(t or "") for t in texts])
            seq_len = max(1, min(cap, max((len(e.ids) for e in encodings), default=1)))
            ids_rows = []
            mask_rows = []
            type_rows = []
            for enc in encodings:
                ids = list(enc.ids[:seq_len])
                mask = list(enc.attention_mask[:seq_len])
                tids = list(enc.type_ids[:seq_len]) if enc.type_ids else [0] * len(ids)
                pad_n = seq_len - len(ids)
                if pad_n > 0:
                    ids.extend([self.pad_id] * pad_n)
                    mask.extend([0] * pad_n)
                    tids.extend([0] * pad_n)
                ids_rows.append(ids)
                mask_rows.append(mask)
                type_rows.append(tids)
        else:
            raw_ids: List[List[int]] = []
            body_budget = max(1, cap - (1 + (1 if self.sep_id is not None else 0)))
            for text in texts:
                pieces: List[int] = []
                for word in self._basic_tokens(str(text or "")):
                    pieces.extend(self._wordpiece(word))
                    if len(pieces) >= body_budget:
                        pieces = pieces[:body_budget]
                        break
                row_ids = [self.cls_id, *pieces]
                if self.sep_id is not None:
                    row_ids.append(self.sep_id)
                raw_ids.append(row_ids)
            seq_len = max(1, max((len(r) for r in raw_ids), default=2))
            ids_rows = []
            mask_rows = []
            type_rows = []
            for ids in raw_ids:
                pad_n = seq_len - len(ids)
                mask = [1] * len(ids) + [0] * pad_n
                padded = ids + [self.pad_id] * pad_n
                ids_rows.append(padded)
                mask_rows.append(mask)
                type_rows.append([0] * seq_len)

        if _np is not None:
            return {
                "input_ids": _np.asarray(ids_rows, dtype=_np.int64),
                "attention_mask": _np.asarray(mask_rows, dtype=_np.int64),
                "token_type_ids": _np.asarray(type_rows, dtype=_np.int64),
            }
        return {
            "input_ids": ids_rows,
            "attention_mask": mask_rows,
            "token_type_ids": type_rows,
        }


def resolve_onnx_file(model_path: Path) -> Optional[Path]:
    """Return quantized or FP32 ONNX file if present, preferring INT8 quantized.

    Rejects symlinks and Windows junctions/reparse points on the target,
    its parent directory (for direct ``.onnx`` files), or sibling ``.onnx.data``.
    """
    if not os.path.lexists(model_path) or is_symlink_or_reparse_point(model_path):
        return None
    try:
        st = os.lstat(model_path)
    except OSError:
        return None
    if stat.S_ISREG(st.st_mode) and model_path.suffix.lower() == ".onnx":
        if is_symlink_or_reparse_point(model_path.parent):
            return None
        ext_data = Path(f"{model_path}.data")
        if os.path.lexists(ext_data) and is_symlink_or_reparse_point(ext_data):
            return None
        return model_path
    if stat.S_ISDIR(st.st_mode):
        for name in ("model_quantized.onnx", "model_int8.onnx", "model.onnx"):
            candidate = model_path / name
            if not os.path.lexists(candidate) or is_symlink_or_reparse_point(candidate):
                continue
            try:
                cst = os.lstat(candidate)
            except OSError:
                continue
            if not stat.S_ISREG(cst.st_mode):
                continue
            ext_data = Path(f"{candidate}.data")
            if os.path.lexists(ext_data) and is_symlink_or_reparse_point(ext_data):
                continue
            return candidate
    return None


def _create_ort_session(onnx_file: Path) -> Any:
    if _ort is None:
        raise RuntimeError("onnxruntime is not installed")
    opts = _ort.SessionOptions()
    opts.graph_optimization_level = _ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.intra_op_num_threads = max(1, min(4, os.cpu_count() or 2))
    opts.inter_op_num_threads = 1
    available = list(_ort.get_available_providers())
    providers = [p for p in ("CPUExecutionProvider",) if p in available] or available
    return _ort.InferenceSession(str(onnx_file), sess_options=opts, providers=providers)


_SUPPORTED_POOLING_MODES = frozenset({"mean", "cls", "last_token"})


class OnnxTextEmbedder:
    """Local ONNX Runtime sentence/document embedder with masked mean/cls/last_token pooling & L2 norm."""

    def __init__(self, model_path: Path, *, max_length: int = 256):
        onnx_file = resolve_onnx_file(model_path)
        if onnx_file is None:
            raise RuntimeError("ONNX model file not found")
        if _np is None:
            raise RuntimeError("numpy is required for ONNX tensor execution")
        model_dir = onnx_file.parent
        self.onnx_file = onnx_file
        self.model_dir = model_dir
        self.quantized = "quant" in onnx_file.name.lower() or "int8" in onnx_file.name.lower()
        self.session = _create_ort_session(onnx_file)
        self.input_names = [inp.name for inp in self.session.get_inputs()]
        self.tokenizer = LightweightTokenizer(model_dir, max_length=max_length)

        meta_path = model_dir / "idm_model_meta.json"
        meta: Dict[str, Any] = {}
        if meta_path.is_file():
            try:
                parsed_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(parsed_meta, dict):
                    meta = parsed_meta
                else:
                    logger.warning("Ignoring non-object idm_model_meta.json in ONNX embedder")
            except Exception as exc:
                logger.warning(
                    "Failed to parse idm_model_meta.json in ONNX embedder (%s)",
                    type(exc).__name__,
                )
                meta = {}
        raw_pooling = meta.get("pooling")
        if raw_pooling is None or (isinstance(raw_pooling, str) and not raw_pooling.strip()):
            self.pooling = "mean"
        else:
            self.pooling = str(raw_pooling).strip().lower()
        if self.pooling not in _SUPPORTED_POOLING_MODES:
            raise ValueError(f"Unsupported ONNX pooling mode: {self.pooling!r}")
        configured_dim = meta.get("embedding_dim")
        self._slice_dim = int(configured_dim) if type(configured_dim) is int and configured_dim > 0 else None

        # Probe output shape once on a single empty sequence to lock exact dimension & model id
        probe = self.encode_batch(["warmup"])
        self.dim = len(probe[0])
        raw_name = str(meta.get("model_name") or model_dir.name or "onnx-embedder").strip()
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "-", raw_name)[:48].strip("-") or "onnx-embedder"
        suffix = "-int8" if self.quantized and not safe_name.endswith("-int8") else ""
        self.model_id = f"onnx:{safe_name}{suffix}:{self.dim}"

    def encode_batch(self, texts: Sequence[str], *, batch_size: int = 32) -> List[List[float]]:
        if self.pooling not in _SUPPORTED_POOLING_MODES:
            raise ValueError(f"Unsupported ONNX pooling mode: {self.pooling!r}")
        if not texts:
            return []
        results: List[List[float]] = []
        step = max(1, int(batch_size))
        for start in range(0, len(texts), step):
            chunk = texts[start : start + step]
            encoded = self.tokenizer.encode_batch(chunk)
            feed = {name: encoded[name] for name in self.input_names if name in encoded}
            outputs = self.session.run(None, feed)
            primary = _np.asarray(outputs[0], dtype=_np.float32)
            if not bool(_np.all(_np.isfinite(primary))):
                raise RuntimeError("Non-finite values in ONNX embedding output")
            if primary.ndim == 3:
                if self.pooling == "cls":
                    pooled = primary[:, 0, :]
                elif self.pooling == "mean":
                    mask = encoded["attention_mask"].astype(_np.float32)[..., None]
                    denom = _np.maximum(mask.sum(axis=1), 1e-9)
                    pooled = (primary * mask).sum(axis=1) / denom
                elif self.pooling == "last_token":
                    mask = _np.asarray(encoded["attention_mask"])
                    if mask.shape != primary.shape[:2]:
                        raise RuntimeError("ONNX attention_mask shape does not match embedding output")
                    active = mask > 0
                    seq_len = primary.shape[1]
                    if seq_len == 0:
                        pooled = _np.zeros((primary.shape[0], primary.shape[2]), dtype=_np.float32)
                    else:
                        positions = _np.arange(seq_len, dtype=_np.int64)[None, :]
                        masked_pos = _np.where(active, positions, -1)
                        last_idx = _np.argmax(masked_pos, axis=1)
                        has_active = _np.any(active, axis=1)
                        batch_idx = _np.arange(primary.shape[0])
                        pooled = primary[batch_idx, last_idx, :]
                        pooled = _np.where(has_active[:, None], pooled, 0.0)
                else:
                    raise ValueError(f"Unsupported ONNX pooling mode: {self.pooling!r}")
            elif primary.ndim == 2:
                pooled = primary
            else:
                raise RuntimeError("Unsupported ONNX embedding output rank")

            if self._slice_dim is not None and pooled.shape[1] > self._slice_dim:
                pooled = pooled[:, : self._slice_dim]
            if not bool(_np.all(_np.isfinite(pooled))):
                raise RuntimeError("Non-finite values in pooled ONNX embedding")

            norms = _np.linalg.norm(pooled, axis=1, keepdims=True)
            safe_norms = _np.where(norms > 1e-12, norms, 1.0)
            normalized = _np.where(norms > 1e-12, pooled / safe_norms, 0.0)
            if not bool(_np.all(_np.isfinite(normalized))):
                raise RuntimeError("Non-finite values in normalized ONNX embedding")
            results.extend(row.tolist() for row in normalized)
        return results


_HF_DEFAULT_LABEL_RE = re.compile(r"^LABEL_\d+$", re.IGNORECASE)
_STRICT_NONNEG_INT_KEY_RE = re.compile(r"^[0-9]+$")


def _is_hf_default_label_map(label_map: Dict[int, str]) -> bool:
    return bool(label_map) and all(_HF_DEFAULT_LABEL_RE.fullmatch(v.strip()) for v in label_map.values())


def _parse_id2label_dict(raw_map: Any, *, source_name: str) -> Optional[Dict[int, str]]:
    if not isinstance(raw_map, dict) or not raw_map:
        return None
    parsed: Dict[int, str] = {}
    for k, v in raw_map.items():
        if isinstance(k, bool):
            logger.warning("Ignoring boolean label id in %s", source_name)
            return None
        if isinstance(k, int):
            idx = k
        elif isinstance(k, str) and _STRICT_NONNEG_INT_KEY_RE.fullmatch(k):
            idx = int(k)
        else:
            logger.warning("Ignoring non-integer label id in %s", source_name)
            return None
        if idx < 0:
            logger.warning("Ignoring negative label id in %s", source_name)
            return None
        if idx in parsed:
            logger.warning("Ignoring duplicate label id in %s", source_name)
            return None
        if not isinstance(v, str) or not v.strip():
            logger.warning("Ignoring empty or non-string label value in %s", source_name)
            return None
        parsed[idx] = v.strip()
    return parsed


class OnnxSequenceClassifier:
    """Local ONNX Runtime multi-class text classifier (categories or sentiment)."""

    def __init__(
        self,
        model_path: Path,
        *,
        default_id2label: Optional[Dict[int, str]] = None,
        max_length: int = 128,
        allow_default_labels: bool = False,
    ):
        onnx_file = resolve_onnx_file(model_path)
        if onnx_file is None:
            raise RuntimeError("ONNX classifier file not found")
        if _np is None:
            raise RuntimeError("numpy is required for ONNX classifier execution")
        model_dir = onnx_file.parent
        self.onnx_file = onnx_file
        self.model_dir = model_dir
        self.quantized = "quant" in onnx_file.name.lower() or "int8" in onnx_file.name.lower()
        self.session = _create_ort_session(onnx_file)
        self.input_names = [inp.name for inp in self.session.get_inputs()]
        self.tokenizer = LightweightTokenizer(model_dir, max_length=max_length)
        self.sep_token: Optional[str] = self.tokenizer.sep_token

        id2label: Dict[int, str] = dict(default_id2label or {})
        has_canonical_fallback = bool(id2label) and not _is_hf_default_label_map(id2label)

        cfg_path = model_dir / "config.json"
        if cfg_path.is_file():
            try:
                raw_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw_cfg, dict):
                    parsed_cfg = _parse_id2label_dict(raw_cfg.get("id2label"), source_name="config.json")
                    if parsed_cfg is not None:
                        if has_canonical_fallback and _is_hf_default_label_map(parsed_cfg):
                            logger.warning(
                                "Ignoring default LABEL_* id2label from config.json; keeping canonical fallback"
                            )
                        else:
                            id2label = parsed_cfg
                            has_canonical_fallback = not _is_hf_default_label_map(id2label)
                else:
                    logger.warning("Ignoring non-object config.json in ONNX classifier")
            except Exception as exc:
                logger.warning(
                    "Failed to parse config.json in ONNX classifier (%s)",
                    type(exc).__name__,
                )

        id2label_path = model_dir / "id2label.json"
        if id2label_path.is_file():
            try:
                raw_id2label = json.loads(id2label_path.read_text(encoding="utf-8"))
                parsed_id2label = _parse_id2label_dict(raw_id2label, source_name="id2label.json")
                if parsed_id2label is not None:
                    if has_canonical_fallback and _is_hf_default_label_map(parsed_id2label):
                        logger.warning(
                            "Ignoring default LABEL_* id2label from id2label.json; keeping canonical fallback"
                        )
                    else:
                        id2label = parsed_id2label
                else:
                    logger.warning("Ignoring invalid id2label.json in ONNX classifier")
            except Exception as exc:
                logger.warning(
                    "Failed to parse id2label.json in ONNX classifier (%s)",
                    type(exc).__name__,
                )
        if not allow_default_labels:
            if not id2label:
                raise RuntimeError("ONNX classifier requires a non-empty id2label mapping")
            if _is_hf_default_label_map(id2label):
                raise RuntimeError("ONNX classifier rejected default HF LABEL_* label map")
        self.id2label = id2label

    def predict_batch(
        self,
        texts: Sequence[str],
        *,
        batch_size: int = 32,
        return_logits: bool = False,
    ) -> Any:
        if not texts:
            return ([], []) if return_logits else []
        out: List[Tuple[str, float, Dict[str, float]]] = []
        raw_logits: List[List[float]] = []
        step = max(1, int(batch_size))
        for start in range(0, len(texts), step):
            chunk = texts[start : start + step]
            encoded = self.tokenizer.encode_batch(chunk)
            feed = {name: encoded[name] for name in self.input_names if name in encoded}
            logits = _np.asarray(self.session.run(None, feed)[0], dtype=_np.float64)
            if logits.ndim != 2 or logits.shape[1] == 0:
                raise RuntimeError("Unsupported ONNX classifier logits shape")
            if self.id2label and (
                len(self.id2label) != logits.shape[1]
                or any(i not in self.id2label for i in range(logits.shape[1]))
            ):
                raise RuntimeError(
                    f"ONNX classifier label map ({len(self.id2label)}) does not match logits width ({logits.shape[1]})"
                )
            if not bool(_np.all(_np.isfinite(logits))):
                raise RuntimeError("Non-finite values in ONNX classifier logits")
            shifted = logits - _np.max(logits, axis=1, keepdims=True)
            exp_scores = _np.exp(shifted)
            probs = exp_scores / _np.maximum(exp_scores.sum(axis=1, keepdims=True), 1e-12)
            if not bool(_np.all(_np.isfinite(probs))):
                raise RuntimeError("Non-finite values in ONNX classifier probabilities")
            for logit_row, row in zip(logits, probs):
                best_idx = int(_np.argmax(row))
                best_conf = float(row[best_idx])
                best_label = self.id2label.get(best_idx, str(best_idx))
                dist = {
                    self.id2label.get(i, str(i)): float(p)
                    for i, p in enumerate(row)
                }
                out.append((best_label, best_conf, dist))
                if return_logits:
                    raw_logits.append([float(x) for x in logit_row.tolist()])
        return (out, raw_logits) if return_logits else out


_CJK_STOP_UNIGRAMS = frozenset("的了在是和与及或着被把让给向从对等个中上下来去到说要会可也就都而及于")
_SHORT_ASCII_CONCEPT_RE = re.compile(r"^[a-z0-9/+-]{1,5}$")
# Linear-time literal-boundary guards preventing false CJK compound collisions
# (e.g. "轻量化" ultralight gear != model quantization; "算法快餐" != LeetCode algorithms;
# "新能源汽车" -> EV dim 53 rather than ecology dim 44).
_CONCEPT_PREFIX_EXCLUSIONS: Dict[Tuple[int, str], Tuple[str, ...]] = {
    (2, "量化"): ("轻",),
    (23, "attention"): ("self-", "multi-head ", "cross-"),
}
_CONCEPT_SUFFIX_EXCLUSIONS: Dict[Tuple[int, str], Tuple[str, ...]] = {
    (11, "算法"): ("快餐", "推荐", "信息流", "瀑布流", "推送", "投喂"),
    (23, "attention"): (" block", " head", " heads", " mechanism", " layer", " mask", " weight", " weights", " score"),
    (44, "新能源"): ("汽车", "车"),
}


def _compile_concept_patterns() -> Tuple[Tuple[int, Pattern[str]], ...]:
    compiled = []
    for dim_idx, keywords in _BILINGUAL_CONCEPTS:
        frags = []
        for kw in keywords:
            esc = re.escape(kw)
            prefix_excl = _CONCEPT_PREFIX_EXCLUSIONS.get((dim_idx, kw))
            suffix_excl = _CONCEPT_SUFFIX_EXCLUSIONS.get((dim_idx, kw))
            if prefix_excl:
                esc = "".join(f"(?<!{re.escape(p)})" for p in prefix_excl) + esc
            if suffix_excl:
                esc = esc + "(?!" + "|".join(re.escape(s) for s in suffix_excl) + ")"
            if _SHORT_ASCII_CONCEPT_RE.fullmatch(kw):
                frags.append(rf"(?<![a-z0-9]){esc}(?![a-z0-9])")
            else:
                frags.append(esc)
        compiled.append((dim_idx, re.compile("|".join(frags))))
    return tuple(compiled)


_COMPILED_CONCEPT_PATTERNS = _compile_concept_patterns()


def compute_concept_embedding(text: str) -> List[float]:
    """Zero-dependency 256-d Pythagorean subspace (0.72 concept + ~0.694 lexical) projection."""
    vec = [0.0] * DEFAULT_CONCEPT_EMBEDDING_DIM
    if not text:
        return vec
    lowered = text[:_CONCEPT_EMBED_MAX_CHARS].lower()

    # 1. Cross-lingual semantic concept subspace (dims 0..63), boundary-safe & L2-normalized
    concept_vec = [0.0] * CONCEPT_DIMS
    for dim_idx, pattern in _COMPILED_CONCEPT_PATTERNS:
        matches = pattern.findall(lowered)
        if matches:
            unique_hits = len(set(matches))
            concept_vec[dim_idx] = 1.0 + 0.45 * math.log1p(unique_hits - 1)
    concept_norm = math.sqrt(math.fsum(v * v for v in concept_vec))

    # 2. Multi-granularity lexical signed random projection subspace (dims 64..255)
    lex_vec = [0.0] * LEXICAL_DIMS
    feature_counts: Counter[str] = Counter()
    for m in _ASCII_TOKEN_RE.finditer(lowered):
        tok = m.group(0)
        feature_counts[f"w:{tok}"] += 2
        if len(tok) >= 4:
            feature_counts[f"p:{tok[:4]}"] += 1
        if len(tok) >= 5:
            for i in range(0, min(len(tok) - 2, 12)):
                feature_counts[f"g:{tok[i : i + 3]}"] += 1

    for m in _CJK_SEQ_RE.finditer(lowered):
        run = m.group(0)
        for ch in run:
            if ch not in _CJK_STOP_UNIGRAMS:
                feature_counts[f"u:{ch}"] += 1
        for i in range(len(run) - 1):
            feature_counts[f"b:{run[i : i + 2]}"] += 3
        for i in range(len(run) - 2):
            feature_counts[f"t:{run[i : i + 3]}"] += 2

    for feat, count in feature_counts.items():
        weight = 1.0 + math.log(count)
        if feat.startswith(("w:", "b:")):
            weight *= 1.15
        elif feat.startswith("u:"):
            weight *= 0.35
        h = int.from_bytes(
            hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest(),
            "little",
        )
        slot = h % LEXICAL_DIMS
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        lex_vec[slot] += sign * weight
    lex_norm = math.sqrt(math.fsum(v * v for v in lex_vec))

    if not math.isfinite(concept_norm) or not math.isfinite(lex_norm):
        return vec
    if concept_norm <= 1e-12 and lex_norm <= 1e-12:
        return vec
    if concept_norm > 1e-12 and lex_norm > 1e-12:
        c_scale = _CONCEPT_SUBSPACE_WEIGHT / concept_norm
        l_scale = _LEXICAL_SUBSPACE_WEIGHT / lex_norm
    elif concept_norm > 1e-12:
        c_scale, l_scale = 1.0 / concept_norm, 0.0
    else:
        c_scale, l_scale = 0.0, 1.0 / lex_norm

    for i in range(CONCEPT_DIMS):
        vec[i] = concept_vec[i] * c_scale
    for j in range(LEXICAL_DIMS):
        vec[CONCEPT_DIMS + j] = lex_vec[j] * l_scale
    return vec


_CACHED_ONNX_EMBEDDER_KEY: Optional[str] = None
_CACHED_ONNX_EMBEDDER: Optional[OnnxTextEmbedder] = None


def _is_memory_db(db_path: Optional[Path | str]) -> bool:
    if db_path is None:
        return False
    raw = str(db_path).strip()
    return not raw or raw == ":memory:" or raw.startswith("file::memory:")


def _resolve_default_app_data_dir() -> Path:
    try:
        from .db import default_app_data_dir
        return default_app_data_dir()
    except ImportError:
        try:
            from src.hyh.db import default_app_data_dir
            return default_app_data_dir()
        except ImportError:
            import sys as _sys

            if os.name == "nt":
                configured = (os.environ.get("LOCALAPPDATA") or "").strip()
                base = Path(configured) if configured else Path.home() / ".local" / "share"
                return base / "InformationDietManager"
            if _sys.platform == "darwin":
                return Path.home() / "Library" / "Application Support" / "InformationDietManager"
            raw_xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
            if raw_xdg and Path(raw_xdg).is_absolute():
                return Path(raw_xdg) / "InformationDietManager"
            return Path.home() / ".local" / "share" / "InformationDietManager"


def _default_models_root(db_path: Optional[Path] = None) -> Path:
    if db_path is not None and not _is_memory_db(db_path):
        return Path(db_path).parent / "models"
    return _resolve_default_app_data_dir() / "models"


def configured_embedding_onnx_path(db_path: Optional[Path] = None) -> Optional[Path]:
    raw = (os.environ.get("IDM_EMBEDDING_MODEL_PATH") or "").strip()
    if raw:
        return Path(raw).expanduser()
    default_root = _default_models_root(db_path)
    if is_symlink_or_reparse_point(default_root):
        return None
    default_dir = default_root / "embedding"
    if resolve_onnx_file(default_dir) is not None:
        return default_dir
    return None


def _onnx_model_fingerprint(onnx_file: Path, *, include_pooling: bool = False) -> str:
    st = onnx_file.stat()
    parts = [f"{onnx_file.name}:{st.st_size}:{st.st_mtime_ns}"]
    ext_data = Path(f"{onnx_file}.data")
    if ext_data.is_file():
        dst = ext_data.stat()
        parts.append(f"{ext_data.name}:{dst.st_size}:{dst.st_mtime_ns}")
    model_dir = onnx_file.parent
    pooling = "mean"
    meta_path = model_dir / "idm_model_meta.json"
    if meta_path.is_file():
        mst = meta_path.stat()
        parts.append(f"idm_model_meta.json:{mst.st_size}:{mst.st_mtime_ns}")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta, dict) and meta.get("pooling"):
                pooling = str(meta["pooling"]).strip().lower()
        except Exception as exc:
            logger.warning(
                "Failed to parse idm_model_meta.json while fingerprinting ONNX model (%s)",
                type(exc).__name__,
            )
    if include_pooling:
        parts.append(f"pooling={pooling}")
    for fname in ("config.json", "id2label.json", "tokenizer.json", "tokenizer_config.json", "vocab.txt"):
        fp = model_dir / fname
        if fp.is_file():
            fst = fp.stat()
            parts.append(f"{fname}:{fst.st_size}:{fst.st_mtime_ns}")
    return "|".join(parts)


def get_active_onnx_embedder(db_path: Optional[Path] = None) -> Optional[OnnxTextEmbedder]:
    """Load or reuse configured ONNX embedder; raise if explicitly configured path is broken."""
    global _CACHED_ONNX_EMBEDDER_KEY, _CACHED_ONNX_EMBEDDER
    explicit = (os.environ.get("IDM_EMBEDDING_MODEL_PATH") or "").strip()
    target = configured_embedding_onnx_path(db_path)
    if target is None:
        with _MODEL_LOCK:
            _CACHED_ONNX_EMBEDDER_KEY = None
            _CACHED_ONNX_EMBEDDER = None
        return None
    resolved_file = resolve_onnx_file(target)
    if resolved_file is None:
        with _MODEL_LOCK:
            _CACHED_ONNX_EMBEDDER_KEY = None
            _CACHED_ONNX_EMBEDDER = None
        if explicit:
            raise RuntimeError("Configured ONNX embedding model could not be loaded")
        return None
    if _ort is None or _np is None:
        with _MODEL_LOCK:
            _CACHED_ONNX_EMBEDDER_KEY = None
            _CACHED_ONNX_EMBEDDER = None
        if explicit:
            raise RuntimeError("onnxruntime and numpy are required for configured ONNX embedding model")
        return None

    try:
        cache_key = f"{resolved_file.resolve()}:{_onnx_model_fingerprint(resolved_file, include_pooling=True)}"
        with _MODEL_LOCK:
            if _CACHED_ONNX_EMBEDDER_KEY == cache_key and _CACHED_ONNX_EMBEDDER is not None:
                return _CACHED_ONNX_EMBEDDER
            embedder = OnnxTextEmbedder(target)
            _CACHED_ONNX_EMBEDDER_KEY = cache_key
            _CACHED_ONNX_EMBEDDER = embedder
            return embedder
    except (RuntimeError, OSError, ValueError) as exc:
        with _MODEL_LOCK:
            _CACHED_ONNX_EMBEDDER_KEY = None
            _CACHED_ONNX_EMBEDDER = None
        if explicit:
            raise
        logger.warning(
            "Default embedding ONNX model failed to load (%s); falling back to hybrid-concept-v2",
            type(exc).__name__,
        )
        return None


def active_embedding_spec(db_path: Optional[Path] = None) -> Tuple[str, int, str]:
    """Return ``(model_id, dim, backend_tier)`` for the currently active embedder."""
    embedder = get_active_onnx_embedder(db_path)
    if embedder is not None:
        return (embedder.model_id, embedder.dim, "onnxruntime")
    return (DEFAULT_CONCEPT_EMBEDDING_MODEL, DEFAULT_CONCEPT_EMBEDDING_DIM, "hybrid-concept")


def embed_texts(
    texts: Sequence[str], *, db_path: Optional[Path] = None
) -> Tuple[List[List[float]], str, int]:
    """Batch-encode normalized texts with the active embedder."""
    embedder = get_active_onnx_embedder(db_path)
    if embedder is not None:
        return (embedder.encode_batch(texts), embedder.model_id, embedder.dim)
    return (
        [compute_concept_embedding(t) for t in texts],
        DEFAULT_CONCEPT_EMBEDDING_MODEL,
        DEFAULT_CONCEPT_EMBEDDING_DIM,
    )


def active_onnx_analysis_signature(db_path: Optional[Path] = None) -> Optional[Dict[str, str]]:
    """Return file-stat fingerprint of active ONNX models, or None when none are mounted."""
    if _ort is None or _np is None:
        return None
    default_root = _default_models_root(db_path)
    default_root_safe = not is_symlink_or_reparse_point(default_root)
    sig: Dict[str, str] = {}
    for slot, env_var in (
        ("embedding", "IDM_EMBEDDING_MODEL_PATH"),
        ("classifier", "IDM_CLASSIFIER_MODEL_PATH"),
        ("sentiment", "IDM_SENTIMENT_MODEL_PATH"),
    ):
        raw = (os.environ.get(env_var) or "").strip()
        if raw:
            cand = Path(raw).expanduser()
        elif default_root_safe:
            cand = default_root / slot
        else:
            continue
        onnx_f = resolve_onnx_file(cand)
        if onnx_f is not None:
            sig[slot] = _onnx_model_fingerprint(onnx_f, include_pooling=(slot == "embedding"))
    return sig or None


def get_inference_status(conn: Any, db_path: Path) -> Dict[str, Any]:
    """Summarize local inference capabilities and embedding index freshness without leaking paths."""
    onnx_available = _ort is not None and _np is not None
    ort_providers = list(_ort.get_available_providers()) if _ort is not None else []
    embedding_config_error = False
    try:
        model_id, dim, embed_tier = active_embedding_spec(db_path)
    except (RuntimeError, OSError, ValueError) as exc:
        logger.warning(
            "Active embedding configuration could not be loaded (%s); reporting safe fallback",
            type(exc).__name__,
        )
        model_id, dim, embed_tier = (
            DEFAULT_CONCEPT_EMBEDDING_MODEL,
            DEFAULT_CONCEPT_EMBEDDING_DIM,
            "hybrid-concept",
        )
        embedding_config_error = True

    default_root = _default_models_root(db_path)
    default_root_safe = not is_symlink_or_reparse_point(default_root)
    cls_env = (os.environ.get("IDM_CLASSIFIER_MODEL_PATH") or "").strip()
    cls_default = default_root / "classifier"
    if cls_env:
        cls_cand = Path(cls_env).expanduser()
        cls_onnx = cls_cand if resolve_onnx_file(cls_cand) is not None else None
        cls_config_error = cls_onnx is None or not onnx_available
    else:
        cls_onnx = cls_default if (default_root_safe and resolve_onnx_file(cls_default) is not None) else None
        cls_config_error = False

    sent_env = (os.environ.get("IDM_SENTIMENT_MODEL_PATH") or "").strip()
    sent_default = default_root / "sentiment"
    if sent_env:
        sent_cand = Path(sent_env).expanduser()
        sent_onnx = sent_cand if resolve_onnx_file(sent_cand) is not None else None
        sent_config_error = sent_onnx is None or not onnx_available
    else:
        sent_onnx = sent_default if (default_root_safe and resolve_onnx_file(sent_default) is not None) else None
        sent_config_error = False

    total_items = int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])
    active_embeddings = int(
        conn.execute(
            "SELECT COUNT(*) FROM embeddings WHERE model = ? AND dim = ? AND vector IS NOT NULL",
            (model_id, dim),
        ).fetchone()[0]
    )
    stale_or_missing = max(0, total_items - active_embeddings)

    return {
        "onnxruntime_installed": onnx_available,
        "onnx_providers": ort_providers,
        "fast_tokenizer_installed": _FastTokenizer is not None,
        "embedding": {
            "backend": embed_tier,
            "model": model_id,
            "dim": dim,
            "embedding_config_error": embedding_config_error,
            "total_items": total_items,
            "indexed_active_model": active_embeddings,
            "needs_reindex": stale_or_missing,
        },
        "analysis": {
            "classifier_backend": "onnxruntime" if (onnx_available and cls_onnx is not None) else "rule-hybrid",
            "classifier_config_error": cls_config_error,
            "sentiment_backend": "onnxruntime" if (onnx_available and sent_onnx is not None) else "lexicon-hybrid",
            "sentiment_config_error": sent_config_error,
            "experimental": True,
        },
    }
