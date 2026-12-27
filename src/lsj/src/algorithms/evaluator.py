# -*- coding: utf-8 -*-
"""
信息摄取质量评估模块。

职责：
    整合分类、情感与相似度分析结果，对用户的信息摄取结构、情绪暴露、内容质量和时间分配进行综合评估。

输出能力：
    - 识别信息茧房、情绪负荷偏高、结构偏重单一类别、浏览节奏失衡等实验性提示；
    - 生成结构化参考指标、提示信息与均衡摄入建议；
    - 支持 JSON / Markdown / HTML 报告导出。
"""
import errno
import hashlib
import json
import math
import os
import secrets
from html import escape
from pathlib import Path
from dataclasses import dataclass, field, fields, is_dataclass
from typing import List, Dict, Optional, Any, Tuple
from enum import Enum
from datetime import datetime

import pandas as pd
import numpy as np

from utils.logger import setup_logger

# 导入已完成的分析模块，作为评估器的底层能力组件
from sentiment import SentimentAnalyzer
from classifier import ContentClassifier
from similarity import SimilarityAnalyzer
from markdown_builder import ReportMarkdownGenerator

logger = setup_logger(__name__, "../../logs/evaluator.log")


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


def _atomic_write_private_text(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via a private (0o600) temp file + fsync + fsync_directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    tmp_path: Optional[Path] = None
    fd: Optional[int] = None
    try:
        for _ in range(32):
            candidate = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
            try:
                fd = os.open(candidate, flags, 0o600)
                tmp_path = candidate
                break
            except FileExistsError:
                continue
        if fd is None or tmp_path is None:
            raise RuntimeError(f"Failed to allocate temp file for {path.name}")
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            fd = None
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
        _fsync_directory(path.parent)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _coerce_numeric_series_no_bool(series: pd.Series) -> pd.Series:
    """Coerce a Series to finite-checked numeric float, rejecting booleans as NaN."""
    if pd.api.types.is_bool_dtype(series):
        return pd.Series(np.nan, index=series.index, dtype=float)
    cleaned = series.map(lambda v: np.nan if isinstance(v, (bool, np.bool_)) else v)
    return pd.to_numeric(cleaned, errors="coerce")


def _strict_true_mask(series: pd.Series) -> pd.Series:
    """Return a boolean mask that is True only for strict boolean True entries."""
    return pd.Series(
        [pd.api.types.is_bool(v) and bool(v) for v in series.tolist()],
        index=series.index,
        dtype=bool,
    )


def _safe_identifier_reference(value: Any) -> str:
    """Return a bounded pseudonymous reference without persisting the input."""
    try:
        raw = str(value).encode("utf-8", "replace")
    except Exception:
        return "<redacted>"
    digest = hashlib.sha256(raw).hexdigest()[:16]
    return f"<redacted sha256={digest}>"


def _json_safe(value: Any) -> Any:
    """Convert report values to strict-JSON-compatible primitives."""
    if isinstance(value, (float, np.floating)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None

    if isinstance(value, np.integer):
        return int(value)

    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]

    # Keep this generic for scalar values supplied by pandas or another
    # optional numeric backend without importing that backend in callers.
    item = getattr(value, "item", None)
    if callable(item):
        try:
            converted = item()
        except (TypeError, ValueError):
            converted = value
        if converted is not value:
            return _json_safe(converted)

    return value


# ========= 枚举类定义 =========
class HealthLevel(Enum):
    """综合健康等级枚举。"""
    EXCELLENT = "优秀"      # 90-100分
    GOOD = "良好"           # 75-89分
    FAIR = "一般"           # 60-74分
    WARNING = "警告"        # 40-59分
    CRITICAL = "危险"       # 0-39分


class RiskType(Enum):
    """风险/失衡提示类型（实验性）"""
    ECHO_CHAMBER = "信息茧房"
    TOXIC_CONTENT = "高刺激/高负面负荷"
    TIME_WASTE = "浏览节奏失衡"
    EMOTION_POLLUTION = "情绪负荷偏高"
    CONTENT_MONOTONY = "内容单一"
    EXCESSIVE_ENTERTAINMENT = "结构偏重休闲"


class Priority(Enum):
    """优先级"""
    URGENT = "紧急"
    IMPORTANT = "重要"
    NORMAL = "一般"


class Difficulty(Enum):
    """实施难度"""
    EASY = "容易"
    MEDIUM = "中等"
    HARD = "困难"


# ==================== 核心指标数据类 ====================

@dataclass
class DiversityMetrics:
    """多样性维度指标"""
    # 类别多样性
    category_diversity_score: float  # 0-1
    category_count: int
    category_entropy: float  # 香农熵
    dominant_category: str
    dominant_category_ratio: float

    # 内容多样性（无有效相似度时为 None，不伪造默认值）
    content_diversity_score: Optional[float]  # 0-1
    avg_similarity: Optional[float]
    duplicate_ratio: Optional[float]
    cluster_count: Optional[int]

    # 原始数据（用于详细分析）
    category_distribution: Dict[str, int] = field(default_factory=dict)
    similarity_distribution: List[float] = field(default_factory=list)


@dataclass
class SentimentHealthMetrics:
    """情感健康维度指标"""
    # 情感健康分数
    sentiment_health_score: float  # 0-1

    # 情感分布
    positive_ratio: float
    negative_ratio: float
    neutral_ratio: float

    # 情感极性统计
    polarity_mean: float
    polarity_std: float
    extreme_emotion_count: int

    # 情绪分布（如果有）
    emotion_distribution: Optional[Dict[str, int]] = None
    emotion_stability: Optional[float] = None

    # 原始数据
    sentiment_distribution: Dict[str, int] = field(default_factory=dict)
    polarity_values: List[float] = field(default_factory=list)


@dataclass
class ContentQualityMetrics:
    """内容质量维度指标"""
    # 质量分数
    content_quality_score: float  # 0-1
    weighted_quality_score: float  # 加权分数

    # 类别占比
    learning_ratio: float
    news_ratio: float
    tools_ratio: float
    entertainment_ratio: float
    social_ratio: float
    shopping_ratio: float
    other_ratio: float

    # 原始数据
    category_time_distribution: Dict[str, float] = field(default_factory=dict)
    category_weights: Dict[str, float] = field(default_factory=dict)


@dataclass
class TimeAllocationMetrics:
    """时间分配维度指标"""
    # 时间分配合理性（缺少时间戳时为 None，不伪造默认值）
    time_allocation_score: Optional[float]  # 0-1

    # 时段利用率（09:00-18:00 无访问记录时为 None，不伪造 0.5）
    peak_hour_efficiency: Optional[float]
    off_hour_waste_ratio: Optional[float]

    # 碎片化程度（样本不足 2 条时为 None，不伪造默认值）
    fragmentation_score: Optional[float]  # 0-1，越高越碎片化
    avg_session_duration: Optional[float]  # 平均会话时长（分钟）

    # 时间浪费
    low_efficiency_duration: Optional[float]  # 小时
    late_night_entertainment_duration: Optional[float]  # 小时

    # 时间占比
    category_time_ratios: Dict[str, float] = field(default_factory=dict)

    # 原始数据
    hourly_distribution: Dict[int, int] = field(default_factory=dict)  # 24小时分布
    weekday_distribution: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，并将小时分布键转为字符串以符合严格 JSON 约束。"""
        return {
            "time_allocation_score": self.time_allocation_score,
            "peak_hour_efficiency": self.peak_hour_efficiency,
            "off_hour_waste_ratio": self.off_hour_waste_ratio,
            "fragmentation_score": self.fragmentation_score,
            "avg_session_duration": self.avg_session_duration,
            "low_efficiency_duration": self.low_efficiency_duration,
            "late_night_entertainment_duration": self.late_night_entertainment_duration,
            "category_time_ratios": {
                str(k): float(v) for k, v in self.category_time_ratios.items()
            },
            "hourly_distribution": {
                str(k): int(v) for k, v in self.hourly_distribution.items()
            },
            "weekday_distribution": {
                str(k): int(v) for k, v in self.weekday_distribution.items()
            },
        }


@dataclass
class EvaluationMetrics:
    """综合评估指标"""
    # 各维度指标
    diversity: DiversityMetrics
    sentiment_health: SentimentHealthMetrics
    content_quality: ContentQualityMetrics
    time_allocation: TimeAllocationMetrics

    # 综合得分
    overall_score: float  # 0-100

    # 权重配置
    dimension_weights: Dict[str, float] = field(default_factory=lambda: {
        'diversity': 0.25,
        'sentiment_health': 0.25,
        'content_quality': 0.30,
        'time_allocation': 0.20
    })


# 默认阈值与权重
DEFAULT_THRESHOLDS: Dict[str, float] = {
    "echo_chamber_similarity": 0.75,
    "dominant_category_ratio": 0.60,
    "negative_ratio_warning": 0.40,
    # 仅用于观察单类占比是否过于集中（实验性参考），不代表娱乐类别本身价值较低。
    "entertainment_ratio_warning": 0.50,
    "time_waste_off_hour_warning": 0.35,
    "time_waste_off_hour_important": 0.50,
    "time_waste_off_hour_urgent": 0.65,
    "time_waste_fragment_warning": 0.70,
    "time_waste_fragment_important": 0.85,
    "time_waste_late_night_warning_hours": 1.0,
    "time_waste_late_night_important_hours": 2.0,
    "time_waste_late_night_urgent_hours": 3.0,
}

DEFAULT_WEIGHTS: Dict[str, float] = {
    "diversity": 0.25,
    "sentiment_health": 0.25,
    "content_quality": 0.30,
    "time_allocation": 0.20,
}


@dataclass
class EvaluatorConfig:
    """评估器配置（统一管理阈值与权重）。"""
    min_records: int = 5
    thresholds: Dict[str, float] = field(default_factory=lambda: DEFAULT_THRESHOLDS.copy())
    weights: Dict[str, float] = field(default_factory=lambda: DEFAULT_WEIGHTS.copy())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "min_records": int(self.min_records),
            "thresholds": {str(k): float(v) for k, v in self.thresholds.items()},
            "weights": {str(k): float(v) for k, v in self.weights.items()},
        }


# ==================== 风险警报数据类 ====================

@dataclass
class Evidence:
    """证据数据"""
    key_statistics: Dict[str, Any] = field(default_factory=dict)  # 关键统计数字
    problem_examples: List[str] = field(default_factory=list)  # 问题内容示例
    time_distribution: Optional[Dict[str, Any]] = None  # 时间分布
    benchmark_comparison: Optional[Dict[str, float]] = None  # 与基准对比


@dataclass
class RiskAlert:
    """风险警报"""
    # 基本信息
    risk_type: RiskType
    severity: int  # 1-5

    # 描述
    brief_description: str  # 一句话简述
    detailed_description: str  # 详细说明

    # 证据
    evidence: Evidence

    # 影响分析
    impact_analysis: str
    potential_consequences: List[str] = field(default_factory=list)

    # 改进建议
    suggestions: List[str] = field(default_factory=list)
    priority: Priority = Priority.NORMAL


# ==================== 详细分析数据类 ====================

@dataclass
class CategoryAnalysis:
    """类别分析"""
    # 分布统计
    distribution_table: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # 格式: {category: {count: int, ratio: float, duration: float}}

    # 时间序列
    time_series: Dict[str, List[Tuple[datetime, int]]] = field(default_factory=dict)
    # 格式: {category: [(timestamp, count), ...]}

    # 转换矩阵
    transition_matrix: Dict[str, Dict[str, float]] = field(default_factory=dict)
    # 格式: {from_category: {to_category: probability}}


@dataclass
class SentimentAnalysis:
    """情感分析"""
    # 分布数据（饼图）
    sentiment_pie_data: Dict[str, float] = field(default_factory=dict)

    # 时间序列
    sentiment_time_series: List[Tuple[datetime, str, float]] = field(default_factory=list)
    # 格式: [(timestamp, sentiment, polarity), ...]

    # 交叉分析
    sentiment_by_category: Dict[str, Dict[str, float]] = field(default_factory=dict)
    # 格式: {category: {sentiment: ratio}}

    # Top内容
    top_positive_content: List[Dict[str, Any]] = field(default_factory=list)
    top_negative_content: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class SimilarityAnalysis:
    """相似度分析"""
    # 分布数据（直方图）
    similarity_histogram: Dict[str, int] = field(default_factory=dict)
    # 格式: {bin_range: count}

    # 高相似度对
    high_similarity_pairs: List[Tuple[int, int, float]] = field(default_factory=list)
    # 格式: [(idx1, idx2, similarity), ...]

    # 聚类结果
    cluster_labels: List[int] = field(default_factory=list)
    cluster_centers: Optional[List[str]] = None  # 每个簇的代表性文本


@dataclass
class TimePatternAnalysis:
    """时间模式分析"""
    # 24小时热力图
    hourly_heatmap: Dict[int, Dict[str, int]] = field(default_factory=dict)
    # 格式: {hour: {category: count}}

    # 工作日vs周末
    weekday_vs_weekend: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # 高峰时段
    peak_hours: List[int] = field(default_factory=list)
    peak_categories: Dict[int, str] = field(default_factory=dict)

    # 浏览时长分布
    duration_distribution: Dict[str, int] = field(default_factory=dict)


@dataclass
class AnomalyDetection:
    """异常检测"""
    # 异常行为列表
    anomalies: List[Dict[str, Any]] = field(default_factory=list)
    # 格式: [{timestamp, type, description, severity}, ...]

    # 突变点
    change_points: List[Tuple[datetime, str, float]] = field(default_factory=list)
    # 格式: [(timestamp, metric_name, change_magnitude), ...]

    # 周期性模式
    periodic_patterns: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DetailedAnalysis:
    """详细分析"""
    category_analysis: CategoryAnalysis
    sentiment_analysis: SentimentAnalysis
    similarity_analysis: SimilarityAnalysis
    time_pattern_analysis: TimePatternAnalysis
    anomaly_detection: AnomalyDetection


# ==================== 改进建议数据类 ====================

@dataclass
class ActionableRecommendation:
    """可操作建议"""
    action: str  # 具体行动
    reason: str  # 预期效果
    difficulty: Difficulty
    expected_improvement: float  # 预期改善幅度（0-1）


@dataclass
class CategoryBalanceRecommendations:
    """类别平衡建议"""
    categories_to_increase: List[str] = field(default_factory=list)
    categories_to_decrease: List[str] = field(default_factory=list)
    specific_content_suggestions: List[str] = field(default_factory=list)
    actions: List[ActionableRecommendation] = field(default_factory=list)


@dataclass
class TimeManagementRecommendations:
    """时间管理建议"""
    time_slot_adjustments: List[str] = field(default_factory=list)
    fragmentation_reduction: List[str] = field(default_factory=list)
    time_limits: Dict[str, float] = field(default_factory=dict)  # {category: hours}
    actions: List[ActionableRecommendation] = field(default_factory=list)


@dataclass
class EmotionRegulationRecommendations:
    """情感调节建议"""
    reduce_negative_content: List[str] = field(default_factory=list)
    increase_positive_content: List[str] = field(default_factory=list)
    emotion_buffer_strategies: List[str] = field(default_factory=list)
    actions: List[ActionableRecommendation] = field(default_factory=list)


@dataclass
class ContentQualityRecommendations:
    """内容质量提升建议"""
    increase_learning_content: List[str] = field(default_factory=list)
    optimize_information_sources: List[str] = field(default_factory=list)
    deep_reading_suggestions: List[str] = field(default_factory=list)
    actions: List[ActionableRecommendation] = field(default_factory=list)


@dataclass
class Recommendations:
    """改进建议"""
    # 按优先级分组
    urgent_recommendations: List[ActionableRecommendation] = field(default_factory=list)
    important_recommendations: List[ActionableRecommendation] = field(default_factory=list)
    normal_recommendations: List[ActionableRecommendation] = field(default_factory=list)

    # 分类建议
    category_balance: CategoryBalanceRecommendations = field(default_factory=CategoryBalanceRecommendations)
    time_management: TimeManagementRecommendations = field(default_factory=TimeManagementRecommendations)
    emotion_regulation: EmotionRegulationRecommendations = field(default_factory=EmotionRegulationRecommendations)
    content_quality: ContentQualityRecommendations = field(default_factory=ContentQualityRecommendations)


# ==================== 趋势分析数据类 ====================

@dataclass
class HistoricalComparison:
    """历史对比"""
    comparison_period: str  # "上周" / "上月"
    metric_changes: Dict[str, float] = field(default_factory=dict)  # {metric: change_rate}
    improvement_trends: List[str] = field(default_factory=list)
    deterioration_trends: List[str] = field(default_factory=list)


@dataclass
class PredictiveInsights:
    """预测性提示"""
    risk_predictions: List[str] = field(default_factory=list)
    potential_issues: List[str] = field(default_factory=list)
    preventive_suggestions: List[str] = field(default_factory=list)


@dataclass
class Milestones:
    """里程碑记录"""
    best_performance_date: Optional[datetime] = None
    best_performance_score: Optional[float] = None
    worst_performance_date: Optional[datetime] = None
    worst_performance_score: Optional[float] = None
    turning_points: List[Tuple[datetime, str]] = field(default_factory=list)
    # 格式: [(timestamp, description), ...]


@dataclass
class TrendAnalysis:
    """趋势分析"""
    historical_comparison: HistoricalComparison
    predictive_insights: PredictiveInsights
    milestones: Milestones


# ==================== 顶层报告结构 ====================

@dataclass
class ReportMetadata:
    """报告元信息"""
    # 时间范围
    start_date: datetime
    end_date: datetime

    # 数据统计
    total_records: int
    valid_records: int
    time_span_days: int

    # 生成信息
    generated_at: datetime
    evaluator_version: str
    config_info: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HealthStatus:
    """健康状态"""
    level: HealthLevel
    score: float  # 0-100
    justification: str  # 判定依据


@dataclass
class EvaluationReport:
    """完整评估报告"""
    # 元信息
    metadata: ReportMetadata

    # 健康状态
    health_status: HealthStatus

    # 核心指标
    metrics: EvaluationMetrics

    # 风险警报
    risk_alerts: List[RiskAlert] = field(default_factory=list)

    # 详细分析
    detailed_analysis: Optional[DetailedAnalysis] = None

    # 改进建议
    recommendations: Recommendations = field(default_factory=Recommendations)

    # 趋势信息（可选）
    trend_analysis: Optional[TrendAnalysis] = None

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典（用于JSON序列化）"""
        def dataclass_to_dict(obj: Any) -> Any:
            if obj is None:
                return None

            if is_dataclass(obj):
                result = {}
                for field_def in fields(obj):
                    value = getattr(obj, field_def.name)
                    result[field_def.name] = dataclass_to_dict(value)
                return result

            # 处理枚举
            if isinstance(obj, Enum):
                return obj.value

            # 处理 datetime
            if isinstance(obj, datetime):
                return obj.isoformat()

            # 处理 numpy 标量
            if isinstance(obj, np.bool_):
                return bool(obj)
            if isinstance(obj, np.integer):
                return int(obj)
            if isinstance(obj, np.floating):
                return float(obj)

            # 处理列表
            if isinstance(obj, list):
                return [dataclass_to_dict(item) for item in obj]

            # 处理元组
            if isinstance(obj, tuple):
                return tuple(dataclass_to_dict(item) for item in obj)

            # 处理字典（JSON 键必须为字符串，兼容严格 JSON 校验）
            if isinstance(obj, dict):
                return {str(key): dataclass_to_dict(value) for key, value in obj.items()}

            return obj

        return dataclass_to_dict(self)

    def to_json(self, filepath: str, indent: int = 2) -> None:
        """导出为JSON"""
        # Serialize before opening the destination so invalid values cannot
        # leave a partially written report behind.
        content = json.dumps(
            _json_safe(self.to_dict()),
            ensure_ascii=False,
            indent=indent,
            allow_nan=False,
        )
        _atomic_write_private_text(Path(filepath), content)

        logger.info(f"报告导出到: {filepath}")

    def to_markdown(self, filepath: str, detailed: bool = True) -> None:
        """导出为Markdown"""
        generator = ReportMarkdownGenerator()

        generator.save(self, filepath=filepath, detailed=detailed)

        logger.info(f"Markdown 报告已保存到: {filepath}")

    def get_summary(self) -> str:
        """获取文字摘要"""
        # ===== 1. 基础信息 =====
        total = self.metadata.total_records or 0  # 总记录数
        valid = self.metadata.valid_records or 0  # 有效记录数
        valid_rate = (valid / total * 100) if total > 0 else 0.0  # 防止除零
        # ===== 2. 四个维度分数 =====
        dimension_scores: Dict[str, float] = {
            "多样性": self.metrics.diversity.category_diversity_score * 100,
            "情感健康": self.metrics.sentiment_health.sentiment_health_score * 100,
            "内容质量": self.metrics.content_quality.content_quality_score * 100,
        }
        if self.metrics.time_allocation.time_allocation_score is not None:
            dimension_scores["时间分配"] = self.metrics.time_allocation.time_allocation_score * 100
        # 取最好和最弱维度
        best_dim = max(dimension_scores, key=dimension_scores.get)
        worst_dim = min(dimension_scores, key=dimension_scores.get)
        # ===== 3. 风险统计 =====
        risk_total = len(self.risk_alerts) if self.risk_alerts else 0
        risk_critical = len([r for r in self.risk_alerts if r.severity >= 4]) if self.risk_alerts else 0
        # ===== 4. 建议统计 =====
        urgent_count = len(self.recommendations.urgent_recommendations) if self.recommendations else 0
        important_count = len(self.recommendations.important_recommendations) if self.recommendations else 0
        normal_count = len(self.recommendations.normal_recommendations) if self.recommendations else 0
        # ===== 5. 组装摘要文本 =====
        lines = [
            "信息摄取质量评估摘要",
            f"- 时间范围: {self.metadata.start_date.strftime('%Y-%m-%d')} ~ {self.metadata.end_date.strftime('%Y-%m-%d')}（{self.metadata.time_span_days} 天）",
            f"- 数据情况: 总记录 {total} 条，有效 {valid} 条（有效率 {valid_rate:.1f}%）",
            f"- 综合结果: {self.health_status.level.value}（{self.health_status.score:.1f}/100）",
            f"- 最佳维度: {best_dim}（{dimension_scores[best_dim]:.1f}/100）",
            f"- 薄弱维度: {worst_dim}（{dimension_scores[worst_dim]:.1f}/100）",
            f"- 风险情况: 共 {risk_total} 项，其中严重风险 {risk_critical} 项",
            f"- 改进建议: 紧急 {urgent_count} 条 / 重要 {important_count} 条 / 一般 {normal_count} 条",
            f"- 判定依据: {self.health_status.justification}",
        ]
        return "\n".join(lines)


# ========= 主评估器类 =========
class InformationQualityEvaluator:
    """
    信息摄取质量评估主入口。

    设计思路：
        1. 对输入数据做字段规范化与有效性校验；
        2. 计算多样性、情感健康、内容质量、时间分配四大维度；
        3. 基于指标识别潜在风险并生成建议；
        4. 输出结构化报告，供可视化或导出模块使用。
    """

    def __init__(
        self,
        sentiment_analyzer: Optional[SentimentAnalyzer] = None,
        content_classifier: Optional[ContentClassifier] = None,
        similarity_analyzer: Optional[SimilarityAnalyzer] = None,
        config: Optional[Any] = None
    ):
        """
        初始化评估器

        参数:
            sentiment_analyzer: 情感分析器实例
            content_classifier: 内容分类器实例
            similarity_analyzer: 相似度分析器实例
            config: 自定义配置（阈值、权重等）
        """
        # 初始化三个分析器
        self.sentiment = sentiment_analyzer if sentiment_analyzer else SentimentAnalyzer()
        self.content = content_classifier if content_classifier else ContentClassifier()
        self.similarity = similarity_analyzer if similarity_analyzer else SimilarityAnalyzer()

        # 加载配置（阈值、权重、评分规则）
        self.config = self.get_default_config()
        if isinstance(config, EvaluatorConfig):
            self.config = config
        elif isinstance(config, dict):
            self.update_config(config)
        elif config is not None:
            raise TypeError("config 必须是 dict、EvaluatorConfig 或 None")

        # 初始化状态变量
        self.last_report: Optional[EvaluationReport] = None

        logger.info("InformationQualityEvaluator 初始化完成")

    # ==================== 私有方法：数据预处理 ====================

    def _normalize_existing_column(
        self,
        df: pd.DataFrame,
        column: str,
        *,
        to_lower: bool = True,
        strip: bool = True,
    ) -> pd.Series:
        """标准化已存在列；先丢弃真实 None/NaN 再转字符串，绝不将缺失值变成 'none'/'nan'。"""
        if column not in df.columns:
            return pd.Series([], dtype=str)

        non_null = df[column].dropna()
        if non_null.empty:
            return pd.Series([], index=non_null.index, dtype=str)

        series = non_null.astype(str)
        if strip:
            series = series.str.strip()
        if to_lower:
            series = series.str.lower()
        return series

    def _normalize_column_with_default(
        self,
        df: pd.DataFrame,
        column: str,
        default: str,
        *,
        to_lower: bool = True,
        strip: bool = True,
    ) -> pd.Series:
        """标准化列；若缺失或含空值则按默认值补齐到与 df 等长。"""
        fallback = str(default).strip()
        if to_lower:
            fallback = fallback.lower()

        if len(df) == 0:
            return pd.Series([], dtype=str)

        if column in df.columns:
            norm = self._normalize_existing_column(df, column, to_lower=to_lower, strip=strip)
            norm = norm.reindex(df.index, fill_value=fallback)
            return norm.where(norm != "", fallback)

        return pd.Series([fallback] * len(df), index=df.index, dtype=str)

    def _compute_time_waste_severity(
        self,
        off_ratio: float,
        fragmentation_score: Optional[float],
        late_night_hours: float,
    ) -> int:
        """根据浏览节奏相关指标计算 1-5 提醒等级（最低从 3 起）。"""
        frag_important = (
            fragmentation_score is not None
            and fragmentation_score > self._get_threshold("time_waste_fragment_important")
        )
        severity = 3
        if (
            off_ratio > self._get_threshold("time_waste_off_hour_important")
            or frag_important
            or late_night_hours > self._get_threshold("time_waste_late_night_important_hours")
        ):
            severity = 4
        if (
            off_ratio > self._get_threshold("time_waste_off_hour_urgent")
            or late_night_hours > self._get_threshold("time_waste_late_night_urgent_hours")
        ):
            severity = 5
        return severity

    def _get_threshold(self, key: str, default: Optional[float] = None) -> float:
        """从配置中读取阈值，缺失时回退到默认值。"""
        if default is None:
            default = DEFAULT_THRESHOLDS.get(key, 0.0)
        return float(self.config.thresholds.get(key, default))

    def _build_score_row(
        self,
        result: Dict[str, Any],
        *,
        id_key: str,
        id_value: Any,
    ) -> Dict[str, Any]:
        """将 quick_evaluate 结果组装为统一行结构。"""
        dims = result["dimension_scores"]
        time_alloc_val = dims["time_allocation"]
        row = {
            id_key: str(id_value),
            "overall_score": float(result["overall_score"]),
            "health_level": result["health_level"],
            "diversity": float(dims["diversity"]),
            "sentiment_health": float(dims["sentiment_health"]),
            "content_quality": float(dims["content_quality"]),
            "time_allocation": None if time_alloc_val is None else float(time_alloc_val),
            "total_records": int(result["sample_info"]["total_records"]),
            "valid_records": int(result["sample_info"]["valid_records"]),
        }
        return row

    def _build_alert(
        self,
        risk_type: RiskType,
        severity: int,
        brief_description: str,
        detailed_description: str,
        impact_analysis: str,
        key_statistics: Dict[str, Any],
        suggestions: List[str],
        potential_consequences: Optional[List[str]] = None,
    ) -> RiskAlert:
        """统一构建 RiskAlert，集中处理严重度与优先级。"""
        severity = int(np.clip(severity, 1, 5))
        priority = Priority.URGENT if severity >= 5 else Priority.IMPORTANT if severity >= 4 else Priority.NORMAL
        return RiskAlert(
            risk_type=risk_type,
            severity=severity,
            brief_description=brief_description,
            detailed_description=detailed_description,
            evidence=Evidence(key_statistics=key_statistics),
            impact_analysis=impact_analysis,
            potential_consequences=potential_consequences or [],
            suggestions=suggestions,
            priority=priority,
        )

    def _attach_timestamp_column(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        统一时间字段到 timestamp 列
        支持输入列: timestamp / visit_time / ts
        """
        working_df = df.copy()
        parsed_ts = None

        if "timestamp" in working_df.columns:
            parsed_ts = pd.to_datetime(working_df["timestamp"], errors="coerce")
        elif "visit_time" in working_df.columns:
            parsed_ts = pd.to_datetime(working_df["visit_time"], errors="coerce")
        elif "ts" in working_df.columns:
            ts_num = pd.to_numeric(working_df["ts"], errors="coerce")
            if ts_num.notna().any():
                inferred_unit = "ms" if float(ts_num.dropna().median()) > 1e11 else "s"
                parsed_ts = pd.to_datetime(ts_num, unit=inferred_unit, errors="coerce")
            else:
                parsed_ts = pd.to_datetime(working_df["ts"], errors="coerce")

        if parsed_ts is not None:
            working_df["timestamp"] = parsed_ts
        return working_df

    def _validate_dataframe(self, df: pd.DataFrame) -> bool:
        """
        验证输入数据格式与最低样本量要求。

        当前要求输入至少包含：
            title, url, category, sentiment, polarity, similarity
        """
        if not isinstance(df, pd.DataFrame):
            logger.error("输入数据必须是 pandas.DataFrame")
            raise TypeError("输入数据必须是 pandas.DataFrame")

        if df.empty:
            logger.error("输入 DataFrame 为空，无法评估")
            raise ValueError("输入 DataFrame 为空，无法评估")

        required_columns = {"title", "url", "category", "sentiment", "polarity", "similarity"}
        missing_columns = sorted(required_columns - set(df.columns))

        if missing_columns:
            logger.error(f"缺少必需列: {missing_columns}")
            raise ValueError(f"缺少必需列: {missing_columns}")

        min_records = int(self.config.min_records)

        if len(df) < min_records:
            logger.warning(f"样本量不足：当前 {len(df)} 条，至少需要 {min_records} 条")
            raise ValueError(f"样本量不足：当前 {len(df)} 条，至少需要 {min_records} 条")

        return True


    def _preprocess_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        数据预处理：
        - 若存在 sentiment_valid 列，仅保留严格布尔 True 的有效情感记录；
        - 若存在 similarity_valid 列，将非严格布尔 True 行的 similarity 置为 NaN；
        - 在字符串化之前丢弃真实 None/NaN 的 category/sentiment；
        - 拒绝布尔值参与极性与相似度数值计算；
        - 保留相似度为 NaN 的行（如相邻比较的第 0 条记录），仅丢弃非有限 +/-inf 污染行，
          同时要求预处理后至少存在 1 条有效有限相似度测量值。
        """
        processed_df = df.copy()

        if "sentiment_valid" in processed_df.columns:
            processed_df = processed_df.loc[
                _strict_true_mask(processed_df["sentiment_valid"])
            ].copy()

        # 先丢弃真实缺失的 category / sentiment，避免 astype(str) 将 None/NaN 变成 "none"/"nan"。
        processed_df = processed_df.dropna(subset=["category", "sentiment"]).copy()

        processed_df["title"] = processed_df["title"].fillna("").astype(str).str.strip()
        processed_df["url"] = processed_df["url"].fillna("").astype(str).str.strip()
        processed_df["category"] = processed_df["category"].astype(str).str.strip().str.lower()
        processed_df["sentiment"] = processed_df["sentiment"].astype(str).str.strip().str.lower()
        processed_df = processed_df[
            (processed_df["category"] != "") & (processed_df["sentiment"] != "")
        ].copy()

        raw_polarity = _coerce_numeric_series_no_bool(processed_df["polarity"])
        processed_df["polarity"] = raw_polarity.replace([np.inf, -np.inf], np.nan)

        raw_similarity = _coerce_numeric_series_no_bool(processed_df["similarity"])
        inf_sim_mask = pd.Series(
            np.isinf(raw_similarity.to_numpy(dtype=float, na_value=0.0)),
            index=processed_df.index,
        )
        processed_df["similarity"] = raw_similarity.replace([np.inf, -np.inf], np.nan)

        if "similarity_valid" in processed_df.columns:
            sim_valid_mask = _strict_true_mask(processed_df["similarity_valid"])
            processed_df.loc[~sim_valid_mask, "similarity"] = np.nan

        # 丢弃 polarity 无效行及显式 +/-inf 相似度污染行；合法的 NaN 相似度（如 Row 0）予以保留。
        processed_df = processed_df.loc[~inf_sim_mask].dropna(subset=["polarity"]).copy()

        processed_df["polarity"] = processed_df["polarity"].clip(-1.0, 1.0)
        processed_df["similarity"] = processed_df["similarity"].clip(0.0, 1.0)

        processed_df = self._attach_timestamp_column(processed_df)

        if "timestamp" in processed_df.columns:
            processed_df = processed_df.dropna(subset=["timestamp"])
            processed_df = processed_df.sort_values(by=["timestamp"], ascending=True)

            processed_df["date"] = processed_df["timestamp"].dt.date
            processed_df["hour"] = processed_df["timestamp"].dt.hour
            processed_df["weekday"] = processed_df["timestamp"].dt.day_name()

        processed_df = processed_df.reset_index(drop=True)

        min_records = int(self.config.min_records)
        if len(processed_df) < min_records:
            raise ValueError(
                f"预处理后有效样本不足：当前 {len(processed_df)} 条，至少需要 {min_records} 条"
            )

        if not processed_df["similarity"].notna().any():
            raise ValueError("预处理后缺乏有效的相似度测量值")

        logger.info(f"数据预处理完成：原始 {len(df)} 条 -> 有效 {len(processed_df)} 条")
        return processed_df

    def _filter_by_time_range(
            self,
            df: pd.DataFrame,
            time_range: Optional[Tuple[str, str]] = None
    ) -> pd.DataFrame:
        """
        按 time_range 过滤数据（闭区间）：[start, end]
        """
        if time_range is None:
            return df

        if not isinstance(time_range, tuple) or len(time_range) != 2:
            raise ValueError("time_range 必须是 (start, end) 二元组")

        working_df = self._attach_timestamp_column(df)

        if "timestamp" not in working_df.columns:
            raise ValueError("指定了 time_range，但数据中没有可用时间列（timestamp/visit_time/ts）")

        start = pd.to_datetime(time_range[0], errors="coerce")
        end = pd.to_datetime(time_range[1], errors="coerce")

        if pd.isna(start) or pd.isna(end):
            raise ValueError(f"time_range 解析失败: {time_range}，请使用可识别时间格式")

        working_df = working_df.dropna(subset=["timestamp"]).copy()
        if working_df.empty:
            raise ValueError(
                f"time_range 过滤后无数据: [{start}, {end}]。"
                "请检查时间范围是否覆盖到你的数据。"
            )

        # 对齐时区：兼容 tz-aware 与 tz-naive 时间列和边界，避免 TypeError。
        col_tz = working_df["timestamp"].dt.tz
        if col_tz is not None:
            start = start.tz_localize(col_tz) if start.tzinfo is None else start.tz_convert(col_tz)
            end = end.tz_localize(col_tz) if end.tzinfo is None else end.tz_convert(col_tz)
        else:
            if start.tzinfo is not None:
                start = start.tz_convert("UTC").tz_localize(None)
            if end.tzinfo is not None:
                end = end.tz_convert("UTC").tz_localize(None)

        if start > end:
            raise ValueError(f"time_range 起始时间不能晚于结束时间: start={start}, end={end}")

        mask = (working_df["timestamp"] >= start) & (working_df["timestamp"] <= end)
        filtered_df = working_df.loc[mask].copy()

        if filtered_df.empty:
            raise ValueError(
                f"time_range 过滤后无数据: [{start}, {end}]。"
                "请检查时间范围是否覆盖到你的数据。"
            )

        filtered_df = filtered_df.sort_values("timestamp").reset_index(drop=True)
        logger.info(
            f"time_range 过滤完成: [{start}, {end}]，"
            f"过滤前 {len(df)} 条 -> 过滤后 {len(filtered_df)} 条"
        )

        return filtered_df

    # ==================== 私有方法：多样性分析 ====================

    def _calculate_category_diversity(self, df: pd.DataFrame) -> float:
        """
        计算类别多样性（基于分类结果）
        """
        category_counts = df['category'].value_counts()
        probs = category_counts / category_counts.sum()

        H = calculate_shannon_entropy(probs.tolist())

        n_categories = len(category_counts)
        if n_categories <= 1:
            H_max = 0.0
        else:
            H_max = np.log2(n_categories)

        if H_max == 0.0:
            score = 0.0
        else:
            score = H / H_max

        score = float(np.clip(score, 0.0, 1.0))

        return score

    def _calculate_content_diversity_with_details(
        self,
        df: pd.DataFrame,
    ) -> Tuple[Optional[float], Dict[str, Any]]:
        """
        计算内容多样性分数及明细（基于相似度），无有效相似度时返回 (None, 空明细) 而非伪造默认值。
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("输入数据必须是 pandas.DataFrame")
        if "similarity" not in df.columns:
            raise ValueError("缺少 similarity 列，无法计算内容多样性")

        sim = (
            _coerce_numeric_series_no_bool(df["similarity"])
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .clip(0.0, 1.0)
        )
        if sim.empty:
            return None, {
                "avg_similarity": None,
                "duplicate_ratio": None,
                "cluster_count": None,
                "concentration": None,
                "similarity_distribution": [],
                "bucket_distribution": {},
            }

        avg_similarity = float(sim.mean())
        duplicate_threshold = 0.85
        duplicate_ratio = float((sim >= duplicate_threshold).mean())

        bins = [0.0, 0.4, 0.7, 1.01]
        labels = ["low", "mid", "high"]
        bucket = pd.cut(sim, bins=bins, labels=labels, right=False, include_lowest=True)

        bucket_counts = bucket.value_counts(dropna=True)
        cluster_count = int((bucket_counts > 0).sum())
        concentration = float(bucket_counts.max() / len(sim)) if not bucket_counts.empty else 0.0

        score = 1.0 - (0.50 * avg_similarity + 0.35 * duplicate_ratio + 0.15 * concentration)
        score = float(np.clip(score, 0.0, 1.0))

        details = {
            "avg_similarity": avg_similarity,
            "duplicate_ratio": duplicate_ratio,
            "cluster_count": cluster_count,
            "concentration": concentration,
            "similarity_distribution": sim.tolist(),
            "bucket_distribution": {str(k): int(v) for k, v in bucket_counts.to_dict().items()},
        }
        return score, details

    def _calculate_content_diversity(self, df: pd.DataFrame) -> Optional[float]:
        """
        计算内容多样性（基于相似度），无有效相似度时返回 None。
        """
        score, _details = self._calculate_content_diversity_with_details(df)
        return score

    def _detect_echo_chamber(self, df: pd.DataFrame) -> Tuple[bool, float, Dict[str, Any]]:
        """
        检测信息茧房（类别集中 + 高相似内容）

        返回:
            (是否存在, 严重程度0-1, 证据字典)
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return False, 0.0, {"reason": "empty_dataframe"}

        category_series = self._normalize_existing_column(df, "category")

        sim_series = (
            _coerce_numeric_series_no_bool(df["similarity"])
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .clip(0.0, 1.0)
            if "similarity" in df.columns
            else pd.Series([], dtype=float)
        )

        if category_series.empty:
            dominant_ratio = 0.0
            dominant_category = "other"
        else:
            counts = category_series.value_counts()
            dominant_category = str(counts.index[0])
            dominant_ratio = float(counts.iloc[0] / counts.sum())

        avg_similarity = float(sim_series.mean()) if not sim_series.empty else 0.0
        high_similarity_ratio = float((sim_series >= 0.85).mean()) if not sim_series.empty else 0.0

        dom_limit = self._get_threshold("dominant_category_ratio")
        sim_limit = self._get_threshold("echo_chamber_similarity")

        dom_exceed = max(0.0, (dominant_ratio - dom_limit) / max(1e-6, 1.0 - dom_limit))
        sim_exceed = max(0.0, (avg_similarity - sim_limit) / max(1e-6, 1.0 - sim_limit))

        severity = float(np.clip(0.55 * dom_exceed + 0.45 * sim_exceed, 0.0, 1.0))
        exists = bool((dominant_ratio > dom_limit) or (avg_similarity > sim_limit))

        evidence = {
            "dominant_category": dominant_category,
            "dominant_category_ratio": dominant_ratio,
            "dominant_ratio_limit": dom_limit,
            "avg_similarity": avg_similarity,
            "similarity_limit": sim_limit,
            "high_similarity_ratio": high_similarity_ratio,
            "record_count": int(len(df)),
        }

        return exists, severity, evidence


    # ==================== 私有方法：情感健康分析 ====================

    def _calculate_sentiment_health(self,
                                    df: pd.DataFrame,
                                    std_scale: float = 1.0,
                                    alpha: float = 0.7,
                                    neutral_weight: float = 0.5,
                                    neutral_eps: float = 0.0,
                                    empty_score: float = 0.5
                                    ) -> float:
        """
        计算情感健康分数
        """
        if not isinstance(df, pd.DataFrame):
            logger.error("输入数据必须是 pandas.DataFrame")
            raise TypeError("输入数据必须是 pandas.DataFrame")

        if df.empty:
            logger.error("输入 DataFrame 为空，无法评估")
            raise ValueError("输入 DataFrame 为空，无法评估")

        s = df['polarity']
        s_valid = s.dropna()

        if s_valid.empty:
            return float(np.clip(empty_score, 0.0, 1.0))

        s_num = _coerce_numeric_series_no_bool(s_valid).replace([np.inf, -np.inf], np.nan)
        if s_num.notna().all():
            total = len(s_num)

            positive_mask = s_num > neutral_eps
            negative_mask = s_num < -neutral_eps
            neutral_mask = ~(positive_mask | negative_mask)

            positive_ratio = float(positive_mask.mean())
            negative_ratio = float(negative_mask.mean())
            neutral_ratio = float(neutral_mask.mean())

            polarity_std = float(s_num.std(ddof=1)) if total >= 2 else 0.0
        else:
            s_str = s_valid.astype(str).str.lower()
            total = len(s_str)

            positive_ratio = float((s_str == "positive").mean())
            negative_ratio = float((s_str == "negative").mean())
            neutral_ratio = float((s_str == "neutral").mean())

            polarity_std = 0.0

        polarity_std_norm = float(np.clip(polarity_std / std_scale, 0.0, 1.0))

        balance = positive_ratio + neutral_weight * neutral_ratio - negative_ratio
        balance_norm = float(np.clip((balance + 1.0) / 2.0, 0.0, 1.0))

        stability = 1.0 - polarity_std_norm

        score = alpha * balance_norm + (1.0 - alpha) * stability
        score = float(np.clip(score, 0.0, 1.0))

        return score



    def _detect_toxic_content(self, df: pd.DataFrame) -> Tuple[bool, float, List[Dict]]:
        """
        检测高刺激/高负面负荷暴露（实验性，跨类别中性规则）。

        仅依据情绪极性与高重复度负向暴露判断，不将娱乐类别本身视为负面内容。

        返回:
            (是否存在, 严重程度0-1, 问题内容列表)
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return False, 0.0, []

        work = df.copy()
        polarity = (
            _coerce_numeric_series_no_bool(work["polarity"]).replace([np.inf, -np.inf], np.nan)
            if "polarity" in work.columns
            else pd.Series(index=work.index, dtype=float)
        )
        similarity = (
            _coerce_numeric_series_no_bool(work["similarity"]).replace([np.inf, -np.inf], np.nan)
            if "similarity" in work.columns
            else pd.Series(index=work.index, dtype=float)
        )

        neg_mask = polarity.notna() & (polarity < -0.4)
        rep_neg_mask = similarity.notna() & (similarity >= 0.85) & polarity.notna() & (polarity < 0.0)
        flagged_mask = neg_mask | rep_neg_mask
        flagged_df = work.loc[flagged_mask].copy()

        valid_pol_count = int(polarity.notna().sum())
        valid_pair_count = int((similarity.notna() & polarity.notna()).sum())
        negative_ratio = float(neg_mask.sum() / valid_pol_count) if valid_pol_count > 0 else 0.0
        repetitive_negative_ratio = (
            float(rep_neg_mask.sum() / valid_pair_count) if valid_pair_count > 0 else 0.0
        )

        severity = float(np.clip(0.7 * negative_ratio + 0.3 * repetitive_negative_ratio, 0.0, 1.0))
        exists = bool((negative_ratio > 0.35) or (repetitive_negative_ratio > 0.35))

        examples: List[Dict] = []
        if not flagged_df.empty:
            sample_cols = [c for c in ["title", "url", "category", "sentiment", "polarity", "timestamp"] if c in flagged_df.columns]
            for _, row in flagged_df.head(10)[sample_cols].iterrows():
                examples.append({k: (None if pd.isna(v) else v) for k, v in row.to_dict().items()})

        return exists, severity, examples

    def _analyze_emotion_patterns(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        分析情绪模式
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return {
                "sentiment_distribution": {},
                "polarity_stats": {},
                "sentiment_by_category": {},
                "daily_sentiment": [],
            }

        work = df.copy()
        sentiment_series = self._normalize_existing_column(work, "sentiment")
        polarity = (
            _coerce_numeric_series_no_bool(work["polarity"]).replace([np.inf, -np.inf], np.nan)
            if "polarity" in work.columns
            else pd.Series(dtype=float)
        )

        sentiment_distribution = sentiment_series.value_counts(dropna=True).to_dict()
        polarity_stats = {
            "mean": float(polarity.mean()) if polarity.notna().any() else 0.0,
            "std": float(polarity.std()) if polarity.notna().sum() > 1 else 0.0,
            "min": float(polarity.min()) if polarity.notna().any() else 0.0,
            "max": float(polarity.max()) if polarity.notna().any() else 0.0,
        }

        sentiment_by_category: Dict[str, Dict[str, float]] = {}
        if {"category", "sentiment"}.issubset(work.columns):
            tmp = work.copy()
            tmp["category"] = self._normalize_existing_column(tmp, "category")
            tmp["sentiment"] = self._normalize_existing_column(tmp, "sentiment")
            cross = pd.crosstab(tmp["category"], tmp["sentiment"], normalize="index")
            sentiment_by_category = {
                str(idx): {str(c): float(v) for c, v in row.items()} for idx, row in cross.iterrows()
            }

        daily_sentiment: List[Dict[str, Any]] = []
        work = self._attach_timestamp_column(work)
        if "timestamp" in work.columns:
            valid = work.dropna(subset=["timestamp"]).copy()
            if not valid.empty and "polarity" in valid.columns:
                valid["date"] = valid["timestamp"].dt.date.astype(str)
                valid["_pol_num"] = _coerce_numeric_series_no_bool(valid["polarity"]).replace([np.inf, -np.inf], np.nan)
                g = valid.groupby("date").agg(
                    mean_polarity=("_pol_num", "mean"),
                    negative_ratio=(
                        "_pol_num",
                        lambda x: float((x.dropna() < 0).mean()) if x.dropna().size > 0 else None,
                    ),
                    count=("_pol_num", "count"),
                ).reset_index()
                daily_sentiment = [
                    {str(k): v for k, v in row.items()}
                    for row in g.to_dict("records")
                ]

        return {
            "sentiment_distribution": {str(k): int(v) for k, v in sentiment_distribution.items()},
            "polarity_stats": polarity_stats,
            "sentiment_by_category": sentiment_by_category,
            "daily_sentiment": daily_sentiment,
        }


    # ==================== 私有方法：内容质量分析 ====================

    def _calculate_content_quality(self,
                                   df: pd.DataFrame,
                                   category_col: str = "category",
                                   polarity_col: str = "polarity",
                                   use_sentiment_adjust: bool = True,
                                   default_weight: float = 0.4,
                                   category_weights: Optional[dict[str, float]] = None) -> float:
        """
        计算内容质量/营养均衡参考分（实验性）。

        当未显式传入 `category_weights` 时，采用跨题材中性的均衡度（香农熵）、
        新颖度（1 - 平均相似度，仅在存在有效相似度时参与）与情绪缓冲调整，
        不对学习/娱乐等题材做功利性高低排序。
        """
        if not isinstance(df, pd.DataFrame):
            logger.error("输入数据必须是 pandas.DataFrame")
            raise TypeError("输入数据必须是 pandas.DataFrame")

        if df.empty:
            logger.error("输入 DataFrame 为空，无法计算内容质量分数")
            raise ValueError("输入 DataFrame 为空，无法计算内容质量分数")

        if category_col not in df.columns:
            logger.error("缺少类别列 \'category\'，无法计算类别质量")
            raise TypeError("缺少类别列 \'category\'，无法计算类别质量")

        category = df[category_col].dropna()

        if category.empty:
            logger.warning("去除无效值后，表为空，无法计算类别质量")
            raise ValueError("去除无效值后，表为空，无法计算类别质量")

        category = category.astype(str).str.lower()
        ratios = category.value_counts(normalize=True)

        if category_weights is None:
            entropy = calculate_shannon_entropy(ratios.tolist())
            variety_score = float(np.clip(entropy / 2.0, 0.0, 1.0))
            sim_series = (
                pd.to_numeric(df["similarity"], errors="coerce")
                .replace([np.inf, -np.inf], np.nan)
                .dropna()
                .clip(0.0, 1.0)
                if "similarity" in df.columns
                else pd.Series([], dtype=float)
            )
            if not sim_series.empty:
                novelty_score = float(np.clip(1.0 - float(sim_series.mean()), 0.0, 1.0))
                base_score = 0.4 + 0.35 * novelty_score + 0.25 * variety_score
            else:
                base_score = 0.4 + 0.6 * variety_score
        else:
            base_score = 0.0
            for c, r in ratios.items():
                c = str(c)
                w = float(category_weights.get(c, default_weight))
                base_score += float(r) * float(w)

        adjust = 0.0
        if use_sentiment_adjust and polarity_col in df.columns:
            s = df[polarity_col].dropna()

            if not s.empty:
                s_num = _coerce_numeric_series_no_bool(s).replace([np.inf, -np.inf], np.nan)
                if s_num.notna().all():
                    positive_ratio = float((s_num > 0).mean())
                    negative_ratio = float((s_num < 0).mean())
                else:
                    s_str = s.astype(str).str.lower()
                    positive_ratio = float((s_str == "positive").mean())
                    negative_ratio = float((s_str == "negative").mean())

                adjust = 0.1 * positive_ratio - 0.1 * negative_ratio

        score = base_score + adjust
        score = float(np.clip(score, 0.0, 1.0))

        return score


    def _analyze_learning_ratio(self, df: pd.DataFrame) -> Dict[str, float]:
        """
        分析学习类内容占比
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return {
                "learning_ratio": 0.0,
                "learning_count": 0.0,
                "total_count": 0.0,
                "working_hours_learning_ratio": 0.0,
                "off_hours_learning_ratio": 0.0,
            }

        work = self._attach_timestamp_column(df)
        category = self._normalize_existing_column(work, "category")
        learning_mask = category.eq("learning")

        total = float(len(work))
        learning_count = float(learning_mask.sum())
        learning_ratio = float(learning_count / total) if total > 0 else 0.0

        working_hours_learning_ratio = 0.0
        off_hours_learning_ratio = 0.0

        if "timestamp" in work.columns:
            valid = work.dropna(subset=["timestamp"]).copy()
            if not valid.empty:
                valid["hour"] = valid["timestamp"].dt.hour
                cat = self._normalize_existing_column(valid, "category").reindex(valid.index, fill_value="")

                work_mask = valid["hour"].between(9, 18)
                off_mask = ~work_mask

                work_total = int(work_mask.sum())
                off_total = int(off_mask.sum())

                if work_total > 0:
                    working_hours_learning_ratio = float((work_mask & cat.eq("learning")).sum() / work_total)
                if off_total > 0:
                    off_hours_learning_ratio = float((off_mask & cat.eq("learning")).sum() / off_total)

        return {
            "learning_ratio": float(np.clip(learning_ratio, 0.0, 1.0)),
            "learning_count": learning_count,
            "total_count": total,
            "working_hours_learning_ratio": float(np.clip(working_hours_learning_ratio, 0.0, 1.0)),
            "off_hours_learning_ratio": float(np.clip(off_hours_learning_ratio, 0.0, 1.0)),
        }


    # ==================== 私有方法：时间分配分析 ====================

    def _analyze_time_allocation(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        分析时间分配合理性

        兼容时间字段：timestamp / visit_time / ts
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("输入数据必须是 pandas.DataFrame")

        if df.empty:
            raise ValueError("输入 DataFrame 为空，无法分析时间分配")

        working_df = df.copy()

        time_col = "timestamp"

        if time_col in working_df.columns:
            working_df[time_col] = pd.to_datetime(working_df[time_col], errors="coerce")
        else:
            working_df = self._attach_timestamp_column(working_df)

        if time_col not in working_df.columns:
            raise ValueError("缺少可用时间列（timestamp/visit_time/ts），无法分析时间分配")

        working_df = working_df.dropna(subset=[time_col]).sort_values(time_col).reset_index(drop=True)

        if working_df.empty:
            raise ValueError("可用时间数据为空，无法分析时间分配")

        working_df["hour"] = working_df[time_col].dt.hour
        working_df["weekday"] = working_df[time_col].dt.day_name()

        # 计算类别时间占比 在没有真实 duration 时 用记录数占比近似
        if "category" in working_df.columns:
            category_series = self._normalize_existing_column(working_df, "category")
            category_time_ratios = (
                category_series.value_counts(normalize=True).to_dict()
                if not category_series.empty
                else {}
            )
            aligned_category = category_series.reindex(working_df.index, fill_value="")
        else:
            aligned_category = pd.Series(["other"] * len(working_df), index=working_df.index)
            category_time_ratios = {"other": 1.0}

        # 时段分布
        hourly_distribution = {}
        weekday_distribution = {}
        if working_df["hour"].notna().any():
            hourly_distribution = (
                working_df["hour"]
                .dropna()
                .astype(int)
                .value_counts()
                .sort_index()
                .to_dict()
            )
        if working_df["weekday"].notna().any():
            weekday_distribution = (
                working_df["weekday"]
                .dropna()
                .astype(str)
                .value_counts()
                .to_dict()
            )

        # 低效时段与深夜娱乐
        off_hours = {23, 0, 1, 2, 3, 4, 5, 6}
        off_hour_mask = working_df["hour"].isin(off_hours) if "hour" in working_df.columns else pd.Series(False, index=working_df.index)
        off_hour_count = int(off_hour_mask.sum())
        off_hour_waste_ratio = float(off_hour_count / len(working_df))

        entertainment_mask = aligned_category.eq("entertainment")
        late_night_entertainment_count = int((off_hour_mask & entertainment_mask).sum())

        # 会话碎片化：仅在至少 2 条有效时间记录时估算，样本不足时返回 None 而非伪造默认值
        avg_session_duration: Optional[float] = None
        fragmentation_score: Optional[float] = None
        if time_col is not None and len(working_df) >= 2:
            deltas = working_df[time_col].diff().dt.total_seconds().div(60).dropna()
            # 间隔大于 30 分钟视作新会话切分点（使用排序并重置后的整数位置）
            boundary_pos = deltas[deltas > 30].index.tolist()

            session_starts = [0] + boundary_pos
            session_ends = [b - 1 for b in boundary_pos] + [len(working_df) - 1]

            session_durations = []
            for s_pos, e_pos in zip(session_starts, session_ends):
                start_time = working_df.iloc[s_pos][time_col]
                end_time = working_df.iloc[e_pos][time_col]
                duration_min = max((end_time - start_time).total_seconds() / 60.0, 1.0)
                session_durations.append(duration_min)

            if session_durations:
                avg_session_duration = float(np.mean(session_durations))
                # 平均会话越短，碎片化越高
                fragmentation_score = float(np.clip(1.0 - (avg_session_duration / 30.0), 0.0, 1.0))

        # 峰时效率（09:00-18:00 中高价值类别占比；无白天访问时返回 None，绝不伪造 0.5）
        productive_categories = {"learning", "news", "tools"}
        peak_mask = working_df["hour"].between(9, 18) if "hour" in working_df.columns else pd.Series(False, index=working_df.index)
        peak_total = int(peak_mask.sum())
        peak_hour_efficiency: Optional[float]
        if peak_total > 0:
            peak_productive = int((peak_mask & aligned_category.isin(productive_categories)).sum())
            peak_hour_efficiency = float(np.clip(peak_productive / peak_total, 0.0, 1.0))
        else:
            peak_hour_efficiency = None

        # 时长近似：用“每条记录约 3 分钟”估算
        minutes_per_record = 3.0
        low_efficiency_duration = float(off_hour_count * minutes_per_record / 60.0)
        late_night_entertainment_duration = float(late_night_entertainment_count * minutes_per_record / 60.0)

        # 8) 综合分：仅对已测量项加权，避免用虚构碎片化值污染结果
        late_night_ratio = float(late_night_entertainment_count / len(working_df))
        if fragmentation_score is None:
            time_allocation_score = 1.0 - (
                (0.45 * off_hour_waste_ratio + 0.25 * late_night_ratio) / 0.70
            )
        else:
            time_allocation_score = 1.0 - (
                0.45 * off_hour_waste_ratio +
                0.30 * fragmentation_score +
                0.25 * late_night_ratio
            )
        time_allocation_score = float(np.clip(time_allocation_score, 0.0, 1.0))

        return {
            "time_allocation_score": time_allocation_score,
            "peak_hour_efficiency": peak_hour_efficiency,
            "off_hour_waste_ratio": float(np.clip(off_hour_waste_ratio, 0.0, 1.0)),
            "fragmentation_score": (
                None
                if fragmentation_score is None
                else float(np.clip(fragmentation_score, 0.0, 1.0))
            ),
            "avg_session_duration": (
                None if avg_session_duration is None else float(avg_session_duration)
            ),
            "low_efficiency_duration": float(max(low_efficiency_duration, 0.0)),
            "late_night_entertainment_duration": float(max(late_night_entertainment_duration, 0.0)),
            "category_time_ratios": category_time_ratios,
            "hourly_distribution": hourly_distribution,
            "weekday_distribution": weekday_distribution,
        }

    def _detect_time_waste(self, df: pd.DataFrame) -> List[RiskAlert]:
        """
        检测时间浪费模式
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return []

        time_info = self._analyze_time_allocation(df)
        alerts: List[RiskAlert] = []

        off_ratio = float(time_info.get("off_hour_waste_ratio", 0.0))
        frag_raw = time_info.get("fragmentation_score")
        frag = None if frag_raw is None else float(frag_raw)
        late_night_ent = float(time_info.get("late_night_entertainment_duration", 0.0))

        if (
            off_ratio > self._get_threshold("time_waste_off_hour_warning")
            or (frag is not None and frag > self._get_threshold("time_waste_fragment_warning"))
            or late_night_ent > self._get_threshold("time_waste_late_night_warning_hours")
        ):
            severity = self._compute_time_waste_severity(off_ratio, frag, late_night_ent)
            frag_text = f"{frag:.2f}" if frag is not None else "样本不足"

            alerts.append(
                RiskAlert(
                    risk_type=RiskType.TIME_WASTE,
                    severity=severity,
                    brief_description="浏览节奏偏碎片化或深夜偏多（实验性提示）",
                    detailed_description=(
                        f"深夜/非活跃时段占比 {off_ratio:.1%}，碎片化评分 {frag_text}，"
                        f"深夜休闲浏览估算约 {late_night_ent:.2f} 小时。"
                    ),
                    evidence=Evidence(key_statistics={
                        "off_hour_waste_ratio": off_ratio,
                        "fragmentation_score": frag,
                        "late_night_entertainment_duration": late_night_ent,
                    }),
                    impact_analysis="连续碎片化切换或深夜刷屏可能影响阅读消化深度与休息作息。",
                    suggestions=[
                        "为睡前浏览留出放松缓冲时间，避免临睡前连续刷屏。",
                        "遇到感兴趣的话题时，可留出 20-30 分钟从容消化。",
                    ],
                    priority=Priority.IMPORTANT if severity >= 4 else Priority.NORMAL,
                )
            )

        return alerts


    # ==================== 私有方法：趋势分析 ====================

    def _analyze_temporal_trends(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        分析时间趋势
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return {"series": [], "summary": {}, "predictions": []}

        work = self._attach_timestamp_column(df)
        if "timestamp" not in work.columns:
            return {"series": [], "summary": {"message": "缺少时间列"}, "predictions": []}

        work = work.dropna(subset=["timestamp"]).copy()
        if work.empty:
            return {"series": [], "summary": {"message": "时间数据为空"}, "predictions": []}

        work["date"] = work["timestamp"].dt.date.astype(str)
        work["category_norm"] = self._normalize_column_with_default(work, "category", "other")
        work["polarity_num"] = (
            _coerce_numeric_series_no_bool(work["polarity"]).replace([np.inf, -np.inf], np.nan)
            if "polarity" in work.columns
            else pd.Series(np.nan, index=work.index, dtype=float)
        )
        work["similarity_num"] = (
            _coerce_numeric_series_no_bool(work["similarity"]).replace([np.inf, -np.inf], np.nan)
            if "similarity" in work.columns
            else pd.Series(np.nan, index=work.index, dtype=float)
        )

        records = []
        for date_key, g in work.groupby("date"):
            cats = g["category_norm"].value_counts(normalize=True)
            entropy = calculate_shannon_entropy(cats.tolist()) if len(cats) > 0 else 0.0
            max_entropy = np.log2(len(cats)) if len(cats) > 1 else 1.0
            diversity = float(entropy / max_entropy) if max_entropy > 0 else 0.0

            valid_pol = g["polarity_num"].dropna()
            negative_ratio: Optional[float] = (
                float(np.clip((valid_pol < 0).mean(), 0.0, 1.0)) if not valid_pol.empty else None
            )
            entertainment_ratio = float((g["category_norm"] == "entertainment").mean())
            valid_sim = g["similarity_num"].dropna()
            avg_similarity: Optional[float] = (
                float(np.clip(valid_sim.mean(), 0.0, 1.0)) if not valid_sim.empty else None
            )

            records.append({
                "date": date_key,
                "count": int(len(g)),
                "diversity": float(np.clip(diversity, 0.0, 1.0)),
                "negative_ratio": negative_ratio,
                "entertainment_ratio": float(np.clip(entertainment_ratio, 0.0, 1.0)),
                "avg_similarity": avg_similarity,
            })

        trend_df = pd.DataFrame(records).sort_values("date").reset_index(drop=True)
        if trend_df.empty:
            return {"series": [], "summary": {}, "predictions": []}

        neg_valid = trend_df["negative_ratio"].dropna()
        sim_valid = trend_df["avg_similarity"].dropna()
        summary = {
            "periods": int(len(trend_df)),
            "avg_diversity": float(trend_df["diversity"].mean()),
            "avg_negative_ratio": float(neg_valid.mean()) if not neg_valid.empty else None,
            "avg_entertainment_ratio": float(trend_df["entertainment_ratio"].mean()),
            "avg_similarity": float(sim_valid.mean()) if not sim_valid.empty else None,
        }

        predictions: List[str] = []
        if len(trend_df) >= 3:
            last3 = trend_df.tail(3)
            last3_neg = last3["negative_ratio"].dropna()
            if not last3_neg.empty and float(last3_neg.mean()) > 0.4:
                predictions.append("（实验性提示）近期负面情绪暴露偏高，可适当穿插轻松或中性内容以缓冲情绪负荷。")
            if float(last3["entertainment_ratio"].mean()) > 0.5:
                predictions.append("（实验性提示）近期休闲娱乐占比较高，如希望信息饮食更均衡，可按兴趣搭配深度长文、资讯或科普。")
            if float(last3["diversity"].mean()) < 0.35:
                predictions.append("（实验性提示）近期信息多样性偏低，可尝试探索不同视角或主题。")

        return {
            "series": trend_df.to_dict("records"),
            "summary": summary,
            "predictions": predictions,
        }


    def _compare_time_periods(
        self,
        df: pd.DataFrame,
        period1: Tuple[str, str],
        period2: Tuple[str, str]
    ) -> Dict[str, Any]:
        """
        对比不同时间段
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            raise ValueError("df 为空，无法做时间段对比")

        df1 = self._filter_by_time_range(df, period1)
        df2 = self._filter_by_time_range(df, period2)

        r1 = self.quick_evaluate(df1)
        r2 = self.quick_evaluate(df2)

        def _opt_float(value: Any) -> Optional[float]:
            return None if value is None else float(value)

        m1 = {
            "overall_score": float(r1["overall_score"]),
            "diversity": float(r1["dimension_scores"]["diversity"]),
            "sentiment_health": float(r1["dimension_scores"]["sentiment_health"]),
            "content_quality": float(r1["dimension_scores"]["content_quality"]),
            "time_allocation": _opt_float(r1["dimension_scores"]["time_allocation"]),
        }
        m2 = {
            "overall_score": float(r2["overall_score"]),
            "diversity": float(r2["dimension_scores"]["diversity"]),
            "sentiment_health": float(r2["dimension_scores"]["sentiment_health"]),
            "content_quality": float(r2["dimension_scores"]["content_quality"]),
            "time_allocation": _opt_float(r2["dimension_scores"]["time_allocation"]),
        }

        changes = {}
        for k in m1.keys():
            base = m1[k]
            curr = m2[k]
            if base is None or curr is None:
                changes[k] = {
                    "period1": base,
                    "period2": curr,
                    "abs_change": None,
                    "change_rate_pct": None,
                }
                continue
            abs_change = curr - base
            change_rate = (abs_change / base * 100.0) if abs(base) > 1e-6 else None
            changes[k] = {
                "period1": base,
                "period2": curr,
                "abs_change": abs_change,
                "change_rate_pct": change_rate,
            }

        significant = [
            k for k, v in changes.items()
            if v["abs_change"] is not None
            and abs(v["abs_change"]) >= (5.0 if k == "overall_score" else 3.0)
        ]

        return {
            "period1": {"range": period1, "result": r1},
            "period2": {"range": period2, "result": r2},
            "changes": changes,
            "significant_metrics": significant,
        }


    # ==================== 私有方法：风险识别 ====================

    def _identify_risks(self, metrics: EvaluationMetrics) -> List[RiskAlert]:
        """
        综合识别风险

        依据 metrics 中已计算指标进行判定，避免重复扫描原始数据。
        """
        if not isinstance(metrics, EvaluationMetrics):
            raise TypeError("metrics 必须是 EvaluationMetrics 实例")

        risks: List[RiskAlert] = []

        # 信息茧房：类别过于集中 + 内容相似度过高
        dom_ratio = float(metrics.diversity.dominant_category_ratio)
        avg_similarity = metrics.diversity.avg_similarity
        dom_limit = self._get_threshold("dominant_category_ratio")
        sim_limit = self._get_threshold("echo_chamber_similarity")
        sim_exceeds = avg_similarity is not None and float(avg_similarity) > sim_limit

        if dom_ratio > dom_limit or sim_exceeds:
            dom_exceed = (dom_ratio - dom_limit) / max(1e-6, 1 - dom_limit)
            sim_exceed = (
                (float(avg_similarity) - sim_limit) / max(1e-6, 1 - sim_limit)
                if avg_similarity is not None
                else 0.0
            )
            exceed_ratio = max(dom_exceed, sim_exceed)
            severity = 3 + int(np.clip(np.ceil(exceed_ratio * 2), 0, 2))
            sim_desc = f"{float(avg_similarity):.2f}" if avg_similarity is not None else "未知"
            risks.append(
                self._build_alert(
                    risk_type=RiskType.ECHO_CHAMBER,
                    severity=severity,
                    brief_description="内容同质化明显，存在信息茧房倾向",
                    detailed_description=(
                        f"主导类别占比 {dom_ratio:.1%}（阈值 {dom_limit:.1%}），"
                        f"平均相似度 {sim_desc}（阈值 {sim_limit:.2f}）。"
                    ),
                    impact_analysis="信息输入结构单一，可能导致认知视角收窄。",
                    key_statistics={
                        "dominant_category": metrics.diversity.dominant_category,
                        "dominant_category_ratio": dom_ratio,
                        "avg_similarity": None if avg_similarity is None else float(avg_similarity),
                    },
                    suggestions=[
                        "主动尝试平时较少接触的领域或观点",
                        "每周探索至少 2 个不同题材的新话题",
                    ],
                )
            )

        # 情绪污染：负面占比高
        negative_ratio = float(metrics.sentiment_health.negative_ratio)
        negative_limit = self._get_threshold("negative_ratio_warning")
        if negative_ratio > negative_limit:
            exceed = (negative_ratio - negative_limit) / max(1e-6, 1 - negative_limit)
            severity = 3 + int(np.clip(np.ceil(exceed * 2), 0, 2))
            risks.append(
                self._build_alert(
                    risk_type=RiskType.EMOTION_POLLUTION,
                    severity=severity,
                    brief_description="负面内容占比较高，情绪健康受损",
                    detailed_description=(
                        f"负面内容占比 {negative_ratio:.1%}，超过预警阈值 {negative_limit:.1%}。"
                    ),
                    impact_analysis="长期暴露于负面信息可能增加焦虑与压力。",
                    key_statistics={
                        "negative_ratio": negative_ratio,
                        "polarity_std": float(metrics.sentiment_health.polarity_std),
                    },
                    suggestions=[
                        "降低高负面来源订阅频率",
                        "增加中性/积极信息配比，平衡情绪负荷",
                    ],
                )
            )

        # 结构偏重休闲（实验性均衡提示，不对休闲题材本身做价值贬低）
        entertainment_ratio = float(metrics.content_quality.entertainment_ratio)
        entertainment_limit = self._get_threshold("entertainment_ratio_warning")
        if entertainment_ratio > entertainment_limit:
            exceed = (entertainment_ratio - entertainment_limit) / max(1e-6, 1 - entertainment_limit)
            severity = 3 + int(np.clip(np.ceil(exceed * 2), 0, 2))
            risks.append(
                self._build_alert(
                    risk_type=RiskType.EXCESSIVE_ENTERTAINMENT,
                    severity=severity,
                    brief_description="近期内容结构偏重单一休闲类别（实验性提示）",
                    detailed_description=(
                        f"娱乐/休闲类占比 {entertainment_ratio:.1%}，超过当前均衡参考阈值 {entertainment_limit:.1%}。"
                        "（休闲本身无好坏之分，此项仅用于观察摄入多样性。）"
                    ),
                    impact_analysis="若长期集中于单一轻松题材，可能减少不同视角与深度内容的接触机会。",
                    key_statistics={
                        "entertainment_ratio": entertainment_ratio,
                        "learning_ratio": float(metrics.content_quality.learning_ratio),
                    },
                    suggestions=[
                        "按自身兴趣与节奏搭配不同题材（如科普、评论、纪实、工具或长文）",
                        "若近期以快速刷屏为主，可适时安排几段从容的深度阅读",
                    ],
                )
            )

        # 浏览节奏失衡：深夜浏览或碎片化切换显著（缺少时间戳数据时不误报）
        off_raw = metrics.time_allocation.off_hour_waste_ratio
        off_hour_waste_ratio = None if off_raw is None else float(off_raw)
        fragmentation_raw = metrics.time_allocation.fragmentation_score
        fragmentation_score = None if fragmentation_raw is None else float(fragmentation_raw)
        late_raw = metrics.time_allocation.late_night_entertainment_duration
        late_night_ent_duration = None if late_raw is None else float(late_raw)
        if (
            (off_hour_waste_ratio is not None and off_hour_waste_ratio > self._get_threshold("time_waste_off_hour_warning"))
            or (
                fragmentation_score is not None
                and fragmentation_score > self._get_threshold("time_waste_fragment_warning")
            )
            or (
                late_night_ent_duration is not None
                and late_night_ent_duration > self._get_threshold("time_waste_late_night_warning_hours")
            )
        ):
            eff_off = 0.0 if off_hour_waste_ratio is None else off_hour_waste_ratio
            eff_late = 0.0 if late_night_ent_duration is None else late_night_ent_duration
            severity = self._compute_time_waste_severity(
                eff_off,
                fragmentation_score,
                eff_late,
            )
            frag_text = f"{fragmentation_score:.2f}" if fragmentation_score is not None else "样本不足"

            risks.append(
                self._build_alert(
                    risk_type=RiskType.TIME_WASTE,
                    severity=severity,
                    brief_description="浏览节奏偏碎片化或深夜偏多（实验性提示）",
                    detailed_description=(
                        f"深夜/非活跃时段占比 {eff_off:.1%}，"
                        f"碎片化评分 {frag_text}，"
                        f"深夜休闲浏览估算约 {eff_late:.2f} 小时。"
                    ),
                    impact_analysis="过于碎片化或深夜连续浏览可能影响信息消化深度与作息休息。",
                    key_statistics={
                        "off_hour_waste_ratio": off_hour_waste_ratio,
                        "fragmentation_score": fragmentation_score,
                        "late_night_entertainment_duration": late_night_ent_duration,
                    },
                    suggestions=[
                        "为睡前浏览留出放松缓冲，减少临睡前连续刷屏",
                        "若想深入阅读某类主题，可尝试留出 20-30 分钟的连续消化时段",
                    ],
                )
            )

        # 内容单一：多样性分过低
        category_diversity_score = float(metrics.diversity.category_diversity_score)
        if category_diversity_score < 0.35:
            severity = 4 if category_diversity_score < 0.20 else 3
            risks.append(
                self._build_alert(
                    risk_type=RiskType.CONTENT_MONOTONY,
                    severity=severity,
                    brief_description="内容类别结构单一，输入广度不足",
                    detailed_description=f"类别多样性评分为 {category_diversity_score:.2f}，低于健康建议范围。",
                    impact_analysis="长期单一摄入不利于建立完整的信息结构。",
                    key_statistics={
                        "category_diversity_score": category_diversity_score,
                        "category_count": int(metrics.diversity.category_count),
                    },
                    suggestions=[
                        "尝试按兴趣探索更多元的主题与题材",
                        "避免长时间停留在单一信息渠道",
                    ],
                )
            )

        return risks

    def _generate_risk_alert(
        self,
        risk_type: RiskType,
        severity: int,
        evidence: Dict[str, Any]
    ) -> RiskAlert:
        """
        生成单个风险警报
        """
        severity = int(np.clip(severity, 1, 5))

        templates = {
            RiskType.ECHO_CHAMBER: {
                "brief": "存在信息茧房倾向",
                "detail": "内容来源或主题过于集中，且相似内容占比较高。",
                "impact": "可能导致视角收窄与判断偏差。",
                "suggestions": ["扩展不同领域信息源", "主动阅读与既有偏好相反的观点"],
            },
            RiskType.TOXIC_CONTENT: {
                "brief": "存在高刺激/高负面负荷倾向（实验性提示）",
                "detail": "高负面情绪或高重复度负向内容暴露较多。",
                "impact": "可能增加情绪负担并干扰阅读消化节奏。",
                "suggestions": ["适当减少连续浏览高负面内容", "穿插轻松、中性或深度解析类内容以缓冲情绪"],
            },
            RiskType.TIME_WASTE: {
                "brief": "存在浏览节奏失衡倾向（实验性提示）",
                "detail": "深夜浏览偏多或切换较为碎片化。",
                "impact": "可能影响专注消化与作息休息。",
                "suggestions": ["为深入阅读留出整块时间", "给睡前浏览设置轻松的休息缓冲"],
            },
            RiskType.EMOTION_POLLUTION: {
                "brief": "存在情绪负荷偏高倾向（实验性提示）",
                "detail": "负面内容比例偏高。",
                "impact": "可能导致焦虑、疲惫等负面体验。",
                "suggestions": ["适度减少高负面信息源暴露", "增加中性或温和积极内容以平衡负荷"],
            },
            RiskType.CONTENT_MONOTONY: {
                "brief": "内容结构单一",
                "detail": "类别多样性不足。",
                "impact": "信息面较窄，视角相对单一。",
                "suggestions": ["尝试跨题材阅读与探索", "减少长时间停留在单一类别"],
            },
            RiskType.EXCESSIVE_ENTERTAINMENT: {
                "brief": "内容结构偏重单一休闲类别（实验性提示）",
                "detail": "娱乐/休闲类占比高于均衡参考值；休闲本身无好坏之分。",
                "impact": "可能减少其他题材与深度内容的接触机会。",
                "suggestions": ["按兴趣穿插不同题材与长文阅读", "结合节奏需要保留从容的深度浏览时段"],
            },
        }

        tpl = templates.get(risk_type, {
            "brief": "发现潜在风险",
            "detail": "检测到异常模式。",
            "impact": "建议及时调整信息摄取策略。",
            "suggestions": ["关注近期行为变化", "适度调整内容结构"],
        })

        return self._build_alert(
            risk_type=risk_type,
            severity=severity,
            brief_description=tpl["brief"],
            detailed_description=tpl["detail"],
            impact_analysis=tpl["impact"],
            key_statistics=evidence or {},
            suggestions=list(tpl["suggestions"]),
        )


    # ==================== 私有方法：建议生成 ====================

    def _generate_suggestions(
        self,
        metrics: EvaluationMetrics,
        risks: List[RiskAlert]
    ) -> List[str]:
        """
        生成改进建议
        """
        merged: List[str] = []
        seen = set()

        def add_suggestion(text: str) -> None:
            t = str(text).strip()
            if t and t not in seen:
                seen.add(t)
                merged.append(t)

        sorted_risk = sorted(risks, key=lambda r: r.severity, reverse=True)
        for risk in sorted_risk:
            for s in risk.suggestions:
                add_suggestion(s)

        if not merged:
            if metrics.diversity.category_diversity_score < 0.5:
                add_suggestion("尝试增加跨题材摄入，平衡单一类别连续浏览的节奏。")
            if metrics.sentiment_health.negative_ratio > 0.35:
                add_suggestion("适度减少高负面信息源暴露，穿插中性与温和积极内容。")
            if metrics.content_quality.entertainment_ratio > 0.45:
                add_suggestion("（实验性提示）若希望信息饮食更均衡，可按兴趣搭配不同题材与深度阅读。")
            if (
                metrics.time_allocation.off_hour_waste_ratio is not None
                and metrics.time_allocation.off_hour_waste_ratio > 0.35
            ):
                add_suggestion("深夜浏览占比较高，可适当留出睡前缓冲并保持从容的阅读节奏。")

        if not merged:
            add_suggestion("当前信息摄取结构总体稳定，建议每周复盘一次并保持多样化输入。")

        return merged

    def _generate_category_suggestions(self, df: pd.DataFrame) -> List[str]:
        """
        生成类别平衡建议
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty or "category" not in df.columns:
            return []

        category = self._normalize_existing_column(df, "category")
        ratio = category.value_counts(normalize=True)

        suggestions: List[str] = []
        if float(ratio.get("learning", 0.0)) < 0.20:
            suggestions.append("学习/知识类当前占比较少（实验性参考），如有感兴趣的新领域可适度探索。")
        if float(ratio.get("news", 0.0)) < 0.10:
            suggestions.append("新闻资讯类输入较少，可按需要关注多元可靠的信息源。")
        if float(ratio.get("tools", 0.0)) < 0.10:
            suggestions.append("工具/指南类内容较少，可按实际需求补充参考资料。")
        if float(ratio.get("entertainment", 0.0)) > 0.45:
            suggestions.append("休闲娱乐类占比偏高（实验性参考），可按兴趣穿插纪实、评论、科普或长文以丰富结构。")

        if not suggestions:
            suggestions.append("当前类别结构相对均衡，保持多元且从容的阅读节奏即可。")

        return suggestions


    def _generate_time_management_suggestions(self, df: pd.DataFrame) -> List[str]:
        """
        生成浏览节奏与时间分配建议
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return []

        try:
            time_info = self._analyze_time_allocation(df)
        except Exception:
            return ["缺少可用时间数据，建议补充 timestamp/visit_time/ts 后再分析。"]

        suggestions: List[str] = []

        off_ratio = float(time_info.get("off_hour_waste_ratio", 0.0))
        frag_raw = time_info.get("fragmentation_score")
        frag = None if frag_raw is None else float(frag_raw)
        late_night_ent = float(time_info.get("late_night_entertainment_duration", 0.0))
        peak_eff_raw = time_info.get("peak_hour_efficiency")
        peak_eff = None if peak_eff_raw is None else float(peak_eff_raw)

        if off_ratio > self._get_threshold("time_waste_off_hour_warning"):
            suggestions.append("深夜时段浏览偏高，建议 23:00 后留出休息缓冲。")
        if frag is not None and frag > self._get_threshold("time_waste_fragment_warning"):
            suggestions.append("单次浏览间隔较短、切换偏频繁（实验性参考），如想更好消化内容可留出 20-30 分钟阅读块。")
        if late_night_ent > self._get_threshold("time_waste_late_night_warning_hours"):
            suggestions.append("深夜休闲浏览估算偏多（实验性参考），可为睡前留出屏幕冷却时间。")
        if peak_eff is not None and peak_eff < 0.4:
            suggestions.append("（实验性参考）白天时段深度/资讯类占比相对较少，可根据自己的精力节奏安排想仔细消化的话题。")

        if not suggestions:
            suggestions.append("当前浏览节奏较为平稳，继续保持适合自己的消化频率即可。")

        return suggestions


    # ==================== 核心公共方法 ====================

    def _determine_health_level(self, overall_score: float) -> HealthLevel:
        """根据综合分数映射健康等级。"""
        if overall_score >= 90:
            return HealthLevel.EXCELLENT
        if overall_score >= 75:
            return HealthLevel.GOOD
        if overall_score >= 60:
            return HealthLevel.FAIR
        if overall_score >= 40:
            return HealthLevel.WARNING
        return HealthLevel.CRITICAL

    def _build_metrics(
        self,
        processed_df: pd.DataFrame,
        category_diversity_score: float,
        content_diversity_score: Optional[float],
        content_quality_score: float,
        sentiment_health_score: float,
        time_alloc: Dict[str, Any],
        content_diversity_details: Optional[Dict[str, Any]] = None,
    ) -> EvaluationMetrics:
        """将各维度计算结果组装为 EvaluationMetrics。"""
        category_counts = self._normalize_existing_column(processed_df, "category").value_counts()
        sentiment_counts = self._normalize_existing_column(processed_df, "sentiment").value_counts()
        polarity_series = (
            _coerce_numeric_series_no_bool(processed_df["polarity"])
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
        )

        # 1) DiversityMetrics
        content_div_details = content_diversity_details if isinstance(content_diversity_details, dict) else {}
        category_distribution = {str(k): int(v) for k, v in category_counts.to_dict().items()}
        category_ratios = (category_counts / category_counts.sum()).tolist() if len(category_counts) > 0 else []
        category_entropy = calculate_shannon_entropy(category_ratios)

        if len(category_counts) > 0:
            dominant_category = str(category_counts.index[0])
            dominant_category_ratio = float(category_counts.iloc[0] / category_counts.sum())
        else:
            dominant_category = "other"
            dominant_category_ratio = 0.0

        raw_avg_similarity = content_div_details.get("avg_similarity")
        raw_duplicate_ratio = content_div_details.get("duplicate_ratio")
        raw_cluster_count = content_div_details.get("cluster_count")
        diversity_metrics = DiversityMetrics(
            category_diversity_score=float(category_diversity_score),
            category_count=int(len(category_counts)),
            category_entropy=float(category_entropy),
            dominant_category=dominant_category,
            dominant_category_ratio=float(dominant_category_ratio),
            content_diversity_score=None if content_diversity_score is None else float(content_diversity_score),
            avg_similarity=None if raw_avg_similarity is None else float(raw_avg_similarity),
            duplicate_ratio=None if raw_duplicate_ratio is None else float(raw_duplicate_ratio),
            cluster_count=None if raw_cluster_count is None else int(raw_cluster_count),
            category_distribution=category_distribution,
            similarity_distribution=list(content_div_details.get("similarity_distribution", [])),
        )

        # 2) SentimentHealthMetrics
        total_sent = max(len(processed_df), 1)
        positive_ratio = float(sentiment_counts.get("positive", 0) / total_sent)
        negative_ratio = float(sentiment_counts.get("negative", 0) / total_sent)
        neutral_ratio = float(sentiment_counts.get("neutral", 0) / total_sent)

        polarity_mean = float(polarity_series.mean()) if not polarity_series.empty else 0.0
        polarity_std = float(polarity_series.std()) if len(polarity_series) >= 2 else 0.0
        extreme_emotion_count = int((polarity_series.abs() >= 0.8).sum()) if not polarity_series.empty else 0

        sentiment_metrics = SentimentHealthMetrics(
            sentiment_health_score=float(sentiment_health_score),
            positive_ratio=positive_ratio,
            negative_ratio=negative_ratio,
            neutral_ratio=neutral_ratio,
            polarity_mean=polarity_mean,
            polarity_std=polarity_std,
            extreme_emotion_count=extreme_emotion_count,
            sentiment_distribution={str(k): int(v) for k, v in sentiment_counts.to_dict().items()},
            polarity_values=polarity_series.tolist(),
        )

        # 3) ContentQualityMetrics
        category_ratio_map = (category_counts / category_counts.sum()).to_dict() if len(category_counts) > 0 else {}
        content_metrics = ContentQualityMetrics(
            content_quality_score=float(content_quality_score),
            weighted_quality_score=float(content_quality_score),
            learning_ratio=float(category_ratio_map.get("learning", 0.0)),
            news_ratio=float(category_ratio_map.get("news", 0.0)),
            tools_ratio=float(category_ratio_map.get("tools", 0.0)),
            entertainment_ratio=float(category_ratio_map.get("entertainment", 0.0)),
            social_ratio=float(category_ratio_map.get("social", 0.0)),
            shopping_ratio=float(category_ratio_map.get("shopping", 0.0)),
            other_ratio=float(category_ratio_map.get("other", 0.0)),
            category_time_distribution={str(k): float(v) for k, v in category_ratio_map.items()},
            category_weights={},
        )

        # 4) TimeAllocationMetrics
        t_score_val = time_alloc.get("time_allocation_score")
        peak_eff_val = time_alloc.get("peak_hour_efficiency")
        off_val = time_alloc.get("off_hour_waste_ratio")
        frag_val = time_alloc.get("fragmentation_score")
        avg_sess_val = time_alloc.get("avg_session_duration")
        low_eff_val = time_alloc.get("low_efficiency_duration")
        late_night_val = time_alloc.get("late_night_entertainment_duration")
        time_metrics = TimeAllocationMetrics(
            time_allocation_score=None if t_score_val is None else float(t_score_val),
            peak_hour_efficiency=None if peak_eff_val is None else float(peak_eff_val),
            off_hour_waste_ratio=None if off_val is None else float(off_val),
            fragmentation_score=None if frag_val is None else float(frag_val),
            avg_session_duration=None if avg_sess_val is None else float(avg_sess_val),
            low_efficiency_duration=None if low_eff_val is None else float(low_eff_val),
            late_night_entertainment_duration=None if late_night_val is None else float(late_night_val),
            category_time_ratios={
                str(k): float(v) for k, v in time_alloc.get("category_time_ratios", {}).items()
            },
            hourly_distribution={
                int(k): int(v) for k, v in time_alloc.get("hourly_distribution", {}).items()
            },
            weekday_distribution={
                str(k): int(v) for k, v in time_alloc.get("weekday_distribution", {}).items()
            },
        )

        raw_dimension_scores: Dict[str, Optional[float]] = {
            "diversity": float(diversity_metrics.category_diversity_score),
            "sentiment_health": float(sentiment_metrics.sentiment_health_score),
            "content_quality": float(content_metrics.content_quality_score),
            "time_allocation": time_metrics.time_allocation_score,
        }
        measured_scores = {k: v for k, v in raw_dimension_scores.items() if v is not None}
        active_weights = {k: self.config.weights.get(k, 0.0) for k in measured_scores}
        weight_sum = math.fsum(active_weights.values())
        if not math.isfinite(weight_sum) or weight_sum <= 0:
            raise ValueError("已测维度权重之和必须是有限正数")
        norm_weights = {k: w / weight_sum for k, w in active_weights.items()}
        overall_score = float(weighted_average(measured_scores, norm_weights) * 100)

        return EvaluationMetrics(
            diversity=diversity_metrics,
            sentiment_health=sentiment_metrics,
            content_quality=content_metrics,
            time_allocation=time_metrics,
            overall_score=overall_score,
            dimension_weights=self.config.weights.copy(),
        )

    def _build_recommendations(
        self,
        processed_df: pd.DataFrame,
        metrics: EvaluationMetrics,
        risk_alerts: List[RiskAlert],
    ) -> Recommendations:
        """将建议文本按风险优先级归类为结构化 Recommendations。"""
        suggestion_texts = self._generate_suggestions(metrics, risk_alerts)
        category_suggestions = self._generate_category_suggestions(processed_df)
        time_suggestions = self._generate_time_management_suggestions(processed_df)

        recommendations = Recommendations()

        for text in suggestion_texts:
            rec = ActionableRecommendation(
                action=text,
                reason="基于风险识别自动生成",
                difficulty=Difficulty.EASY,
                expected_improvement=0.10,
            )

            matched_priority = None
            for risk in sorted(risk_alerts, key=lambda r: r.severity, reverse=True):
                if text in risk.suggestions:
                    matched_priority = risk.priority
                    break

            if matched_priority == Priority.URGENT:
                recommendations.urgent_recommendations.append(rec)
            elif matched_priority == Priority.IMPORTANT:
                recommendations.important_recommendations.append(rec)
            else:
                recommendations.normal_recommendations.append(rec)

        recommendations.category_balance.specific_content_suggestions = category_suggestions
        recommendations.time_management.time_slot_adjustments = time_suggestions

        return recommendations

    def _build_report_metadata(self, raw_df: pd.DataFrame, processed_df: pd.DataFrame) -> ReportMetadata:
        """构建报告元信息，统一处理时间范围与兜底逻辑。"""
        if "timestamp" in processed_df.columns and not processed_df["timestamp"].empty:
            start_date = pd.to_datetime(processed_df["timestamp"], errors="coerce").min()
            end_date = pd.to_datetime(processed_df["timestamp"], errors="coerce").max()
        else:
            start_date = datetime.now()
            end_date = datetime.now()

        if pd.isna(start_date):
            start_date = datetime.now()
        if pd.isna(end_date):
            end_date = datetime.now()

        time_span_days = max((end_date.date() - start_date.date()).days + 1, 1)

        return ReportMetadata(
            start_date=start_date,
            end_date=end_date,
            total_records=int(len(raw_df)),
            valid_records=int(len(processed_df)),
            time_span_days=int(time_span_days),
            generated_at=datetime.now(),
            evaluator_version="0.1.0",
            config_info=self.config.to_dict(),
        )

    def _compute_quick_dimension_scores(self, processed_df: pd.DataFrame) -> Dict[str, Optional[float]]:
        """计算快速评估四维分数（0-1）；缺失时间列时 time_allocation 返回 None，绝不用相似度伪造时间分。"""
        category_norm = self._normalize_existing_column(processed_df, "category")
        sentiment_norm = self._normalize_existing_column(processed_df, "sentiment")

        category_counts = category_norm.value_counts()
        category_probs = (category_counts / category_counts.sum()).tolist()
        entropy = calculate_shannon_entropy(category_probs)
        max_entropy = np.log2(len(category_probs)) if len(category_probs) > 1 else 1.0
        diversity_score = float(entropy / max_entropy) if max_entropy > 0 else 0.0
        diversity_score = float(np.clip(diversity_score, 0.0, 1.0))

        negative_ratio = float((sentiment_norm == "negative").mean())
        sentiment_health_score = float(np.clip(1.0 - negative_ratio, 0.0, 1.0))

        # 实验性跨题材中性指标：不按题材高低打分，改用均衡度与新颖度（1 - 平均相似度）。
        variety_score = float(np.clip(entropy / 2.0, 0.0, 1.0))
        sim_series = (
            _coerce_numeric_series_no_bool(processed_df["similarity"])
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .clip(0.0, 1.0)
            if "similarity" in processed_df.columns
            else pd.Series([], dtype=float)
        )
        if not sim_series.empty:
            novelty_score = float(np.clip(1.0 - float(sim_series.mean()), 0.0, 1.0))
            content_quality_score = float(np.clip(0.4 + 0.35 * novelty_score + 0.25 * variety_score, 0.0, 1.0))
        else:
            content_quality_score = float(np.clip(0.4 + 0.6 * variety_score, 0.0, 1.0))

        time_allocation_score: Optional[float] = None
        if "timestamp" in processed_df.columns and processed_df["timestamp"].notna().any():
            time_allocation_score = float(self._analyze_time_allocation(processed_df)["time_allocation_score"])

        return {
            "diversity": diversity_score,
            "sentiment_health": sentiment_health_score,
            "content_quality": content_quality_score,
            "time_allocation": time_allocation_score,
        }

    def evaluate(
        self,
        df: pd.DataFrame,
        time_range: Optional[Tuple[str, str]] = None,
        detailed: bool = True
    ) -> EvaluationReport:
        """
        执行完整评估并返回结构化 EvaluationReport。

        参数:
            df: 已包含 category / sentiment / polarity / similarity 等字段的结果表
            time_range: 可选时间过滤区间 (start, end)
            detailed: 是否预留详细分析结构
        """
        if not self._validate_dataframe(df):
            raise TypeError("数据无效，无法评估")

        processed_df = self._preprocess_data(df)
        processed_df = self._filter_by_time_range(processed_df, time_range=time_range)
        min_records = int(self.config.min_records)
        if len(processed_df) < min_records:
            raise ValueError(
                f"时间范围过滤后有效样本不足：当前 {len(processed_df)} 条，至少需要 {min_records} 条"
            )
        if not processed_df["similarity"].notna().any():
            raise ValueError("时间范围过滤后缺乏有效的相似度测量值")

        category_diversity_score = self._calculate_category_diversity(df=processed_df)
        content_diversity_score, content_diversity_details = (
            self._calculate_content_diversity_with_details(df=processed_df)
        )
        content_quality_score = self._calculate_content_quality(df=processed_df)
        sentiment_health_score = self._calculate_sentiment_health(df=processed_df)
        if "timestamp" in processed_df.columns and processed_df["timestamp"].notna().any():
            time_alloc = self._analyze_time_allocation(df=processed_df)
        else:
            time_alloc = {
                "time_allocation_score": None,
                "peak_hour_efficiency": None,
                "off_hour_waste_ratio": None,
                "fragmentation_score": None,
                "avg_session_duration": None,
                "low_efficiency_duration": None,
                "late_night_entertainment_duration": None,
                "category_time_ratios": {},
                "hourly_distribution": {},
                "weekday_distribution": {},
            }

        metrics = self._build_metrics(
            processed_df=processed_df,
            category_diversity_score=category_diversity_score,
            content_diversity_score=content_diversity_score,
            content_quality_score=content_quality_score,
            sentiment_health_score=sentiment_health_score,
            time_alloc=time_alloc,
            content_diversity_details=content_diversity_details,
        )

        overall_score = float(metrics.overall_score)
        level = self._determine_health_level(overall_score)
        time_score_text = (
            f"{metrics.time_allocation.time_allocation_score * 100:.1f}"
            if metrics.time_allocation.time_allocation_score is not None
            else "N/A"
        )
        health_status = HealthStatus(
            level=level,
            score=round(overall_score, 2),
            justification=(
                f"综合评分 {overall_score:.1f}，"
                f"多样性 {metrics.diversity.category_diversity_score * 100:.1f}，"
                f"情感健康 {metrics.sentiment_health.sentiment_health_score * 100:.1f}，"
                f"内容质量 {metrics.content_quality.content_quality_score * 100:.1f}，"
                f"时间分配 {time_score_text}"
            )
        )

        risk_alerts = self._identify_risks(metrics)
        recommendations = self._build_recommendations(processed_df, metrics, risk_alerts)
        metadata = self._build_report_metadata(df, processed_df)

        report = EvaluationReport(
            metadata=metadata,
            health_status=health_status,
            metrics=metrics,
            risk_alerts=risk_alerts,
            detailed_analysis=None if not detailed else None,  # 先占位，后续再填详细分析
            recommendations=recommendations,
            trend_analysis=None,
        )

        self.last_report = report
        return report

    def quick_evaluate(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        执行轻量级快速评估，仅返回核心分数与样本信息。
        """
        self._validate_dataframe(df)
        processed_df = self._preprocess_data(df)

        dimension_scores = self._compute_quick_dimension_scores(processed_df)
        measured_scores = {k: v for k, v in dimension_scores.items() if v is not None}
        active_weights = {k: self.config.weights.get(k, 0.0) for k in measured_scores}
        try:
            weight_sum = math.fsum(active_weights.values())
        except OverflowError as exc:
            raise ValueError("已测维度权重之和必须是有限正数") from exc
        if not math.isfinite(weight_sum) or weight_sum <= 0:
            raise ValueError("已测维度权重之和必须是有限正数")
        norm_weights = {k: w / weight_sum for k, w in active_weights.items()}
        overall_0_1 = weighted_average(measured_scores, norm_weights)
        overall_score = round(overall_0_1 * 100, 2)

        level = self._determine_health_level(overall_score).value

        return {
            "overall_score": overall_score,
            "health_level": level,
            "dimension_scores": {
                "diversity": round(dimension_scores["diversity"] * 100, 2),
                "sentiment_health": round(dimension_scores["sentiment_health"] * 100, 2),
                "content_quality": round(dimension_scores["content_quality"] * 100, 2),
                "time_allocation": (
                    None
                    if dimension_scores["time_allocation"] is None
                    else round(dimension_scores["time_allocation"] * 100, 2)
                ),
            },
            "sample_info": {
                "total_records": int(len(df)),
                "valid_records": int(len(processed_df)),
            },
        }

    # ==================== 批量和对比分析 ====================

    def batch_evaluate(
        self,
        df: pd.DataFrame,
        group_by: str = "date"
    ) -> pd.DataFrame:
        """
        批量评估（按时间段分组）
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            raise ValueError("df 为空，无法批量评估")

        working_df = df.copy()

        if group_by == "date":
            if "date" not in working_df.columns:
                working_df = self._attach_timestamp_column(working_df)
                if "timestamp" not in working_df.columns:
                    raise ValueError("按 date 分组需要 date 或可解析时间列（timestamp/visit_time/ts）")
                working_df = working_df.dropna(subset=["timestamp"]).copy()
                working_df["date"] = working_df["timestamp"].dt.date.astype(str)
            else:
                working_df["date"] = working_df["date"].astype(str)
            key_col = "date"
        else:
            if group_by not in working_df.columns:
                raise ValueError(f"group_by 列不存在: {group_by}")
            key_col = group_by

        rows: List[Dict[str, Any]] = []
        min_records = int(self.config.min_records)

        for key, group_df in working_df.groupby(key_col):
            if len(group_df) < min_records:
                logger.warning(f"分组 {key} 样本不足（{len(group_df)} < {min_records}），跳过")
                continue

            try:
                result = self.quick_evaluate(group_df)
                rows.append(self._build_score_row(result, id_key="period", id_value=key))
            except Exception as e:
                logger.error(
                    "分组评估失败: group_ref=%s error_type=%s",
                    _safe_identifier_reference(key),
                    type(e).__name__,
                )

        trend_df = pd.DataFrame(rows)
        if trend_df.empty:
            return trend_df

        trend_df = trend_df.sort_values(by="period").reset_index(drop=True)
        return trend_df

    def compare_users(
        self,
        user_data: Dict[str, pd.DataFrame]
    ) -> Dict[str, Any]:
        """
        对比多个用户的信息摄取质量
        """
        if not isinstance(user_data, dict) or not user_data:
            raise ValueError("user_data 必须是非空 dict，格式 {user_id: DataFrame}")

        rankings: List[Dict[str, Any]] = []
        failed_users: List[Dict[str, str]] = []

        for user_id, user_df in user_data.items():
            try:
                result = self.quick_evaluate(user_df)
                rankings.append(self._build_score_row(result, id_key="user_id", id_value=user_id))
            except Exception as e:
                failed_users.append({
                    "user_id": _safe_identifier_reference(user_id),
                    "error": f"evaluation failed ({type(e).__name__})",
                })
                logger.error(
                    "用户评估失败: user_ref=%s error_type=%s",
                    _safe_identifier_reference(user_id),
                    type(e).__name__,
                )

        rankings = sorted(rankings, key=lambda x: x["overall_score"], reverse=True)
        for idx, row in enumerate(rankings, start=1):
            row["rank"] = idx

        scores = [r["overall_score"] for r in rankings]
        summary = {
            "total_users": int(len(user_data)),
            "evaluated_users": int(len(rankings)),
            "failed_users": int(len(failed_users)),
            "average_score": float(np.mean(scores)) if scores else None,
            "best_user": rankings[0]["user_id"] if rankings else None,
            "worst_user": rankings[-1]["user_id"] if rankings else None,
        }

        return {
            "rankings": rankings,
            "summary": summary,
            "failed_users": failed_users,
        }


    # ==================== 可视化支持 ====================

    def get_visualization_data(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        准备可视化数据
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("df 必须是 pandas.DataFrame")
        if df.empty:
            return {
                "time_series": [],
                "category_distribution": {},
                "sentiment_distribution": {},
                "similarity_histogram": {},
                "hourly_distribution": {},
            }

        work = self._preprocess_data(df)

        category_distribution = (
            self._normalize_existing_column(work, "category").value_counts(normalize=True).to_dict()
            if "category" in work.columns else {}
        )
        sentiment_distribution = (
            self._normalize_existing_column(work, "sentiment").value_counts(normalize=True).to_dict()
            if "sentiment" in work.columns else {}
        )

        sim = (
            _coerce_numeric_series_no_bool(work["similarity"])
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .clip(0.0, 1.0)
            if "similarity" in work.columns
            else pd.Series(dtype=float)
        )
        similarity_histogram = {}
        if not sim.empty:
            bins = [0.0, 0.2, 0.4, 0.6, 0.8, 1.01]
            labels = ["0.0-0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0"]
            bucket = pd.cut(sim, bins=bins, labels=labels, include_lowest=True, right=False)
            similarity_histogram = {str(k): int(v) for k, v in bucket.value_counts().sort_index().to_dict().items()}

        hourly_distribution = {}
        time_series = []
        if "timestamp" in work.columns:
            valid = work.dropna(subset=["timestamp"]).copy()
            if not valid.empty:
                valid["hour"] = valid["timestamp"].dt.hour
                valid["date"] = valid["timestamp"].dt.date.astype(str)

                hourly_distribution = (
                    valid["hour"].value_counts().sort_index().to_dict()
                )

                daily = valid.groupby("date").agg(
                    count=("title", "count"),
                    avg_polarity=("polarity", "mean"),
                    avg_similarity=("similarity", "mean"),
                ).reset_index()
                time_series = daily.to_dict("records")

        return {
            "time_series": time_series,
            "category_distribution": {str(k): float(v) for k, v in category_distribution.items()},
            "sentiment_distribution": {str(k): float(v) for k, v in sentiment_distribution.items()},
            "similarity_histogram": similarity_histogram,
            "hourly_distribution": {int(k): int(v) for k, v in hourly_distribution.items()},
        }


    # ==================== 报告导出 ====================

    def export_report(
        self,
        report: EvaluationReport,
        output_path: str,
        format: str = "json"
    ) -> None:
        """
        导出评估报告，支持 json / markdown(md) / html 三种格式。
        """
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)

        fmt = format.strip().lower()

        if fmt == "json":
            report.to_json(str(output))
            return

        if fmt in {"markdown", "md"}:
            report.to_markdown(str(output), detailed=True)
            return

        if fmt == "html":
            data = _json_safe(report.to_dict())
            summary = report.get_summary()
            html_content = (
                "<!DOCTYPE html>\n"
                "<html lang='zh-CN'>\n"
                "<head><meta charset='UTF-8'><title>信息摄取质量评估报告</title></head>\n"
                "<body>\n"
                "<h1>信息摄取质量评估报告</h1>\n"
                "<h2>摘要</h2>\n"
                f"<pre>{escape(summary)}</pre>\n"
                "<h2>完整数据（JSON）</h2>\n"
                f"<pre>{escape(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))}</pre>\n"
                "</body>\n"
                "</html>\n"
            )
            _atomic_write_private_text(output, html_content)
            logger.info(f"HTML 报告已保存到: {output}")
            return

        raise ValueError("不支持的导出格式，请使用 json / markdown(md) / html")

    def generate_summary(self, report: EvaluationReport) -> str:
        """
        生成文字摘要
        """
        return report.get_summary()

    # ==================== 配置管理 ====================

    def update_config(self, config: Dict[str, Any]) -> None:
        """
        更新评估配置
        """
        if not isinstance(config, dict):
            raise TypeError("config 必须是 dict")

        current = EvaluatorConfig(
            min_records=int(self.config.min_records),
            thresholds=self.config.thresholds.copy(),
            weights=self.config.weights.copy(),
        )

        # 1) min_records
        if "min_records" in config:
            min_records = config["min_records"]
            if isinstance(min_records, bool) or not isinstance(min_records, int) or min_records <= 0:
                raise ValueError("min_records 必须是正整数")
            current.min_records = min_records

        # 2) thresholds
        if "thresholds" in config:
            thresholds = config["thresholds"]
            if not isinstance(thresholds, dict):
                raise TypeError("thresholds 必须是 dict")

            allowed_thresholds = set(DEFAULT_THRESHOLDS.keys())
            unknown_keys = set(thresholds.keys()) - allowed_thresholds
            if unknown_keys:
                raise ValueError(f"未知阈值配置项: {sorted(unknown_keys)}")

            for k, v in thresholds.items():
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise TypeError(f"thresholds['{k}'] 必须是数值")
                v = float(v)
                if not math.isfinite(v):
                    raise ValueError(f"thresholds['{k}'] 必须是有限数值")
                upper = 24.0 if k.endswith("_hours") else 1.0
                if v < 0.0 or v > upper:
                    raise ValueError(f"thresholds['{k}'] 必须在 [0,{upper:g}] 区间")
                current.thresholds[k] = v

        # 3) weights
        if "weights" in config:
            weights = config["weights"]
            if not isinstance(weights, dict):
                raise TypeError("weights 必须是 dict")

            required_keys = set(DEFAULT_WEIGHTS.keys())
            if set(weights.keys()) != required_keys:
                raise ValueError(f"weights 必须且只能包含: {sorted(required_keys)}")

            cleaned_weights = {}
            for k, v in weights.items():
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise TypeError(f"weights['{k}'] 必须是数值")
                v = float(v)
                if not math.isfinite(v) or v < 0:
                    raise ValueError(f"weights['{k}'] 必须是非负有限数值")
                cleaned_weights[k] = v

            try:
                total = math.fsum(cleaned_weights.values())
            except OverflowError as exc:
                raise ValueError("weights 总和必须是有限正数") from exc
            if not math.isfinite(total) or total <= 0:
                raise ValueError("weights 总和必须是有限正数")

            current.weights = {k: v / total for k, v in cleaned_weights.items()}

        self.config = current
        logger.info(f"评估配置已更新: {self.config.to_dict()}")

    def get_default_config(self) -> EvaluatorConfig:
        """
        获取默认配置

        返回默认阈值和权重
        """
        return EvaluatorConfig()


# ==================== 辅助函数 ====================

def calculate_shannon_entropy(distribution: List[float]) -> float:
    """
    计算香农熵，用于衡量类别分布是否均匀。
    熵越高，通常表示信息来源或内容结构越多样。
    """
    if not distribution:
        return 0.0

    entropy = 0.0

    for p in distribution:
        if p > 0:
            entropy -= p * np.log2(p)
    return entropy


def normalize_score(value: float, min_val: float, max_val: float) -> float:
    """
    标准化分数到 0-1 区间；拒绝布尔值与非有限值（NaN/Inf）。
    """
    if isinstance(value, bool) or isinstance(min_val, bool) or isinstance(max_val, bool):
        raise ValueError("normalize_score 参数不能是布尔值")
    val_f = float(value)
    min_f = float(min_val)
    max_f = float(max_val)
    if not (math.isfinite(val_f) and math.isfinite(min_f) and math.isfinite(max_f)):
        raise ValueError("normalize_score 参数必须是有限数值")
    if max_f < min_f:
        raise ValueError("max_val 不能小于 min_val")
    if max_f == min_f:  # 如果最大值和最小值相同
        return 0.0  # 无法归一化，直接返回 0

    normalized = (val_f - min_f) / (max_f - min_f)
    if not math.isfinite(normalized):
        raise ValueError("归一化结果非有限")
    if normalized < 0.0:
        return 0.0
    if normalized > 1.0:
        return 1.0

    return normalized


def weighted_average(scores: Dict[str, float], weights: Dict[str, float]) -> float:
    """
    计算加权平均；忽略零权重项避免 0.0 * NaN 污染，拒绝非零权重上的非有限或布尔值。
    """
    cleaned_weights: Dict[str, float] = {}
    for k, w in weights.items():
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            raise ValueError(f"权重 '{k}' 必须是有限数值")
        wf = float(w)
        if not math.isfinite(wf):
            raise ValueError(f"权重 '{k}' 必须是有限数值")
        cleaned_weights[k] = wf

    try:
        total_weight = math.fsum(cleaned_weights.values())
    except OverflowError as exc:
        raise ValueError("权重之和必须为 1") from exc

    if not math.isfinite(total_weight) or abs(total_weight - 1.0) > 1e-6:
        raise ValueError("权重之和必须为 1")

    terms: List[float] = []
    for key, score in scores.items():
        weight = cleaned_weights.get(key, 0.0)
        if weight == 0.0:
            continue
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError(f"分数 '{key}' 必须是有限数值")
        sf = float(score)
        if not math.isfinite(sf):
            raise ValueError(f"分数 '{key}' 必须是有限数值")
        terms.append(sf * weight)

    result = math.fsum(terms)
    if not math.isfinite(result):
        raise ValueError("加权平均结果非有限")
    return result



# ==================== 测试代码 / 端到端示例 ====================
if __name__ == "__main__":
    try:
        # ===== 路径配置 =====
        raw_input_path = "./utils/output/history_data.csv"   # 原始浏览记录
        result_csv_path = "./utils/output/result.csv"        # 构造后的完整结果
        report_json = "cache/evaluation_report.json"
        report_md = "cache/evaluation_report.md"
        report_html = "cache/evaluation_report.html"

        # ===== 读取原始数据 =====
        raw_df = pd.read_csv(raw_input_path)
        logger.info(f"已加载原始数据: {raw_input_path}, 共 {len(raw_df)} 条")

        # ===== 初始化三个分析器 =====
        sentiment_analyzer = SentimentAnalyzer(use_bert=False)  # 可按需传 model_path/use_bert
        sentiment_analyzer.load_model('./models/sentiment_model_bert')
        content_classifier = ContentClassifier(model_path="./models/classifier_model.pkl")
        similarity_analyzer = SimilarityAnalyzer()

        # ===== 构造 category =====
        df1 = content_classifier.batch_predict(raw_df)

        # ===== 构造 sentiment / polarity =====
        df2 = sentiment_analyzer.batch_predict(df1, text_column="title", include_emotions=False)

        # ===== 构造 similarity =====
        df3 = similarity_analyzer.batch_calculate_similarity(df2, text_column="title")
        if "similarity" not in df3.columns:
            if "similarity_to_previous" in df3.columns:
                df3["similarity"] = df3["similarity_to_previous"]
            else:
                raise ValueError(
                    "相似度分析未生成 similarity 或 similarity_to_previous 列，不能伪造相似度测量"
                )

        # ===== 保存构造后的 result.csv =====
        Path(result_csv_path).parent.mkdir(parents=True, exist_ok=True)
        df3.to_csv(result_csv_path, index=False, encoding="utf-8-sig")
        logger.info(f"已生成完整结果文件: {result_csv_path}")

        # ===== 评估 =====
        evaluator = InformationQualityEvaluator(
            sentiment_analyzer=sentiment_analyzer,
            content_classifier=content_classifier,
            similarity_analyzer=similarity_analyzer
        )
        report = evaluator.evaluate(df3, detailed=True)

        # ===== 输出摘要 导出报告 =====
        print("\n" + "=" * 60)
        print(evaluator.generate_summary(report))
        print("=" * 60 + "\n")

        evaluator.export_report(report, report_json, format="json")
        evaluator.export_report(report, report_md, format="markdown")
        evaluator.export_report(report, report_html, format="html")

        logger.info("完整流程执行完成：构造 result.csv + 评估 + 报告导出")

    except FileNotFoundError as e:
        logger.error(f"文件不存在: {e}")
    except Exception as e:
        logger.exception(f"执行失败: {e}")
