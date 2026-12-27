# -*- coding: utf-8 -*-
"""
Markdown 构建与报告生成模块。

职责：
    1. 提供通用的 MarkdownBuilder，封装常见文档片段拼装能力；
    2. 基于评估结果对象生成结构化的健康评估报告。
"""
import errno
import html
import math
import os
import re
import secrets
from pathlib import Path
from typing import List, Dict, Any, Optional, TYPE_CHECKING

from utils.logger import setup_logger

logger = setup_logger(__name__, "../../logs/markdown_builder.log")

# 仅在类型检查阶段导入，避免运行时循环依赖。
if TYPE_CHECKING:
    from lsj.src.algorithms.evaluator import (
        EvaluationReport, HealthLevel, RiskAlert,
        ActionableRecommendation, DiversityMetrics,
        SentimentHealthMetrics, ContentQualityMetrics,
        TimeAllocationMetrics
    )


def _coerce_finite_float(value: Any, scale: float = 1.0) -> Optional[float]:
    """Convert value to a finite float (rejecting booleans); return None otherwise."""
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num):
        return None
    scaled = num * scale
    return scaled if math.isfinite(scaled) else None


def _fmt_num(value: Any, fmt: str = ".1f", *, scale: float = 1.0, fallback: str = "N/A") -> str:
    """Format a finite numeric value without emitting nan/inf or crashing on None/bool."""
    num = _coerce_finite_float(value, scale=scale)
    if num is None:
        return fallback
    if abs(num) >= 1e6:
        return f"{num:.2e}"
    return f"{num:{fmt}}"


def _fmt_pct(value: Any, fmt: str = ".1f", *, scale: float = 100.0, fallback: str = "N/A") -> str:
    """Format a ratio or percentage safely without appending '%' to missing values."""
    num = _coerce_finite_float(value, scale=scale)
    if num is None:
        return fallback
    if abs(num) >= 1e6:
        return f"{num:.2e}%"
    return f"{num:{fmt}}%"


def _sanitize_table_cell(value: Any) -> str:
    """Neutralize newlines, raw HTML tags, and unescaped pipes without double-escaping."""
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"(?<!\\)((?:\\\\)*)\|", r"\1\\|", text)


def escape_markdown_text(value: Any) -> str:
    """Render untrusted report text as a single Markdown text fragment."""
    text = html.escape(str(value), quote=False)
    text = text.replace("\\", "\\\\").replace("\r", " ").replace("\n", " ")
    return re.sub(r"([`*_{}\[\]()#+\-.!|>~])", r"\\\1", text)


def _fsync_directory(dir_path: Path) -> None:
    """Best-effort fsync of a directory entry on POSIX after atomic rename."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(str(dir_path), flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EPERM, errno.EACCES, errno.EROFS):
            raise
    finally:
        os.close(fd)


def _atomic_write_private_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Atomically write a private file (0o600 on POSIX) with fsync + dir fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        if os.name != "nt":
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        handle = os.fdopen(fd, "w", encoding=encoding, newline="")
        fd = -1
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_directory(path.parent)
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class MarkdownBuilder:
    """通用 Markdown 文本构建器，适合按步骤增量拼装文档。"""

    def __init__(self):
        self.lines: List[str] = []

    def add_line(self, text: str = "") -> "MarkdownBuilder":
        """添加一行"""
        self.lines.append(text)
        return self

    def add_heading(self, text: str, level: int = 1) -> "MarkdownBuilder":
        """添加标题"""
        self.lines.append(f"{'#' * level} {text}")
        self.lines.append("")
        return self

    def add_paragraph(self, text: str) -> "MarkdownBuilder":
        """添加段落"""
        self.lines.append(text)
        self.lines.append("")
        return self

    def add_bold(self, text: str) -> str:
        """粗体文本"""
        return f"**{text}**"

    def add_italic(self, text: str) -> str:
        """斜体文本"""
        return f"*{text}*"

    def add_code(self, text: str) -> str:
        """行内代码"""
        return f"`{text}`"

    def add_list_item(self, text: str, level: int = 0) -> "MarkdownBuilder":
        """添加列表项"""
        indent = "  " * level
        self.lines.append(f"{indent}- {text}")
        return self

    def add_numbered_item(self, text: str, number: int = 1) -> "MarkdownBuilder":
        """添加编号列表项"""
        self.lines.append(f"{number}. {text}")
        return self

    def add_table(self, headers: List[str], rows: List[List[Any]]) -> "MarkdownBuilder":
        """添加表格"""
        # 表头
        self.lines.append("| " + " | ".join(_sanitize_table_cell(h) for h in headers) + " |")
        # 分隔线
        self.lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        # 数据行
        for row in rows:
            self.lines.append("| " + " | ".join(_sanitize_table_cell(cell) for cell in row) + " |")
        self.lines.append("")
        return self

    def add_blockquote(self, text: str) -> "MarkdownBuilder":
        """添加引用块"""
        lines = text.split("\n")
        for line in lines:
            self.lines.append(f"> {line}")
        self.lines.append("")
        return self

    def add_code_block(self, code: str, language: str = "") -> "MarkdownBuilder":
        """添加代码块"""
        self.lines.append(f"```{language}")
        self.lines.append(code)
        self.lines.append("```")
        self.lines.append("")
        return self

    def add_horizontal_rule(self) -> "MarkdownBuilder":
        """添加分隔线"""
        self.lines.append("---")
        self.lines.append("")
        return self

    def add_badge(self, label: str, value: str, color: str = "blue") -> str:
        """生成本地纯文本 Markdown 徽章（避免外部追踪请求与未转义 alt 文本注入）。"""
        del color
        return f"**{escape_markdown_text(label)}**: {escape_markdown_text(value)}"

    def add_progress_bar(self, value: float, max_value: float = 100, width: int = 20) -> str:
        """生成进度条"""
        # 校验并裁剪进度条宽度，拒绝 bool 与非整数输入。
        if isinstance(width, bool) or not isinstance(width, int):
            return f"`{'░' * 20}` N/A"
        width = max(1, min(100, width))

        # 容错处理，拒绝 bool、非法上限值或非有限值，避免误导性满条。
        if isinstance(value, bool) or isinstance(max_value, bool):
            return f"`{'░' * width}` N/A"
        try:
            raw_value = float(value)
            raw_max = float(max_value)
        except (TypeError, ValueError, OverflowError):
            return f"`{'░' * width}` N/A"
        if not math.isfinite(raw_value) or not math.isfinite(raw_max) or raw_max <= 0:
            return f"`{'░' * width}` N/A"

        # 将值限制在合法范围内，防止进度条长度越界。
        safe_value = max(0.0, min(raw_value, raw_max))
        # 计算百分比与填充长度
        percentage = safe_value / raw_max
        filled = int(percentage * width)
        empty = width - filled
        bar = "█" * filled + "░" * empty
        value_text = f"{raw_value:.2e}" if abs(raw_value) >= 1e6 else f"{raw_value:.1f}"
        max_text = f"{raw_max:.2e}" if abs(raw_max) >= 1e6 else f"{raw_max:g}"
        # 使用裁剪后的数值计算填充长度，但显示原始值，便于发现异常输入。
        return f"`{bar}` {value_text}/{max_text}"

    def build(self) -> str:
        """构建最终的 Markdown 文本"""
        return "\n".join(self.lines)

    def save(self, filepath: str) -> None:
        """原子、私密保存到文件"""
        _atomic_write_private_text(Path(filepath), self.build(), encoding="utf-8")
        logger.info(f"MarkdownBuilder 已保存文件: {filepath}")


class ReportMarkdownGenerator:
    """将评估结果对象渲染为可阅读的 Markdown 报告。"""

    def __init__(self):
        self.md = MarkdownBuilder()

    def generate(self, report: 'EvaluationReport', detailed: bool = True) -> str:
        """
        生成完整的 Markdown 报告

        参数:
            report: 评估报告对象
            detailed: 是否包含详细分析

        返回:
            str: Markdown 文本
        """
        self.md = MarkdownBuilder()  # 每次生成都重新初始化，避免复用实例时内容串联。

        # 1. 标题和元信息
        self._add_header(report)

        # 2. 执行摘要
        self._add_executive_summary(report)

        # 3. 健康状态
        self._add_health_status(report)

        # 4. 核心指标
        self._add_metrics(report)

        # 5. 风险警报
        self._add_risk_alerts(report)

        # 6. 详细分析（可选）
        if detailed and report.detailed_analysis:
            self._add_detailed_analysis(report)

        # 7. 改进建议
        self._add_recommendations(report)

        # 8. 趋势分析（如果有）
        if report.trend_analysis:
            self._add_trend_analysis(report)

        # 9. 附录
        self._add_appendix(report)

        return self.md.build()

    def save(self, report: 'EvaluationReport', filepath: str, detailed: bool = True) -> None:
        """
        生成并保存 Markdown 报告

        参数:
            report: 评估报告对象
            filepath: 保存路径
            detailed: 是否包含详细分析
        """
        content = self.generate(report, detailed)
        _atomic_write_private_text(Path(filepath), content, encoding="utf-8")
        logger.info(f"Markdown 报告已保存: {filepath}")

    # ==================== 私有方法：各部分生成 ====================

    def _add_header(self, report: 'EvaluationReport') -> None:
        """添加标题和元信息"""
        self.md.add_heading("📊 信息摄取质量评估报告", level=1)
        self.md.add_paragraph(
            f"**评估时间范围**: {report.metadata.start_date.strftime('%Y-%m-%d')} "
            f"至 {report.metadata.end_date.strftime('%Y-%m-%d')} "
            f"（共 {report.metadata.time_span_days} 天）"
        )
        # 防御性处理：当 total_records 为 0 或缺失时显示 N/A，避免除零或虚构 0.0%。
        raw_total = report.metadata.total_records
        raw_valid = report.metadata.valid_records
        total_num = _coerce_finite_float(raw_total)
        valid_num = _coerce_finite_float(raw_valid)
        total_display = _fmt_num(total_num, ".0f")
        valid_display = _fmt_num(valid_num, ".0f")
        valid_rate = (
            (valid_num / total_num * 100.0)
            if (total_num is not None and valid_num is not None and total_num > 0)
            else None
        )
        self.md.add_paragraph(
            f"**数据统计**: 总记录 {total_display} 条，"
            f"有效记录 {valid_display} 条 "
            f"（有效率 {_fmt_pct(valid_rate, '.1f', scale=1.0)}）"
        )
        self.md.add_paragraph(
            f"**生成时间**: {report.metadata.generated_at.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        self.md.add_horizontal_rule()

    def _add_appendix(self, report: 'EvaluationReport') -> None:
        """添加附录"""
        self.md.add_heading("📎 附录", level=2)
        self.md.add_heading("评分标准", level=3)
        self.md.add_paragraph("**健康等级划分**:")
        self.md.add_list_item("优秀: 90-100 分")
        self.md.add_list_item("良好: 75-89 分")
        self.md.add_list_item("一般: 60-74 分")
        self.md.add_list_item("警告: 40-59 分")
        self.md.add_list_item("危险: 0-39 分")
        self.md.add_line()
        self.md.add_paragraph("**维度权重配置**:")
        for dimension, weight in report.metrics.dimension_weights.items():
            self.md.add_list_item(f"{escape_markdown_text(dimension)}: {_fmt_pct(weight, '.0f')}")
        self.md.add_line()
        # 补充使用说明，强调该报告用于行为分析而非医学诊断。
        self.md.add_paragraph("**说明**:")
        self.md.add_list_item("本报告用于行为模式与信息摄取结构分析，不构成医疗或心理诊断建议。")
        self.md.add_list_item("建议结合长期趋势观察，不建议仅凭单周期结果做重大决策。")
        self.md.add_line()
        self.md.add_horizontal_rule()
        self.md.add_paragraph(
            f"_报告生成完成于 {report.metadata.generated_at.strftime('%Y-%m-%d %H:%M:%S')}_"
        )

    def _add_executive_summary(self, report: 'EvaluationReport') -> None:
        """添加执行摘要"""
        self.md.add_heading("📋 执行摘要", level=2)

        # 通过颜色徽章快速传达整体健康等级。
        level_color = self._get_health_level_color(report.health_status.level)
        badge = self.md.add_badge("健康等级", report.health_status.level.value, level_color)
        self.md.add_paragraph(badge)

        # 将综合得分转为可视化条形表示，便于快速感知高低。
        score_bar = self.md.add_progress_bar(report.health_status.score, 100)
        self.md.add_paragraph(f"**综合得分**: {score_bar}")

        # 执行摘要只保留最值得优先关注的结论。
        self.md.add_paragraph("**关键发现**:")
        findings = self._generate_key_findings(report)
        for finding in findings:
            self.md.add_list_item(finding)

        self.md.add_line()
        self.md.add_horizontal_rule()

    def _add_health_status(self, report: 'EvaluationReport') -> None:
        """添加健康状态"""
        self.md.add_heading("🏥 健康状态", level=2)

        level_emoji = self._get_health_level_emoji(report.health_status.level)
        self.md.add_paragraph(
            f"{level_emoji} **等级**: {escape_markdown_text(report.health_status.level.value)} | "
            f"**分数**: {_fmt_num(report.health_status.score, '.1f')}/100"
        )

        self.md.add_blockquote(escape_markdown_text(report.health_status.justification))
        self.md.add_horizontal_rule()

    def _add_metrics(self, report: 'EvaluationReport') -> None:
        """添加核心指标"""
        self.md.add_heading("📈 核心指标", level=2)
        self.md.add_heading("指标总览", level=3)

        headers = ["维度", "得分", "状态", "说明"]
        rows = [
            [
                "多样性",
                _fmt_num(report.metrics.diversity.category_diversity_score, ".1f", scale=100),
                self._get_score_status(report.metrics.diversity.category_diversity_score),
                f"类别数: {report.metrics.diversity.category_count}"
            ],
            [
                "情感健康",
                _fmt_num(report.metrics.sentiment_health.sentiment_health_score, ".1f", scale=100),
                self._get_score_status(report.metrics.sentiment_health.sentiment_health_score),
                f"积极比例: {_fmt_pct(report.metrics.sentiment_health.positive_ratio, '.1f')}"
            ],
            [
                "内容质量",
                _fmt_num(report.metrics.content_quality.content_quality_score, ".1f", scale=100),
                self._get_score_status(report.metrics.content_quality.content_quality_score),
                f"学习占比: {_fmt_pct(report.metrics.content_quality.learning_ratio, '.1f')}"
            ],
            [
                "时间分配",
                _fmt_num(report.metrics.time_allocation.time_allocation_score, ".1f", scale=100),
                self._get_score_status(report.metrics.time_allocation.time_allocation_score),
                f"碎片化: {_fmt_pct(report.metrics.time_allocation.fragmentation_score, '.1f')}"
            ]
        ]

        self.md.add_table(headers, rows)

        # 先给出总览，再展开各维度细节，符合报告阅读习惯。
        self._add_diversity_metrics(report.metrics.diversity)
        self._add_sentiment_metrics(report.metrics.sentiment_health)
        self._add_content_quality_metrics(report.metrics.content_quality)
        self._add_time_allocation_metrics(report.metrics.time_allocation)

        self.md.add_horizontal_rule()

    def _add_diversity_metrics(self, diversity: 'DiversityMetrics') -> None:
        """添加多样性指标详情"""
        self.md.add_heading("🎨 多样性分析", level=3)

        self.md.add_paragraph("**类别分布**:")

        if diversity.category_distribution:
            sorted_categories = sorted(
                diversity.category_distribution.items(),
                key=lambda x: (_coerce_finite_float(x[1]) if _coerce_finite_float(x[1]) is not None else -math.inf),
                reverse=True
            )

            valid_counts = [
                c for c in (_coerce_finite_float(v) for v in diversity.category_distribution.values())
                if c is not None and c >= 0
            ]
            total = sum(valid_counts) if valid_counts else 0.0
            for category, count in sorted_categories:
                count_num = _coerce_finite_float(count)
                ratio = (count_num / total * 100.0) if (count_num is not None and total > 0) else None
                bar = self.md.add_progress_bar(ratio, 100, width=15)
                safe_category = escape_markdown_text(category)
                count_display = _fmt_num(count_num, ".0f")
                self.md.add_list_item(
                    f"{safe_category}: {count_display} 条 ({_fmt_pct(ratio, '.1f', scale=1.0)}) {bar}"
                )

        self.md.add_line()

        self.md.add_paragraph("**关键指标**:")
        self.md.add_list_item(
            f"类别多样性: {_fmt_num(diversity.category_diversity_score, '.2f')} "
            f"(香农熵: {_fmt_num(diversity.category_entropy, '.2f')})"
        )
        content_div_text = _fmt_num(diversity.content_diversity_score, ".2f", fallback="不可用")
        avg_sim_text = _fmt_num(diversity.avg_similarity, ".2f", fallback="不可用")
        dup_ratio_text = _fmt_pct(diversity.duplicate_ratio, ".1f", fallback="不可用")
        cluster_text = (
            f"{diversity.cluster_count}"
            if diversity.cluster_count is not None and not isinstance(diversity.cluster_count, bool)
            else "不可用"
        )
        self.md.add_list_item(f"内容多样性: {content_div_text}")
        self.md.add_list_item(f"平均相似度: {avg_sim_text}")
        self.md.add_list_item(f"重复内容比例: {dup_ratio_text}")
        self.md.add_list_item(f"聚类数量: {cluster_text}")

        self.md.add_line()

    def _add_sentiment_metrics(self, sentiment: 'SentimentHealthMetrics') -> None:
        """添加情感健康指标详情"""
        self.md.add_heading("😊 情感健康分析", level=3)

        self.md.add_paragraph("**情感分布**:")

        sentiments = [
            ("积极", sentiment.positive_ratio, "🟢"),
            ("中性", sentiment.neutral_ratio, "🟡"),
            ("消极", sentiment.negative_ratio, "🔴")
        ]

        for name, ratio, emoji in sentiments:
            ratio_pct = _coerce_finite_float(ratio, scale=100.0)
            bar = self.md.add_progress_bar(ratio_pct, 100, width=15)
            self.md.add_list_item(f"{emoji} {name}: {_fmt_pct(ratio, '.1f')} {bar}")

        self.md.add_line()

        self.md.add_paragraph("**情感极性**:")
        self.md.add_list_item(
            f"平均极性: {_fmt_num(sentiment.polarity_mean, '.3f')} "
            f"(标准差: {_fmt_num(sentiment.polarity_std, '.3f')})"
        )
        self.md.add_list_item(f"极端情绪事件: {sentiment.extreme_emotion_count} 次")

        if sentiment.emotion_distribution:
            self.md.add_line()
            self.md.add_paragraph("**具体情绪分布**:")

            def _emotion_sort_key(item: Any) -> float:
                coerced = _coerce_finite_float(item[1])
                return coerced if coerced is not None else -math.inf

            sorted_emotions = sorted(
                sentiment.emotion_distribution.items(),
                key=_emotion_sort_key,
                reverse=True,
            )

            for emotion, count in sorted_emotions[:5]:
                self.md.add_list_item(
                    f"{escape_markdown_text(emotion)}: {_fmt_num(count, '.0f')} 次"
                )

        self.md.add_line()

    def _add_content_quality_metrics(self, quality: 'ContentQualityMetrics') -> None:
        """添加内容质量指标详情"""
        self.md.add_heading("⭐ 内容质量分析", level=3)

        self.md.add_paragraph("**类别占比**:")

        categories = [
            ("学习", quality.learning_ratio, "📚"),
            ("新闻", quality.news_ratio, "📰"),
            ("工具", quality.tools_ratio, "🔧"),
            ("娱乐", quality.entertainment_ratio, "🎮"),
            ("社交", quality.social_ratio, "💬"),
            ("购物", quality.shopping_ratio, "🛒"),
            ("其他", quality.other_ratio, "📦")
        ]

        for name, ratio, emoji in categories:
            num_ratio = _coerce_finite_float(ratio)
            if num_ratio is not None and num_ratio > 0:
                bar = self.md.add_progress_bar(num_ratio * 100, 100, width=15)
                self.md.add_list_item(f"{emoji} {name}: {_fmt_pct(num_ratio, '.1f')} {bar}")

        self.md.add_line()

        self.md.add_paragraph("**质量评分**:")
        self.md.add_list_item(f"基础质量分: {_fmt_num(quality.content_quality_score, '.1f', scale=100)}/100")
        self.md.add_list_item(f"加权质量分: {_fmt_num(quality.weighted_quality_score, '.1f', scale=100)}/100")

        self.md.add_line()

    def _add_time_allocation_metrics(self, time_alloc: 'TimeAllocationMetrics') -> None:
        """添加时间分配指标详情"""
        self.md.add_heading("⏰ 时间分配分析", level=3)

        self.md.add_paragraph(f"**浏览节奏均衡度**: {_fmt_num(time_alloc.time_allocation_score, '.1f', scale=100)}/100")
        self.md.add_line()

        self.md.add_paragraph("**关键指标**:")
        self.md.add_list_item(f"平均会话时长: {_fmt_num(time_alloc.avg_session_duration, '.1f')} 分钟")
        self.md.add_list_item(f"碎片化程度: {_fmt_pct(time_alloc.fragmentation_score, '.1f')}")
        self.md.add_list_item(f"高峰时段深度浏览比例: {_fmt_pct(time_alloc.peak_hour_efficiency, '.1f')}")
        self.md.add_list_item(f"短时快刷时长: {_fmt_num(time_alloc.low_efficiency_duration, '.1f')} 小时")
        self.md.add_list_item(f"深夜娱乐时长: {_fmt_num(time_alloc.late_night_entertainment_duration, '.1f')} 小时")

        self.md.add_line()

    def _add_risk_alerts(self, report: 'EvaluationReport') -> None:
        """添加风险警报"""
        self.md.add_heading("⚠️ 风险警报", level=2)

        if not report.risk_alerts:
            self.md.add_paragraph("✅ 未检测到显著风险，继续保持！")
            self.md.add_horizontal_rule()
            return

        # 按严重程度分组展示，帮助读者先看高优先级问题。
        critical_risks = [r for r in report.risk_alerts if r.severity >= 4]
        warning_risks = [r for r in report.risk_alerts if 2 <= r.severity < 4]
        info_risks = [r for r in report.risk_alerts if r.severity < 2]

        if critical_risks:
            self.md.add_heading("🚨 严重风险", level=3)
            for risk in critical_risks:
                self._add_risk_detail(risk)

        if warning_risks:
            self.md.add_heading("⚠️ 需要注意", level=3)
            for risk in warning_risks:
                self._add_risk_detail(risk)

        if info_risks:
            self.md.add_heading("ℹ️ 改进建议", level=3)
            for risk in info_risks:
                self._add_risk_detail(risk)

        self.md.add_horizontal_rule()

    def _add_risk_detail(self, risk: 'RiskAlert') -> None:
        """添加单个风险详情"""
        severity_emoji = "🔴" if risk.severity >= 4 else "🟡" if risk.severity >= 2 else "🟢"
        self.md.add_heading(
            f"{severity_emoji} {escape_markdown_text(risk.risk_type.value)} (严重度: {risk.severity}/5)",
            level=4
        )

        self.md.add_paragraph(f"**问题**: {escape_markdown_text(risk.brief_description)}")
        self.md.add_blockquote(escape_markdown_text(risk.detailed_description))

        if risk.evidence.key_statistics:
            self.md.add_paragraph("**关键数据**:")
            for key, value in risk.evidence.key_statistics.items():
                safe_key = escape_markdown_text(key)
                if isinstance(value, bool):
                    rendered = escape_markdown_text(value)
                elif isinstance(value, float):
                    rendered = _fmt_num(value, ".2f")
                else:
                    rendered = escape_markdown_text(value)
                self.md.add_list_item(f"{safe_key}: {rendered}")
            self.md.add_line()

        self.md.add_paragraph(f"**影响**: {escape_markdown_text(risk.impact_analysis)}")

        if risk.suggestions:
            self.md.add_paragraph("**建议措施**:")
            for i, suggestion in enumerate(risk.suggestions, 1):
                self.md.add_numbered_item(escape_markdown_text(suggestion), i)
            self.md.add_line()

        self.md.add_line()

    def _add_detailed_analysis(self, report: 'EvaluationReport') -> None:
        """添加详细分析"""
        self.md.add_heading("🔍 详细分析", level=2)

        if report.detailed_analysis.category_analysis:
            self._add_category_analysis_detail(report.detailed_analysis.category_analysis)

        if report.detailed_analysis.sentiment_analysis:
            self._add_sentiment_analysis_detail(report.detailed_analysis.sentiment_analysis)

        if report.detailed_analysis.time_pattern_analysis:
            self._add_time_pattern_detail(report.detailed_analysis.time_pattern_analysis)

        self.md.add_horizontal_rule()

    def _add_category_analysis_detail(self, analysis) -> None:
        """添加类别分析详情"""
        self.md.add_heading("类别深度分析", level=3)

        if analysis.distribution_table:
            headers = ["类别", "数量", "占比", "时长(小时)"]
            rows = []

            for category, stats in analysis.distribution_table.items():
                count = stats.get('count')
                count_text = "N/A" if count is None or isinstance(count, bool) else escape_markdown_text(count)
                rows.append([
                    escape_markdown_text(category),
                    count_text,
                    _fmt_pct(stats.get('ratio'), ".1f"),
                    _fmt_num(stats.get('duration'), ".1f"),
                ])

            self.md.add_table(headers, rows)

        self.md.add_line()

    def _add_sentiment_analysis_detail(self, analysis) -> None:
        """添加情感分析详情"""
        self.md.add_heading("情感深度分析", level=3)

        if analysis.top_positive_content:
            self.md.add_paragraph("**最积极的内容** (Top 5):")
            for i, content in enumerate(analysis.top_positive_content[:5], 1):
                title = content.get('title', '未知')
                polarity = content.get('polarity')
                self.md.add_numbered_item(
                    f"{escape_markdown_text(title)} (极性: {_fmt_num(polarity, '.2f')})", i
                )
            self.md.add_line()

        if analysis.top_negative_content:
            self.md.add_paragraph("**最消极的内容** (Top 5):")
            for i, content in enumerate(analysis.top_negative_content[:5], 1):
                title = content.get('title', '未知')
                polarity = content.get('polarity')
                self.md.add_numbered_item(
                    f"{escape_markdown_text(title)} (极性: {_fmt_num(polarity, '.2f')})", i
                )
            self.md.add_line()

        self.md.add_line()

    def _add_time_pattern_detail(self, analysis) -> None:
        """添加时间模式详情"""
        self.md.add_heading("时间模式分析", level=3)

        if analysis.peak_hours:
            self.md.add_paragraph("**浏览高峰时段**:")
            peak_hours_str = ", ".join([f"{h}:00" for h in analysis.peak_hours])
            self.md.add_list_item(peak_hours_str)
            self.md.add_line()

        if analysis.weekday_vs_weekend:
            self.md.add_paragraph("**工作日 vs 周末对比**:")

            weekday = analysis.weekday_vs_weekend.get('weekday', {})
            weekend = analysis.weekday_vs_weekend.get('weekend', {})

            self.md.add_list_item(f"工作日平均: {_fmt_num(weekday.get('avg_count'), '.1f')} 条/天")
            self.md.add_list_item(f"周末平均: {_fmt_num(weekend.get('avg_count'), '.1f')} 条/天")
            self.md.add_line()

        self.md.add_line()

    def _add_recommendations(self, report: 'EvaluationReport') -> None:
        """添加改进建议"""
        self.md.add_heading("💡 改进建议", level=2)

        if report.recommendations.urgent_recommendations:
            self.md.add_heading("🔴 紧急建议（立即改进）", level=3)
            for i, rec in enumerate(report.recommendations.urgent_recommendations, 1):
                self._add_recommendation_detail(rec, i)

        if report.recommendations.important_recommendations:
            self.md.add_heading("🟡 重要建议（近期改进）", level=3)
            for i, rec in enumerate(report.recommendations.important_recommendations, 1):
                self._add_recommendation_detail(rec, i)

        if report.recommendations.normal_recommendations:
            self.md.add_heading("🟢 一般建议（长期优化）", level=3)
            for i, rec in enumerate(report.recommendations.normal_recommendations, 1):
                self._add_recommendation_detail(rec, i)

        self.md.add_horizontal_rule()

    def _add_recommendation_detail(self, rec: 'ActionableRecommendation', number: int) -> None:
        """添加单个建议详情"""
        difficulty_emoji = {"容易": "🟢", "中等": "🟡", "困难": "🔴"}.get(rec.difficulty.value, "⚪")

        self.md.add_paragraph(
            f"**{number}. {escape_markdown_text(rec.action)}** {difficulty_emoji} ({escape_markdown_text(rec.difficulty.value)})"
        )

        self.md.add_list_item(f"原因: {escape_markdown_text(rec.reason)}", level=1)
        self.md.add_list_item(f"预期改善: {_fmt_pct(rec.expected_improvement, '.0f')}", level=1)
        self.md.add_line()

    def _add_trend_analysis(self, report: 'EvaluationReport') -> None:
        """添加趋势分析"""
        self.md.add_heading("📊 趋势分析", level=2)

        trend = report.trend_analysis

        self.md.add_heading("历史对比", level=3)
        self.md.add_paragraph(f"**对比周期**: {escape_markdown_text(trend.historical_comparison.comparison_period)}")

        if trend.historical_comparison.metric_changes:
            self.md.add_paragraph("**指标变化**:")

            for metric, change in trend.historical_comparison.metric_changes.items():
                num = _coerce_finite_float(change)
                if num is None:
                    change_emoji = "⚪"
                    change_text = "N/A"
                elif num > 0:
                    change_emoji = "📈"
                    change_text = f"+{_fmt_num(num, '.1f')}%"
                elif num < 0:
                    change_emoji = "📉"
                    change_text = f"{_fmt_num(num, '.1f')}%"
                else:
                    change_emoji = "➡️"
                    change_text = "0.0%"
                self.md.add_list_item(f"{change_emoji} {escape_markdown_text(metric)}: {change_text}")

            self.md.add_line()

        if trend.historical_comparison.improvement_trends:
            self.md.add_paragraph("**改善趋势** ✅:")
            for item in trend.historical_comparison.improvement_trends:
                self.md.add_list_item(escape_markdown_text(item))
            self.md.add_line()

        if trend.historical_comparison.deterioration_trends:
            self.md.add_paragraph("**恶化趋势** ⚠️:")
            for item in trend.historical_comparison.deterioration_trends:
                self.md.add_list_item(escape_markdown_text(item))
            self.md.add_line()

        if trend.milestones:
            self.md.add_heading("里程碑", level=3)

            if trend.milestones.best_performance_date:
                self.md.add_list_item(
                    f"🏆 最佳表现: {trend.milestones.best_performance_date.strftime('%Y-%m-%d')} "
                    f"(得分: {_fmt_num(trend.milestones.best_performance_score, '.1f')})"
                )

            if trend.milestones.worst_performance_date:
                self.md.add_list_item(
                    f"⚠️ 最差表现: {trend.milestones.worst_performance_date.strftime('%Y-%m-%d')} "
                    f"(得分: {_fmt_num(trend.milestones.worst_performance_score, '.1f')})"
                )

            self.md.add_line()

        self.md.add_horizontal_rule()

    def _get_health_level_color(self, level) -> str:
        """
        将健康等级映射为徽章颜色
        支持 enum.value / 字符串，两种输入都能兜底处理。
        """
        # 兼容枚举对象和普通字符串输入，避免调用方类型差异影响展示。
        level_text = str(getattr(level, "value", level)).strip().lower()
        # 同时支持中英文关键词，降低外部枚举文案变动带来的耦合。
        if any(k in level_text for k in ["优秀", "excellent", "great"]):
            return "brightgreen"
        if any(k in level_text for k in ["良好", "good"]):
            return "green"
        if any(k in level_text for k in ["一般", "average", "fair"]):
            return "yellow"
        if any(k in level_text for k in ["警告", "warning", "caution"]):
            return "orange"
        if any(k in level_text for k in ["危险", "risk", "danger", "critical"]):
            return "red"
        # 未识别到预设等级时使用中性色，避免误导。
        return "lightgrey"

    def _get_health_level_emoji(self, level) -> str:
        """将健康等级映射为 emoji"""
        level_text = str(getattr(level, "value", level)).strip().lower()
        if any(k in level_text for k in ["优秀", "excellent", "great"]):
            return "🟢"
        if any(k in level_text for k in ["良好", "good"]):
            return "✅"
        if any(k in level_text for k in ["一般", "average", "fair"]):
            return "🟡"
        if any(k in level_text for k in ["警告", "warning", "caution"]):
            return "⚠️"
        if any(k in level_text for k in ["危险", "risk", "danger", "critical"]):
            return "🔴"
        return "⚪"

    def _get_score_status(self, score: float) -> str:
        """
        根据 0~1 分数返回状态文案
        例如：0.82 -> 良好 ✅
        """
        # 非法、布尔或非有限输入一律返回未知，避免 NaN/bool 被误判为有效等级。
        if isinstance(score, bool):
            return "未知 ⚪"
        try:
            s = float(score)
        except (TypeError, ValueError, OverflowError):
            return "未知 ⚪"
        if not math.isfinite(s):
            return "未知 ⚪"
        # 限制到 0~1 区间，避免上游传入异常值影响展示。
        s = max(0.0, min(1.0, s))
        if s >= 0.90:
            return "优秀 🟢"
        if s >= 0.75:
            return "良好 ✅"
        if s >= 0.60:
            return "一般 🟡"
        if s >= 0.40:
            return "警告 ⚠️"
        return "危险 🔴"

    def _generate_key_findings(self, report: 'EvaluationReport') -> List[str]:
        """
        生成执行摘要中的“关键发现”
        规则保持简单，便于维护和后续调整摘要口径。
        """
        findings: List[str] = []
        # 1) 总体结论
        findings.append(
            f"综合健康等级为「{escape_markdown_text(report.health_status.level.value)}」，总体得分 {_fmt_num(report.health_status.score, '.1f')}/100。"
        )
        # 2) 提取最强与最弱维度，跳过缺失或非有限值。
        dimension_scores = {
            "多样性": _coerce_finite_float(report.metrics.diversity.category_diversity_score),
            "情感健康": _coerce_finite_float(report.metrics.sentiment_health.sentiment_health_score),
            "内容质量": _coerce_finite_float(report.metrics.content_quality.content_quality_score),
            "时间分配": _coerce_finite_float(report.metrics.time_allocation.time_allocation_score),
        }
        valid_dims = {k: v for k, v in dimension_scores.items() if v is not None}
        if valid_dims:
            best_dim = max(valid_dims, key=valid_dims.get)
            worst_dim = min(valid_dims, key=valid_dims.get)
            findings.append(
                f"表现最佳维度为「{best_dim}」({_fmt_num(valid_dims[best_dim], '.1f', scale=100)}/100)。"
            )
            findings.append(
                f"相对需均衡维度为「{worst_dim}」({_fmt_num(valid_dims[worst_dim], '.1f', scale=100)}/100)，建议适当调整。"
            )
        # 3) 风险总览用于快速感知问题数量与严重程度。
        risk_count = len(report.risk_alerts) if report.risk_alerts else 0
        critical_count = len([r for r in report.risk_alerts if r.severity >= 4]) if report.risk_alerts else 0
        if risk_count == 0:
            findings.append("未发现显著风险项，当前信息摄取行为整体稳定。")
        else:
            findings.append(f"检测到 {risk_count} 项风险，其中严重风险 {critical_count} 项。")
        # 4) 若存在紧急建议，则在摘要中明确提示优先行动。
        urgent_count = len(report.recommendations.urgent_recommendations) \
            if report.recommendations and report.recommendations.urgent_recommendations else 0
        if urgent_count > 0:
            findings.append(f"建议优先执行 {urgent_count} 条紧急改进措施，以快速降低主要风险。")
        return findings
