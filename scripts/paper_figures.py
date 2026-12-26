"""Pure-stdlib Publication Figure Generator (SVG + LaTeX PGFPlots/TikZ).

Generates accessible, colorblind-safe (Okabe-Ito palette) self-contained SVGs
and standalone LaTeX PGFPlots/TikZ ``.tex`` figures from ``results.json``
emitted by ``scripts/run_paper_experiments.py`` — zero matplotlib/scipy/numpy.

Generated figure pairs (each emitted only when its source section exists):
  1. ``reliability_diagram.{svg,tex}`` — Raw vs. calibrated reliability curve,
     ideal ``y = x`` diagonal, and paired bin-count histogram panel.
  2. ``risk_coverage.{svg,tex}`` — Selective risk-coverage curves for ``msp``,
     ``margin``, ``entropy``, and ``energy`` (raw vs. calibrated) with CRC/LTT
     target markers.
  3. ``routing_pareto.{svg,tex}`` — Macro-F1 vs. mean CPU latency (ms) across
     budget sweep, global Pareto frontier, shaded random IQR band, and optional
     cascade-gain router baseline.
  4. ``retrieval_ablation.{svg,tex}`` — Grouped bar chart across retrieval
     engines with 95% bootstrap CI whiskers.

Whenever ``results`` carries ``smoke_only=True``, ``data_regime="SYNTHETIC_SMOKE_ONLY"``,
or ``SYNTHETIC_SMOKE_ONLY`` in ``warning``, EVERY emitted SVG and TikZ file is
stamped with a prominent ``SYNTHETIC_SMOKE_ONLY`` watermark and header/caption.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import html
import json
import math
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

SMOKE_STAMP = "SYNTHETIC_SMOKE_ONLY"

# Colorblind-safe Okabe-Ito palette (with darkened yellow for white backgrounds).
OI_BLACK = "#111827"
OI_ORANGE = "#E69F00"
OI_SKY = "#56B4E9"
OI_GREEN = "#009E73"
OI_AMBER = "#B78103"
OI_BLUE = "#0072B2"
OI_VERMILION = "#D55E00"
OI_PURPLE = "#CC79A7"
OI_SLATE = "#64748B"
OI_GRID = "#E2E8F0"
OI_AXIS = "#334155"
OI_BAND = "#CBD5E1"
OI_WATERMARK = "#D55E00"

_FONT_STACK = 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif'

_LATEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")


def _latex_escape(text: Any) -> str:
    return _LATEX_ESCAPE_RE.sub(lambda m: _LATEX_ESCAPE_MAP[m.group(0)], str(text))


def _svg_escape(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_smoke(results: Mapping[str, Any]) -> bool:
    if bool(results.get("smoke_only")):
        return True
    if str(results.get("data_regime") or "") == SMOKE_STAMP:
        return True
    if SMOKE_STAMP in str(results.get("warning") or ""):
        return True
    return False


def _fmt_num(val: Any, digits: int = 3) -> str:
    if not _is_finite_num(val):
        return "--"
    return f"{float(val):.{digits}f}"


def _nice_ticks(lo: float, hi: float, target: int = 5) -> List[float]:
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return [lo] if math.isfinite(lo) else [0.0, 1.0]
    span = hi - lo
    raw_step = span / max(1, target)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.0:
        step = 1.0 * mag
    elif norm <= 2.0:
        step = 2.0 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 5.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.ceil((lo - 1e-12) / step) * step
    ticks: List[float] = []
    cur = start
    guard = 0
    while cur <= hi + 1e-9 * step and guard < 64:
        val = 0.0 if abs(cur) < 1e-12 else cur
        ticks.append(val)
        cur += step
        guard += 1
    if not ticks:
        return [lo, hi]
    return ticks


def _fmt_tick(val: float) -> str:
    if abs(val) < 1e-12:
        return "0"
    if abs(val) >= 100.0:
        return f"{val:.0f}"
    if abs(val) >= 10.0:
        return f"{val:.1f}"
    if abs(val - round(val)) < 1e-9:
        return f"{int(round(val))}"
    if abs(val * 10.0 - round(val * 10.0)) < 1e-9:
        return f"{val:.1f}"
    return f"{val:.2f}"


def _svg_open(width: int, height: int, title: str, desc: str) -> List[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_svg_escape(title)}">',
        f"  <title>{_svg_escape(title)}</title>",
        f"  <desc>{_svg_escape(desc)}</desc>",
        f'  <rect x="0" y="0" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]


def _svg_header_and_watermark(
    width: int,
    height: int,
    title: str,
    subtitle: str,
    smoke: bool,
) -> List[str]:
    lines: List[str] = []
    if smoke:
        lines.append(
            f'  <rect x="16" y="10" width="{width - 32}" height="24" rx="4" '
            f'fill="#FFF7ED" stroke="{OI_WATERMARK}" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="{width / 2:.1f}" y="26" text-anchor="middle" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="11" font-weight="700" '
            f'fill="{OI_WATERMARK}" letter-spacing="0.06em">'
            f"{_svg_escape(SMOKE_STAMP)} &#8212; Pipeline Verification Only (NOT Empirical Results)</text>"
        )
        title_y = 54
    else:
        title_y = 28
    lines.append(
        f'  <text x="64" y="{title_y}" font-family="{_svg_escape(_FONT_STACK)}" '
        f'font-size="15" font-weight="700" fill="{OI_BLACK}">{_svg_escape(title)}</text>'
    )
    if subtitle:
        lines.append(
            f'  <text x="64" y="{title_y + 17}" font-family="{_svg_escape(_FONT_STACK)}" '
            f'font-size="11" fill="{OI_SLATE}">{_svg_escape(subtitle)}</text>'
        )
    return lines


def _svg_watermark_overlay(width: int, height: int, smoke: bool) -> List[str]:
    if not smoke:
        return []
    cx = width * 0.5
    cy = height * 0.54
    return [
        f'  <g pointer-events="none" opacity="0.14">',
        f'    <text x="{cx:.1f}" y="{cy:.1f}" text-anchor="middle" dominant-baseline="middle" '
        f'transform="rotate(-22 {cx:.1f} {cy:.1f})" '
        f'font-family="{_svg_escape(_FONT_STACK)}" font-size="38" font-weight="800" '
        f'letter-spacing="0.08em" fill="{OI_WATERMARK}">{_svg_escape(SMOKE_STAMP)}</text>',
        "  </g>",
    ]


def _svg_marker(shape: str, cx: float, cy: float, r: float, color: str, filled: bool = True) -> str:
    fill = color if filled else "#FFFFFF"
    sw = "1.6"
    if shape == "square":
        s = r * 1.75
        return (
            f'  <rect x="{cx - s / 2:.2f}" y="{cy - s / 2:.2f}" width="{s:.2f}" height="{s:.2f}" '
            f'fill="{fill}" stroke="{color}" stroke-width="{sw}"/>'
        )
    if shape == "diamond":
        pts = f"{cx:.2f},{cy - r * 1.25:.2f} {cx + r * 1.1:.2f},{cy:.2f} {cx:.2f},{cy + r * 1.25:.2f} {cx - r * 1.1:.2f},{cy:.2f}"
        return f'  <polygon points="{pts}" fill="{fill}" stroke="{color}" stroke-width="{sw}"/>'
    if shape == "triangle":
        pts = f"{cx:.2f},{cy - r * 1.25:.2f} {cx + r * 1.15:.2f},{cy + r * 0.95:.2f} {cx - r * 1.15:.2f},{cy + r * 0.95:.2f}"
        return f'  <polygon points="{pts}" fill="{fill}" stroke="{color}" stroke-width="{sw}"/>'
    if shape == "star":
        pts_list = []
        for i in range(10):
            ang = -math.pi / 2.0 + i * (math.pi / 5.0)
            rad = r * (1.45 if i % 2 == 0 else 0.62)
            pts_list.append(f"{cx + rad * math.cos(ang):.2f},{cy + rad * math.sin(ang):.2f}")
        return f'  <polygon points="{" ".join(pts_list)}" fill="{fill}" stroke="{color}" stroke-width="1.2"/>'
    return f'  <circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="{fill}" stroke="{color}" stroke-width="{sw}"/>'


def _svg_polyline(
    pts: Sequence[Tuple[float, float]],
    color: str,
    width: float = 2.0,
    dash: str = "",
    opacity: float = 1.0,
) -> str:
    if len(pts) < 2:
        return ""
    coord_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    op_attr = f' opacity="{opacity:.2f}"' if opacity < 1.0 else ""
    return (
        f'  <polyline fill="none" stroke="{color}" stroke-width="{width:.2f}" '
        f'stroke-linecap="round" stroke-linejoin="round"{dash_attr}{op_attr} points="{coord_str}"/>'
    )


def _hex_to_rgb_tuple(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _tikz_preamble(data_regime: str) -> List[str]:
    return [
        f"% data_regime: {data_regime}",
        "% Auto-generated by scripts/paper_figures.py (requires \\usepackage{pgfplots}\\pgfplotsset{compat=1.18})",
        "% Colorblind-safe Okabe-Ito palette",
        f"\\definecolor{{oiBlue}}{{RGB}}{{0,114,178}}",
        f"\\definecolor{{oiVermilion}}{{RGB}}{{213,94,0}}",
        f"\\definecolor{{oiGreen}}{{RGB}}{{0,158,115}}",
        f"\\definecolor{{oiOrange}}{{RGB}}{{230,159,0}}",
        f"\\definecolor{{oiSky}}{{RGB}}{{86,180,233}}",
        f"\\definecolor{{oiPurple}}{{RGB}}{{204,121,167}}",
        f"\\definecolor{{oiAmber}}{{RGB}}{{183,129,3}}",
        f"\\definecolor{{oiSlate}}{{RGB}}{{100,116,139}}",
    ]


def _tikz_watermark_node(smoke: bool, x: str = "0.5", y: str = "0.5") -> List[str]:
    if not smoke:
        return []
    return [
        f"\\node[rotate=22, opacity=0.18, text=oiVermilion, font=\\bfseries\\Large] "
        f"at (rel axis cs:{x},{y}) {{{_latex_escape(SMOKE_STAMP)}}};"
    ]


def _write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return path


def _lookup_ece_summary(results: Mapping[str, Any], model_name: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    cal_section = results.get("calibrators")
    cal_summary = cal_section.get("summary") if isinstance(cal_section, Mapping) else None
    if not isinstance(cal_summary, Sequence):
        return None, None
    raw_ece: Optional[float] = None
    ts_ece: Optional[float] = None
    for row in cal_summary:
        if not isinstance(row, Mapping):
            continue
        if model_name and row.get("model") != model_name:
            continue
        if row.get("calibrator") == "uncalibrated" and _is_finite_num(row.get("ece")):
            raw_ece = float(row["ece"])
        elif row.get("calibrator") == "temperature_scaling" and _is_finite_num(row.get("ece")):
            ts_ece = float(row["ece"])
    return raw_ece, ts_ece


# ---------------------------------------------------------------------------
# Figure 1: Reliability Diagram (Raw vs Temperature-Scaled + Count Histogram)
# ---------------------------------------------------------------------------

def _render_reliability_diagram(results: Mapping[str, Any], out_dir: Path, smoke: bool) -> List[Path]:
    rel = results.get("reliability_bins")
    if not isinstance(rel, Mapping):
        return []
    overall = rel.get("overall")
    if not isinstance(overall, Mapping):
        return []
    raw_bins = overall.get("raw")
    cal_bins = overall.get("calibrated")
    if not isinstance(raw_bins, Sequence) or not raw_bins:
        return []

    model_name = str(rel.get("model") or "model")
    temp_t = rel.get("temperature_t")
    raw_ece, cal_ece = _lookup_ece_summary(results, model_name)
    data_regime = SMOKE_STAMP if smoke else str(results.get("data_regime") or "FROZEN_EVAL")

    sub_parts = [f"Model: {model_name}"]
    if _is_finite_num(temp_t):
        sub_parts.append(f"T = {float(temp_t):.3f}")
    if raw_ece is not None:
        sub_parts.append(f"ECE raw = {raw_ece:.4f}")
    if cal_ece is not None:
        sub_parts.append(f"ECE cal = {cal_ece:.4f}")
    subtitle = " | ".join(sub_parts)

    # SVG layout (two stacked panels: reliability top, bin counts bottom).
    W, H = 760, 560
    top_y = 88 if smoke else 66
    px0, pw = 70.0, 510.0
    p1y0, p1h = float(top_y), 268.0
    p2y0, p2h = p1y0 + p1h + 38.0, 112.0

    def _x(v: float) -> float:
        return px0 + max(0.0, min(1.0, v)) * pw

    def _y1(v: float) -> float:
        return p1y0 + p1h - max(0.0, min(1.0, v)) * p1h

    max_cnt = max(
        [int(b.get("count") or 0) for b in raw_bins]
        + ([int(b.get("count") or 0) for b in cal_bins] if isinstance(cal_bins, Sequence) else [0])
        + [1]
    )
    cnt_hi = max(5, int(math.ceil(max_cnt * 1.15 / 5.0) * 5))

    def _y2(c: float) -> float:
        return p2y0 + p2h - (max(0.0, min(float(cnt_hi), c)) / cnt_hi) * p2h

    lines = _svg_open(
        W,
        H,
        "Reliability Diagram",
        "Calibration reliability curve comparing uncalibrated and temperature-scaled probabilities with bin-count histogram.",
    )
    lines.extend(_svg_header_and_watermark(W, H, "Reliability Diagram (Top-1 Confidence)", subtitle, smoke))

    # Top panel grid & axes.
    lines.append(f'  <rect x="{px0:.1f}" y="{p1y0:.1f}" width="{pw:.1f}" height="{p1h:.1f}" fill="#FAFCFE" stroke="{OI_AXIS}" stroke-width="1"/>')
    for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        gx, gy = _x(t), _y1(t)
        lines.append(f'  <line x1="{gx:.2f}" y1="{p1y0:.1f}" x2="{gx:.2f}" y2="{p1y0 + p1h:.1f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <line x1="{px0:.1f}" y1="{gy:.2f}" x2="{px0 + pw:.1f}" y2="{gy:.2f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{px0 - 8:.1f}" y="{gy + 4:.2f}" text-anchor="end" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>'
        )
    lines.append(
        f'  <text x="{22}" y="{p1y0 + p1h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 22 {p1y0 + p1h / 2:.1f})" '
        f'font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Empirical Accuracy</text>'
    )

    # Ideal y = x diagonal.
    lines.append(
        f'  <line x1="{_x(0):.2f}" y1="{_y1(0):.2f}" x2="{_x(1):.2f}" y2="{_y1(1):.2f}" '
        f'stroke="{OI_SLATE}" stroke-width="1.5" stroke-dasharray="5,4"/>'
    )

    def _valid_pts(bins: Sequence[Mapping[str, Any]]) -> List[Tuple[float, float]]:
        pts: List[Tuple[float, float]] = []
        for b in bins:
            mc, ma = b.get("mean_conf"), b.get("mean_acc")
            if int(b.get("count") or 0) > 0 and _is_finite_num(mc) and _is_finite_num(ma):
                pts.append((float(mc), float(ma)))
        return pts

    raw_pts = _valid_pts(raw_bins)
    cal_pts = _valid_pts(cal_bins) if isinstance(cal_bins, Sequence) else []

    # Residual gap stems for calibrated (or raw if calibrated absent).
    gap_pts = cal_pts if cal_pts else raw_pts
    gap_color = OI_BLUE if cal_pts else OI_VERMILION
    for mc, ma in gap_pts:
        lines.append(
            f'  <line x1="{_x(mc):.2f}" y1="{_y1(mc):.2f}" x2="{_x(mc):.2f}" y2="{_y1(ma):.2f}" '
            f'stroke="{gap_color}" stroke-width="1.4" opacity="0.35"/>'
        )

    if raw_pts:
        lines.append(_svg_polyline([(_x(a), _y1(b)) for a, b in raw_pts], OI_VERMILION, width=2.1, dash="6,3"))
        for a, b in raw_pts:
            lines.append(_svg_marker("circle", _x(a), _y1(b), 4.0, OI_VERMILION, filled=False))

    if cal_pts:
        lines.append(_svg_polyline([(_x(a), _y1(b)) for a, b in cal_pts], OI_BLUE, width=2.3))
        for a, b in cal_pts:
            lines.append(_svg_marker("square", _x(a), _y1(b), 3.7, OI_BLUE, filled=True))

    # Bottom panel: bin count histogram (integer ticks only).
    lines.append(f'  <rect x="{px0:.1f}" y="{p2y0:.1f}" width="{pw:.1f}" height="{p2h:.1f}" fill="#FAFCFE" stroke="{OI_AXIS}" stroke-width="1"/>')
    raw_cnt_ticks = _nice_ticks(0.0, float(cnt_hi), target=4)
    if all(abs(t - round(t)) < 1e-9 for t in raw_cnt_ticks):
        cnt_ticks = [int(round(t)) for t in raw_cnt_ticks if 0.0 <= t <= cnt_hi + 1e-9]
    else:
        int_step = max(1, int(math.ceil(cnt_hi / 4.0)))
        cnt_ticks = list(range(0, cnt_hi + 1, int_step))
    for t_int in cnt_ticks:
        gy = _y2(float(t_int))
        lines.append(f'  <line x1="{px0:.1f}" y1="{gy:.2f}" x2="{px0 + pw:.1f}" y2="{gy:.2f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{px0 - 8:.1f}" y="{gy + 4:.2f}" text-anchor="end" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_AXIS}">{t_int}</text>'
        )
    for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        gx = _x(t)
        lines.append(
            f'  <text x="{gx:.2f}" y="{p2y0 + p2h + 16:.1f}" text-anchor="middle" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>'
        )

    for b in raw_bins:
        cnt = int(b.get("count") or 0)
        if cnt <= 0:
            continue
        blo, bhi = float(b.get("bin_lo") or 0.0), float(b.get("bin_hi") or 0.0)
        bx0 = _x(blo) + 1.0
        bw = max(1.5, (_x(bhi) - _x(blo)) * (0.46 if cal_bins else 0.90))
        by = _y2(cnt)
        lines.append(
            f'  <rect x="{bx0:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{p2y0 + p2h - by:.2f}" '
            f'fill="{OI_VERMILION}" opacity="0.55"/>'
        )
    if isinstance(cal_bins, Sequence):
        for b in cal_bins:
            cnt = int(b.get("count") or 0)
            if cnt <= 0:
                continue
            blo, bhi = float(b.get("bin_lo") or 0.0), float(b.get("bin_hi") or 0.0)
            span = _x(bhi) - _x(blo)
            bx0 = _x(blo) + span * 0.48
            bw = max(1.5, span * 0.46)
            by = _y2(cnt)
            lines.append(
                f'  <rect x="{bx0:.2f}" y="{by:.2f}" width="{bw:.2f}" height="{p2y0 + p2h - by:.2f}" '
                f'fill="{OI_BLUE}" opacity="0.72"/>'
            )

    lines.append(
        f'  <text x="{px0 + pw / 2:.1f}" y="{p2y0 + p2h + 36:.1f}" text-anchor="middle" '
        f'font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Mean Top-1 Predicted Confidence</text>'
    )
    lines.append(
        f'  <text x="{22}" y="{p2y0 + p2h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 22 {p2y0 + p2h / 2:.1f})" '
        f'font-family="{_svg_escape(_FONT_STACK)}" font-size="11" font-weight="600" fill="{OI_AXIS}">Bin Count</text>'
    )

    # Legend (outside plot area on the right).
    lx = px0 + pw + 20.0
    ly = p1y0 + 18.0
    lines.append(f'  <rect x="{lx - 8:.1f}" y="{ly - 14:.1f}" width="156" height="106" rx="5" fill="#F8FAFC" stroke="{OI_GRID}"/>')
    lines.append(f'  <line x1="{lx:.1f}" y1="{ly + 4:.1f}" x2="{lx + 24:.1f}" y2="{ly + 4:.1f}" stroke="{OI_SLATE}" stroke-width="1.5" stroke-dasharray="5,4"/>')
    lines.append(f'  <text x="{lx + 30:.1f}" y="{ly + 8:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="11" fill="{OI_AXIS}">Ideal (y = x)</text>')
    lines.append(f'  <line x1="{lx:.1f}" y1="{ly + 30:.1f}" x2="{lx + 24:.1f}" y2="{ly + 30:.1f}" stroke="{OI_VERMILION}" stroke-width="2.1" stroke-dasharray="6,3"/>')
    lines.append(_svg_marker("circle", lx + 12.0, ly + 30.0, 3.6, OI_VERMILION, filled=False))
    lines.append(f'  <text x="{lx + 30:.1f}" y="{ly + 34:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="11" fill="{OI_AXIS}">Uncalibrated</text>')
    if cal_pts:
        lines.append(f'  <line x1="{lx:.1f}" y1="{ly + 56:.1f}" x2="{lx + 24:.1f}" y2="{ly + 56:.1f}" stroke="{OI_BLUE}" stroke-width="2.3"/>')
        lines.append(_svg_marker("square", lx + 12.0, ly + 56.0, 3.4, OI_BLUE, filled=True))
        lines.append(f'  <text x="{lx + 30:.1f}" y="{ly + 60:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="11" fill="{OI_AXIS}">Temp. Scaled</text>')
    lines.append(f'  <text x="{lx:.1f}" y="{ly + 82:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="9.5" fill="{OI_SLATE}">Empty bins omitted</text>')

    lines.extend(_svg_watermark_overlay(W, H, smoke))
    lines.append("</svg>\n")
    svg_path = _write_text(out_dir / "reliability_diagram.svg", "\n".join(lines))

    # TikZ / PGFPlots output.
    cap_prefix = f"\\textbf{{{_latex_escape(SMOKE_STAMP)}}} --- " if smoke else ""
    tex_lines = [
        *_tikz_preamble(data_regime),
        r"\begin{figure}[t]",
        r"\centering",
        r"\begin{tikzpicture}",
        r"\begin{axis}[",
        r"  name=topax,",
        r"  width=0.78\linewidth,",
        r"  height=5.0cm,",
        r"  xmin=0, xmax=1, ymin=0, ymax=1,",
        r"  ylabel={Empirical Accuracy},",
        r"  xticklabels=\empty,",
        r"  grid=major, grid style={gray!20},",
        r"  legend pos=outer north east,",
        r"  legend cell align=left,",
        r"  font=\small,",
        r"]",
        r"\addplot[oiSlate, dashed, thick, domain=0:1] {x};",
        r"\addlegendentry{Ideal ($y=x$)}",
    ]
    if raw_pts:
        coords = " ".join(f"({a:.4f},{b:.4f})" for a, b in raw_pts)
        tex_lines.append(rf"\addplot[oiVermilion, dashed, thick, mark=o, mark size=2.2pt] coordinates {{{coords}}};")
        tex_lines.append(r"\addlegendentry{Uncalibrated}")
    if cal_pts:
        coords = " ".join(f"({a:.4f},{b:.4f})" for a, b in cal_pts)
        tex_lines.append(rf"\addplot[oiBlue, solid, thick, mark=square*, mark size=2.0pt] coordinates {{{coords}}};")
        tex_lines.append(r"\addlegendentry{Temp.\ Scaled}")
    tex_lines.extend(_tikz_watermark_node(smoke))
    tex_lines.extend(
        [
            r"\end{axis}",
            r"\begin{axis}[",
            r"  at={(topax.below south west)}, anchor=north west, yshift=-0.35cm,",
            r"  width=0.78\linewidth,",
            r"  height=2.6cm,",
            rf"  xmin=0, xmax=1, ymin=0, ymax={cnt_hi},",
            r"  xlabel={Mean Top-1 Predicted Confidence},",
            r"  ylabel={Count},",
            r"  grid=major, grid style={gray!20},",
            r"  font=\small,",
            r"]",
        ]
    )
    raw_hist = " ".join(
        f"({(float(b.get('bin_lo') or 0.0) + float(b.get('bin_hi') or 0.0)) / 2.0:.4f},{int(b.get('count') or 0)})"
        for b in raw_bins
    )
    tex_lines.append(rf"\addplot[ybar, bar width=3.2pt, bar shift=-1.7pt, fill=oiVermilion!60, draw=none] coordinates {{{raw_hist}}};")
    if isinstance(cal_bins, Sequence):
        cal_hist = " ".join(
            f"({(float(b.get('bin_lo') or 0.0) + float(b.get('bin_hi') or 0.0)) / 2.0:.4f},{int(b.get('count') or 0)})"
            for b in cal_bins
        )
        tex_lines.append(rf"\addplot[ybar, bar width=3.2pt, bar shift=1.7pt, fill=oiBlue!70, draw=none] coordinates {{{cal_hist}}};")
    tex_lines.extend(
        [
            r"\end{axis}",
            r"\end{tikzpicture}",
            f"\\caption{{{cap_prefix}{_latex_escape(f'Reliability diagram and bin-count histogram ({subtitle}). Empty bins are omitted.')}}}",
            r"\label{fig:reliability_diagram}",
            r"\end{figure}",
            "",
        ]
    )
    tex_path = _write_text(out_dir / "reliability_diagram.tex", "\n".join(tex_lines))
    return [svg_path, tex_path]


# ---------------------------------------------------------------------------
# Figure 2: Risk-Coverage Curves (MSP, Margin, Entropy, Energy + CRC/LTT)
# ---------------------------------------------------------------------------

def _downsample_xy(xs: Sequence[float], ys: Sequence[float], max_pts: int = 120) -> List[Tuple[float, float]]:
    pairs = [(float(x), float(y)) for x, y in zip(xs, ys) if _is_finite_num(x) and _is_finite_num(y)]
    if len(pairs) <= max_pts:
        return pairs
    step = (len(pairs) - 1) / (max_pts - 1)
    idxs = sorted({int(round(i * step)) for i in range(max_pts - 1)} | {len(pairs) - 1})
    return [pairs[i] for i in idxs]


def _render_risk_coverage(results: Mapping[str, Any], out_dir: Path, smoke: bool) -> List[Path]:
    rc_data = results.get("risk_coverage_curves")
    if not isinstance(rc_data, Mapping):
        return []
    curves = rc_data.get("curves")
    if not isinstance(curves, Mapping) or not curves:
        return []

    data_regime = SMOKE_STAMP if smoke else str(results.get("data_regime") or "FROZEN_EVAL")
    temp_t = rc_data.get("temperature_t")
    subtitle_parts = [f"Model: {rc_data.get('model', 'model')}"]
    if _is_finite_num(temp_t):
        subtitle_parts.append(f"T = {float(temp_t):.3f}")
    subtitle = " | ".join(subtitle_parts)

    method_styles = [
        ("msp", "MSP", OI_BLUE, "circle"),
        ("margin", "Margin", OI_GREEN, "square"),
        ("entropy", "Entropy", OI_PURPLE, "triangle"),
        ("energy", "Energy", OI_VERMILION, "diamond"),
    ]

    all_risks: List[float] = []
    for key_prefix, _, _, _ in method_styles:
        for variant in ("raw", "calibrated"):
            entry = curves.get(f"{variant}_{key_prefix}")
            if isinstance(entry, Mapping):
                for r in entry.get("risks") or []:
                    if _is_finite_num(r):
                        all_risks.append(float(r))

    crc_markers = rc_data.get("crc_markers") or []
    ltt_markers = rc_data.get("ltt_markers") or []
    for mk in [*crc_markers, *ltt_markers]:
        if isinstance(mk, Mapping) and _is_finite_num(mk.get("risk")):
            all_risks.append(float(mk["risk"]))

    if not all_risks:
        return []

    y_hi = min(1.0, max(0.2, max(all_risks) * 1.15))
    y_ticks = _nice_ticks(0.0, y_hi, target=5)
    y_max = max(y_hi, y_ticks[-1])

    W, H = 804, 470
    px0, pw = 70.0, 505.0
    py0, ph = (88.0 if smoke else 66.0), 312.0

    def _x(v: float) -> float:
        return px0 + max(0.0, min(1.0, v)) * pw

    def _y(v: float) -> float:
        return py0 + ph - (max(0.0, min(y_max, v)) / y_max) * ph

    lines = _svg_open(
        W,
        H,
        "Selective Risk-Coverage Curves",
        "Selective error rate as a function of coverage for raw and temperature-scaled uncertainty estimators, with CRC and LTT target markers.",
    )
    lines.extend(_svg_header_and_watermark(W, H, "Selective Risk-Coverage Curves", subtitle, smoke))
    lines.append(f'  <rect x="{px0:.1f}" y="{py0:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#FAFCFE" stroke="{OI_AXIS}" stroke-width="1"/>')

    for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        gx = _x(t)
        lines.append(f'  <line x1="{gx:.2f}" y1="{py0:.1f}" x2="{gx:.2f}" y2="{py0 + ph:.1f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <text x="{gx:.2f}" y="{py0 + ph + 17:.1f}" text-anchor="middle" font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>')
    for t in y_ticks:
        gy = _y(t)
        lines.append(f'  <line x1="{px0:.1f}" y1="{gy:.2f}" x2="{px0 + pw:.1f}" y2="{gy:.2f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <text x="{px0 - 8:.1f}" y="{gy + 4:.2f}" text-anchor="end" font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>')

    lines.append(f'  <text x="{px0 + pw / 2:.1f}" y="{py0 + ph + 38:.1f}" text-anchor="middle" font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Coverage (Accepted Fraction)</text>')
    lines.append(f'  <text x="22" y="{py0 + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 22 {py0 + ph / 2:.1f})" font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Selective Risk (Error Rate)</text>')

    legend_entries: List[Tuple[str, str, str, str, bool]] = []
    tex_plots: List[str] = []

    for method, label, color, shape in method_styles:
        for variant, dash, lw, op, filled, vtag in (
            ("raw", "5,3", 1.5, 0.72, False, "raw"),
            ("calibrated", "", 2.2, 1.0, True, "cal"),
        ):
            entry = curves.get(f"{variant}_{method}")
            if not isinstance(entry, Mapping):
                continue
            pts = _downsample_xy(entry.get("coverages") or [], entry.get("risks") or [], max_pts=90)
            if len(pts) < 2:
                continue
            aurc = entry.get("aurc")
            aurc_txt = f" ({float(aurc):.3f})" if _is_finite_num(aurc) else ""
            lines.append(_svg_polyline([(_x(c), _y(r)) for c, r in pts], color, width=lw, dash=dash, opacity=op))
            legend_entries.append((f"{label} {vtag}{aurc_txt}", color, dash, shape, filled))
            tex_color = {
                OI_BLUE: "oiBlue",
                OI_GREEN: "oiGreen",
                OI_PURPLE: "oiPurple",
                OI_VERMILION: "oiVermilion",
            }[color]
            style = "solid, thick" if variant == "calibrated" else "dashed, semithick, opacity=0.75"
            coords = " ".join(f"({c:.4f},{r:.4f})" for c, r in pts)
            tex_plots.append(rf"\addplot[{tex_color}, {style}, no marks] coordinates {{{coords}}};")
            tex_plots.append(rf"\addlegendentry{{{_latex_escape(label + ' ' + vtag + aurc_txt)}}}")

    # CRC (plotted at realized conditional risk; labeled by marginal target alpha_m)
    # and LTT (conditional) target markers (merge overlapping labels cleanly).
    crc_groups: Dict[Tuple[float, float], List[Optional[float]]] = {}
    for mk in crc_markers:
        if isinstance(mk, Mapping) and _is_finite_num(mk.get("coverage")) and _is_finite_num(mk.get("risk")):
            cov, rsk = float(mk["coverage"]), float(mk["risk"])
            raw_alpha = mk.get("alpha")
            alpha_val: Optional[float] = float(raw_alpha) if _is_finite_num(raw_alpha) else None
            if cov > 0.0:
                key = (round(cov, 4), round(rsk, 4))
                crc_groups.setdefault(key, []).append(alpha_val)

    ltt_groups: Dict[Tuple[float, float], List[Optional[float]]] = {}
    for mk in ltt_markers:
        if isinstance(mk, Mapping) and _is_finite_num(mk.get("coverage")) and _is_finite_num(mk.get("risk")):
            cov, rsk = float(mk["coverage"]), float(mk["risk"])
            raw_alpha = mk.get("alpha")
            alpha_val = float(raw_alpha) if _is_finite_num(raw_alpha) else None
            if cov > 0.0:
                key = (round(cov, 4), round(rsk, 4))
                ltt_groups.setdefault(key, []).append(alpha_val)

    crc_pts: List[Tuple[float, float, str]] = []
    for (cov, rsk), alphas_g in crc_groups.items():
        lbl_a = ",".join(
            f"{a:.2f}" if a is not None else "--"
            for a in sorted(alphas_g, key=lambda v: (v is None, v if v is not None else 0.0))
        )
        cx_pt, cy_pt = _x(cov), _y(rsk)
        lines.append(_svg_marker("diamond", cx_pt, cy_pt, 5.0, OI_BLACK, filled=False))
        crc_lbl_plain = f"CRC α_m={lbl_a}"
        crc_est_w = max(64.0, len(crc_lbl_plain) * 5.0)
        if cx_pt + crc_est_w > px0 + pw:
            cx_lbl, c_anchor = cx_pt - 7.0, "end"
        else:
            cx_lbl, c_anchor = cx_pt + 6.0, "start"
        cy_lbl = cy_pt - 5.0
        if (cov, rsk) in ltt_groups and (cy_pt + 16.0 > py0 + ph):
            cy_lbl = cy_pt - 19.0
        if cy_lbl < py0 + 10.0:
            cy_lbl = cy_pt + 12.0
        lines.append(
            f'  <text x="{cx_lbl:.1f}" y="{cy_lbl:.1f}" text-anchor="{c_anchor}" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="8.5" fill="{OI_BLACK}">CRC &#945;_m={lbl_a}</text>'
        )
        crc_pts.append((cov, rsk, lbl_a))

    ltt_pts: List[Tuple[float, float, str]] = []
    for (cov, rsk), alphas_g in ltt_groups.items():
        lbl_a = ",".join(
            f"{a:.2f}" if a is not None else "--"
            for a in sorted(alphas_g, key=lambda v: (v is None, v if v is not None else 0.0))
        )
        lx_pt, ly_pt = _x(cov), _y(rsk)
        lines.append(_svg_marker("star", lx_pt, ly_pt, 5.4, OI_AMBER, filled=True))
        ltt_lbl_plain = f"LTT α={lbl_a}"
        ltt_est_w = max(64.0, len(ltt_lbl_plain) * 5.0)
        if lx_pt + ltt_est_w > px0 + pw:
            lx_lbl, l_anchor = lx_pt - 7.0, "end"
        else:
            lx_lbl, l_anchor = lx_pt + 6.0, "start"
        if ly_pt + 16.0 > py0 + ph:
            ly_lbl = ly_pt - 8.0
        else:
            ly_lbl = ly_pt + 10.0
        if ly_lbl < py0 + 10.0:
            ly_lbl = ly_pt + 12.0
        lines.append(
            f'  <text x="{lx_lbl:.1f}" y="{ly_lbl:.1f}" text-anchor="{l_anchor}" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="8.5" fill="{OI_AMBER}">LTT &#945;={lbl_a}</text>'
        )
        ltt_pts.append((cov, rsk, lbl_a))

    if crc_pts:
        c_coords = " ".join(f"({c:.4f},{r:.4f})" for c, r, _ in crc_pts)
        tex_plots.append(rf"\addplot[only marks, mark=diamond, mark size=2.8pt, black, thick] coordinates {{{c_coords}}};")
        tex_plots.append(r"\addlegendentry{CRC (at cond.\ risk; $\alpha_m$=target)}")
    if ltt_pts:
        l_coords = " ".join(f"({c:.4f},{r:.4f})" for c, r, _ in ltt_pts)
        tex_plots.append(rf"\addplot[only marks, mark=star, mark size=3.0pt, oiAmber, thick] coordinates {{{l_coords}}};")
        tex_plots.append(r"\addlegendentry{LTT target (cond.)}")

    # Legend box on right.
    lx = px0 + pw + 18.0
    ly = py0 + 12.0
    leg_rows = len(legend_entries) + (1 if crc_pts else 0) + (1 if ltt_pts else 0)
    lines.append(f'  <rect x="{lx - 8:.1f}" y="{ly - 8:.1f}" width="200" height="{leg_rows * 20 + 26}" rx="5" fill="#F8FAFC" stroke="{OI_GRID}"/>')
    lines.append(f'  <text x="{lx:.1f}" y="{ly + 5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="9.5" font-weight="700" fill="{OI_SLATE}">Method (AURC)</text>')
    cur_y = ly + 22.0
    for text, color, dash, shape, filled in legend_entries:
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'  <line x1="{lx:.1f}" y1="{cur_y:.1f}" x2="{lx + 22:.1f}" y2="{cur_y:.1f}" stroke="{color}" stroke-width="2"{dash_attr}/>')
        lines.append(f'  <text x="{lx + 28:.1f}" y="{cur_y + 3.5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_AXIS}">{_svg_escape(text)}</text>')
        cur_y += 20.0
    if crc_pts:
        lines.append(_svg_marker("diamond", lx + 11.0, cur_y, 4.5, OI_BLACK, filled=False))
        lines.append(f'  <text x="{lx + 28:.1f}" y="{cur_y + 3.5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_AXIS}">CRC (at cond. risk; &#945;_m=target)</text>')
        cur_y += 20.0
    if ltt_pts:
        lines.append(_svg_marker("star", lx + 11.0, cur_y, 4.8, OI_AMBER, filled=True))
        lines.append(f'  <text x="{lx + 28:.1f}" y="{cur_y + 3.5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_AXIS}">LTT (conditional)</text>')

    lines.extend(_svg_watermark_overlay(W, H, smoke))
    lines.append("</svg>\n")
    svg_path = _write_text(out_dir / "risk_coverage.svg", "\n".join(lines))

    cap_prefix = f"\\textbf{{{_latex_escape(SMOKE_STAMP)}}} --- " if smoke else ""
    tex_lines = [
        *_tikz_preamble(data_regime),
        r"\begin{figure}[t]",
        r"\centering",
        r"\begin{tikzpicture}",
        r"\begin{axis}[",
        r"  width=0.72\linewidth,",
        r"  height=5.6cm,",
        rf"  xmin=0, xmax=1, ymin=0, ymax={y_max:.4f},",
        r"  xlabel={Coverage (Accepted Fraction)},",
        r"  ylabel={Selective Risk (Error Rate)},",
        r"  grid=major, grid style={gray!20},",
        r"  legend pos=outer north east,",
        r"  legend cell align=left,",
        r"  font=\small,",
        r"]",
        *tex_plots,
        *_tikz_watermark_node(smoke),
        r"\end{axis}",
        r"\end{tikzpicture}",
        f"\\caption{{{cap_prefix}{_latex_escape(f'Selective risk-coverage curves ({subtitle})')} with CRC (plotted at realized cond.\\ risk for marginal target $\\alpha_m$) and LTT (conditional) calibration-fit targets evaluated on test.}}",
        r"\label{fig:risk_coverage}",
        r"\end{figure}",
        "",
    ]
    tex_path = _write_text(out_dir / "risk_coverage.tex", "\n".join(tex_lines))
    return [svg_path, tex_path]


# ---------------------------------------------------------------------------
# Figure 3: Routing Pareto Frontier (Macro-F1 vs Mean CPU Latency ms)
# ---------------------------------------------------------------------------

def _render_routing_pareto(results: Mapping[str, Any], out_dir: Path, smoke: bool) -> List[Path]:
    rp = results.get("routing_pareto")
    if not isinstance(rp, Mapping):
        return []
    curves = rp.get("curves_by_policy")
    if not isinstance(curves, Mapping) or not curves:
        return []

    data_regime = SMOKE_STAMP if smoke else str(results.get("data_regime") or "FROZEN_EVAL")
    global_hv = rp.get("global_hypervolume")
    subtitle = f"Global 2D Hypervolume = {float(global_hv):.3f}" if _is_finite_num(global_hv) else "Budget Sweep (0%–100% T2)"

    # Gather all latency and Macro-F1 points.
    all_lats: List[float] = []
    all_f1s: List[float] = []
    for pol, pts in curves.items():
        if not isinstance(pts, Sequence):
            continue
        for pt in pts:
            if not isinstance(pt, Mapping):
                continue
            lat = pt.get("mean_latency_ms")
            f1 = pt.get("macro_f1")
            if _is_finite_num(lat) and _is_finite_num(f1):
                all_lats.append(float(lat))
                all_f1s.append(float(f1))
            if pol == "random":
                fs = pt.get("macro_f1_stats") or {}
                for k in ("q25", "q75"):
                    if _is_finite_num(fs.get(k)):
                        all_f1s.append(float(fs[k]))

    gain_info = rp.get("cascade_router_gain")
    gain_curve = gain_info.get("curve") if isinstance(gain_info, Mapping) else None
    if isinstance(gain_curve, Sequence):
        for pt in gain_curve:
            if isinstance(pt, Mapping) and _is_finite_num(pt.get("mean_latency_ms")) and _is_finite_num(pt.get("macro_f1")):
                all_lats.append(float(pt["mean_latency_ms"]))
                all_f1s.append(float(pt["macro_f1"]))

    if not all_lats or not all_f1s:
        return []

    x_lo = 0.0
    x_hi = max(10.0, max(all_lats) * 1.06)
    x_ticks = _nice_ticks(x_lo, x_hi, target=5)
    x_max = max(x_hi, x_ticks[-1])

    f1_min = max(0.0, math.floor((min(all_f1s) - 0.04) * 10.0) / 10.0)
    f1_max = min(1.0, math.ceil((max(all_f1s) + 0.04) * 10.0) / 10.0)
    if f1_max <= f1_min:
        f1_min, f1_max = 0.0, 1.0
    y_ticks = _nice_ticks(f1_min, f1_max, target=5)

    W, H = 790, 480
    px0, pw = 70.0, 500.0
    py0, ph = (88.0 if smoke else 66.0), 320.0

    def _x(v: float) -> float:
        return px0 + ((max(x_lo, min(x_max, v)) - x_lo) / (x_max - x_lo)) * pw

    def _y(v: float) -> float:
        return py0 + ph - ((max(f1_min, min(f1_max, v)) - f1_min) / (f1_max - f1_min)) * ph

    lines = _svg_open(
        W,
        H,
        "Adaptive Routing Pareto Frontier",
        "Macro-F1 versus mean CPU latency in milliseconds across routing policies and Tier-2 escalation budgets.",
    )
    lines.extend(_svg_header_and_watermark(W, H, "Routing Pareto Frontier (Macro-F1 vs. Latency)", subtitle, smoke))
    lines.append(f'  <rect x="{px0:.1f}" y="{py0:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#FAFCFE" stroke="{OI_AXIS}" stroke-width="1"/>')

    for t in x_ticks:
        gx = _x(t)
        lines.append(f'  <line x1="{gx:.2f}" y1="{py0:.1f}" x2="{gx:.2f}" y2="{py0 + ph:.1f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <text x="{gx:.2f}" y="{py0 + ph + 17:.1f}" text-anchor="middle" font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>')
    for t in y_ticks:
        gy = _y(t)
        lines.append(f'  <line x1="{px0:.1f}" y1="{gy:.2f}" x2="{px0 + pw:.1f}" y2="{gy:.2f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <text x="{px0 - 8:.1f}" y="{gy + 4:.2f}" text-anchor="end" font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>')

    lines.append(f'  <text x="{px0 + pw / 2:.1f}" y="{py0 + ph + 38:.1f}" text-anchor="middle" font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Mean CPU Latency (ms)</text>')
    lines.append(f'  <text x="22" y="{py0 + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 22 {py0 + ph / 2:.1f})" font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Macro-F1</text>')

    tex_plots: List[str] = []
    legend_items: List[Tuple[str, str, str, str]] = []

    # Shaded random IQR band.
    rand_pts = curves.get("random")
    if isinstance(rand_pts, Sequence) and rand_pts:
        sorted_r = sorted(
            [p for p in rand_pts if isinstance(p, Mapping) and _is_finite_num(p.get("mean_latency_ms")) and _is_finite_num(p.get("macro_f1"))],
            key=lambda p: float(p["mean_latency_ms"]),
        )
        band_upper = []
        band_lower = []
        for p in sorted_r:
            fs = p.get("macro_f1_stats") or {}
            if _is_finite_num(fs.get("q25")) and _is_finite_num(fs.get("q75")):
                band_upper.append((float(p["mean_latency_ms"]), float(fs["q75"])))
                band_lower.append((float(p["mean_latency_ms"]), float(fs["q25"])))
        if len(band_upper) >= 2:
            poly = [(_x(x), _y(y)) for x, y in band_upper] + [(_x(x), _y(y)) for x, y in reversed(band_lower)]
            poly_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in poly)
            lines.append(f'  <polygon points="{poly_str}" fill="{OI_BAND}" opacity="0.45"/>')
            # TikZ band via closed polygon path.
            t_poly = " -- ".join(f"(axis cs:{x:.3f},{y:.4f})" for x, y in band_upper + list(reversed(band_lower)))
            tex_plots.append(rf"\fill[gray!25] {t_poly} -- cycle;")
        if len(sorted_r) >= 2:
            r_xy = [(float(p["mean_latency_ms"]), float(p["macro_f1"])) for p in sorted_r]
            lines.append(_svg_polyline([(_x(x), _y(y)) for x, y in r_xy], OI_SLATE, width=1.6, dash="3,3"))
            legend_items.append(("Random (IQR)", OI_SLATE, "3,3", "line"))
            coords = " ".join(f"({x:.3f},{y:.4f})" for x, y in r_xy)
            tex_plots.append(rf"\addplot[oiSlate, dotted, thick, no marks] coordinates {{{coords}}};")
            tex_plots.append(r"\addlegendentry{Random (IQR band)}")

    # Curve styles.
    policy_specs = [
        ("naive_confidence", "Naive conf.", OI_ORANGE, "oiOrange", "5,3", "circle"),
        ("raw_energy", "Raw energy", OI_SKY, "oiSky", "6,3", "diamond"),
        ("calibrated_msp", "Cal. MSP", OI_BLUE, "oiBlue", "", "square"),
        ("calibrated_margin", "Cal. margin", OI_GREEN, "oiGreen", "", "triangle"),
        ("calibrated_entropy", "Cal. entropy", OI_PURPLE, "oiPurple", "", "circle"),
        ("calibrated_energy", "Cal. energy", OI_VERMILION, "oiVermilion", "", "diamond"),
        ("oracle", "Oracle (bound)", OI_BLACK, "black", "7,3", "star"),
    ]
    hv_map = rp.get("hypervolume_by_policy") or {}
    pgf_mark_map = {
        ("circle", True): "*",
        ("circle", False): "o",
        ("square", True): "square*",
        ("square", False): "square",
        ("diamond", True): "diamond*",
        ("diamond", False): "diamond",
        ("triangle", True): "triangle*",
        ("triangle", False): "triangle",
        ("star", True): "star",
        ("star", False): "star",
    }

    for pol, label, color, tcolor, dash, shape in policy_specs:
        pts_raw = curves.get(pol)
        if not isinstance(pts_raw, Sequence):
            continue
        pts_sorted = sorted(
            [p for p in pts_raw if isinstance(p, Mapping) and _is_finite_num(p.get("mean_latency_ms")) and _is_finite_num(p.get("macro_f1"))],
            key=lambda p: (float(p["mean_latency_ms"]), float(p.get("target_budget") or 0.0)),
        )
        if len(pts_sorted) < 2:
            continue
        xy = [(float(p["mean_latency_ms"]), float(p["macro_f1"])) for p in pts_sorted]
        filled = not dash
        lines.append(_svg_polyline([(_x(x), _y(y)) for x, y in xy], color, width=2.0, dash=dash))
        for x, y in xy:
            lines.append(_svg_marker(shape, _x(x), _y(y), 3.0, color, filled=filled))
        hv_val = hv_map.get(pol)
        short_lbl = f"{label} ({float(hv_val):.2f})" if _is_finite_num(hv_val) else label
        legend_items.append((short_lbl, color, dash, shape))
        style = "dashed, thick" if dash else "solid, thick"
        pgf_mark = pgf_mark_map[(shape, filled)]
        mark_opts = ", mark options={solid}" if dash else ""
        coords = " ".join(f"({x:.3f},{y:.4f})" for x, y in xy)
        tex_plots.append(rf"\addplot[{tcolor}, {style}, mark={pgf_mark}, mark size=1.6pt{mark_opts}] coordinates {{{coords}}};")
        tex_plots.append(rf"\addlegendentry{{{_latex_escape(short_lbl)}}}")

    # Optional Dekoninck-style cascade router gain baseline.
    if isinstance(gain_curve, Sequence) and len(gain_curve) >= 2:
        g_sorted = sorted(
            [p for p in gain_curve if isinstance(p, Mapping) and _is_finite_num(p.get("mean_latency_ms")) and _is_finite_num(p.get("macro_f1"))],
            key=lambda p: float(p["mean_latency_ms"]),
        )
        if len(g_sorted) >= 2:
            xy = [(float(p["mean_latency_ms"]), float(p["macro_f1"])) for p in g_sorted]
            lines.append(_svg_polyline([(_x(x), _y(y)) for x, y in xy], OI_AMBER, width=2.0, dash="2,2"))
            for x, y in xy:
                lines.append(_svg_marker("square", _x(x), _y(y), 2.8, OI_AMBER, filled=False))
            g_hv = gain_info.get("hypervolume") if isinstance(gain_info, Mapping) else None
            g_lbl = f"Cascade gain ({float(g_hv):.2f})" if _is_finite_num(g_hv) else "Cascade gain"
            legend_items.append((g_lbl, OI_AMBER, "2,2", "square"))
            coords = " ".join(f"({x:.3f},{y:.4f})" for x, y in xy)
            tex_plots.append(rf"\addplot[oiAmber, dashdotted, thick, mark=square, mark size=1.6pt, mark options={{solid}}] coordinates {{{coords}}};")
            tex_plots.append(rf"\addlegendentry{{{_latex_escape(g_lbl)}}}")

    # Single-tier anchor markers (rule_only, tier1_only, tier2_only).
    anchors = [
        ("rule_only", "T0", 6.0, -7.0, "west"),
        ("tier1_only", "T1", 6.0, 12.0, "west"),
        ("tier2_only", "T2", -18.0, -8.0, "east"),
    ]
    for pol, tag, dx, dy, t_anchor in anchors:
        pts_raw = curves.get(pol)
        if not isinstance(pts_raw, Sequence) or not pts_raw:
            continue
        p0 = pts_raw[0]
        if isinstance(p0, Mapping) and _is_finite_num(p0.get("mean_latency_ms")) and _is_finite_num(p0.get("macro_f1")):
            ax, ay = _x(float(p0["mean_latency_ms"])), _y(float(p0["macro_f1"]))
            lines.append(_svg_marker("diamond", ax, ay, 5.2, OI_BLACK, filled=True))
            lines.append(
                f'  <text x="{ax + dx:.1f}" y="{ay + dy:.1f}" font-family="{_svg_escape(_FONT_STACK)}" '
                f'font-size="10" font-weight="700" fill="{OI_BLACK}">{_svg_escape(tag)}</text>'
            )
            tex_plots.append(
                rf"\node[anchor={t_anchor}, font=\scriptsize\bfseries] at (axis cs:{float(p0['mean_latency_ms']):.3f},{float(p0['macro_f1']):.4f}) {{{tag}}};"
            )

    # Legend box.
    lx = px0 + pw + 18.0
    ly = py0 + 10.0
    lines.append(f'  <rect x="{lx - 8:.1f}" y="{ly - 8:.1f}" width="186" height="{len(legend_items) * 20 + 28}" rx="5" fill="#F8FAFC" stroke="{OI_GRID}"/>')
    lines.append(f'  <text x="{lx:.1f}" y="{ly + 5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="9.5" font-weight="700" fill="{OI_SLATE}">Policy (2D HV)</text>')
    cur_y = ly + 22.0
    for text, color, dash, shape in legend_items:
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'  <line x1="{lx:.1f}" y1="{cur_y:.1f}" x2="{lx + 22:.1f}" y2="{cur_y:.1f}" stroke="{color}" stroke-width="2"{dash_attr}/>')
        if shape != "line":
            lines.append(_svg_marker(shape, lx + 11.0, cur_y, 2.8, color, filled=(not dash)))
        lines.append(f'  <text x="{lx + 28:.1f}" y="{cur_y + 3.5:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_AXIS}">{_svg_escape(text)}</text>')
        cur_y += 20.0

    lines.extend(_svg_watermark_overlay(W, H, smoke))
    lines.append("</svg>\n")
    svg_path = _write_text(out_dir / "routing_pareto.svg", "\n".join(lines))

    cap_prefix = f"\\textbf{{{_latex_escape(SMOKE_STAMP)}}} --- " if smoke else ""
    tex_lines = [
        *_tikz_preamble(data_regime),
        r"\begin{figure}[t]",
        r"\centering",
        r"\begin{tikzpicture}",
        r"\begin{axis}[",
        r"  width=0.66\linewidth,",
        r"  height=5.6cm,",
        rf"  xmin={x_lo:.2f}, xmax={x_max:.2f}, ymin={f1_min:.2f}, ymax={f1_max:.2f},",
        r"  xlabel={Mean CPU Latency (ms)},",
        r"  ylabel={Macro-F1},",
        r"  grid=major, grid style={gray!20},",
        r"  legend pos=outer north east,",
        r"  legend cell align=left,",
        r"  font=\small,",
        r"]",
        *tex_plots,
        *_tikz_watermark_node(smoke),
        r"\end{axis}",
        r"\end{tikzpicture}",
        f"\\caption{{{cap_prefix}{_latex_escape(f'Adaptive routing Pareto frontier: Macro-F1 vs. mean CPU latency across Tier-2 budgets ({subtitle}). Shaded band shows random IQR.')}}}",
        r"\label{fig:routing_pareto}",
        r"\end{figure}",
        "",
    ]
    tex_path = _write_text(out_dir / "routing_pareto.tex", "\n".join(tex_lines))
    return [svg_path, tex_path]


# ---------------------------------------------------------------------------
# Figure 4: Retrieval Ablation Grouped Bar Chart (with 95% Bootstrap CI)
# ---------------------------------------------------------------------------

def _render_retrieval_ablation(results: Mapping[str, Any], out_dir: Path, smoke: bool) -> List[Path]:
    ret = results.get("retrieval")
    if not isinstance(ret, Mapping):
        return []
    summary = ret.get("summary")
    if not isinstance(summary, Sequence) or not summary:
        return []

    data_regime = SMOKE_STAMP if smoke else str(results.get("data_regime") or "FROZEN_EVAL")
    n_q = summary[0].get("n_queries") if isinstance(summary[0], Mapping) else None
    subtitle = f"n = {n_q} queries | Error bars: 95% bootstrap CI" if n_q is not None else "Error bars: 95% bootstrap CI"

    metrics = [
        ("recall_at_5", "recall_at_5_ci_low", "recall_at_5_ci_high", "Recall@5", OI_BLUE, "oiBlue"),
        ("mrr_at_10", "mrr_at_10_ci_low", "mrr_at_10_ci_high", "MRR@10", OI_GREEN, "oiGreen"),
        ("ndcg_at_10", "ndcg_at_10_ci_low", "ndcg_at_10_ci_high", "nDCG@10", OI_VERMILION, "oiVermilion"),
    ]
    engines = [str(r.get("engine") or f"eng_{i}") for i, r in enumerate(summary) if isinstance(r, Mapping)]
    rows = [r for r in summary if isinstance(r, Mapping)]
    if not rows:
        return []

    W, H = 760, 440
    px0, pw = 68.0, 520.0
    py0, ph = (88.0 if smoke else 66.0), 278.0
    y_max = 1.05

    def _y(v: float) -> float:
        return py0 + ph - (max(0.0, min(y_max, v)) / y_max) * ph

    lines = _svg_open(
        W,
        H,
        "Retrieval Metric Ablation",
        "Grouped bar chart comparing Recall@5, MRR@10, and nDCG@10 across retrieval engines with 95% bootstrap confidence intervals.",
    )
    lines.extend(_svg_header_and_watermark(W, H, "Retrieval Ablation (95% Bootstrap CIs)", subtitle, smoke))
    lines.append(f'  <rect x="{px0:.1f}" y="{py0:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#FAFCFE" stroke="{OI_AXIS}" stroke-width="1"/>')

    for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        gy = _y(t)
        lines.append(f'  <line x1="{px0:.1f}" y1="{gy:.2f}" x2="{px0 + pw:.1f}" y2="{gy:.2f}" stroke="{OI_GRID}" stroke-width="1"/>')
        lines.append(f'  <text x="{px0 - 8:.1f}" y="{gy + 4:.2f}" text-anchor="end" font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_fmt_tick(t)}</text>')

    lines.append(f'  <text x="22" y="{py0 + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 22 {py0 + ph / 2:.1f})" font-family="{_svg_escape(_FONT_STACK)}" font-size="11.5" font-weight="600" fill="{OI_AXIS}">Score</text>')

    n_eng = len(rows)
    n_met = len(metrics)
    group_w = pw / max(1, n_eng)
    bar_w = min(38.0, (group_w * 0.72) / n_met)
    cluster_w = bar_w * n_met + 4.0 * (n_met - 1)

    for ei, row in enumerate(rows):
        gcx = px0 + group_w * (ei + 0.5)
        start_x = gcx - cluster_w / 2.0
        for mi, (mk, lo_k, hi_k, _, color, _) in enumerate(metrics):
            val = row.get(mk)
            bx = start_x + mi * (bar_w + 4.0)
            bcx = bx + bar_w / 2.0
            if not _is_finite_num(val):
                lines.append(
                    f'  <text x="{bcx:.2f}" y="{py0 + ph - 8:.1f}" text-anchor="middle" '
                    f'font-family="{_svg_escape(_FONT_STACK)}" font-size="10" fill="{OI_SLATE}">&#8212;</text>'
                )
                continue
            v = float(val)
            by = _y(v)
            bh = max(0.0, py0 + ph - by)
            lines.append(
                f'  <rect x="{bx:.2f}" y="{by:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" '
                f'rx="2" fill="{color}" opacity="0.88"/>'
            )
            label_y = by - 5.0
            lo_v, hi_v = row.get(lo_k), row.get(hi_k)
            if _is_finite_num(lo_v) and _is_finite_num(hi_v):
                ylo, yhi = _y(float(lo_v)), _y(float(hi_v))
                lines.append(f'  <line x1="{bcx:.2f}" y1="{yhi:.2f}" x2="{bcx:.2f}" y2="{ylo:.2f}" stroke="{OI_BLACK}" stroke-width="1.3"/>')
                lines.append(f'  <line x1="{bcx - 4.0:.2f}" y1="{yhi:.2f}" x2="{bcx + 4.0:.2f}" y2="{yhi:.2f}" stroke="{OI_BLACK}" stroke-width="1.3"/>')
                lines.append(f'  <line x1="{bcx - 4.0:.2f}" y1="{ylo:.2f}" x2="{bcx + 4.0:.2f}" y2="{ylo:.2f}" stroke="{OI_BLACK}" stroke-width="1.3"/>')
                label_y = min(label_y, yhi - 5.0)
            lines.append(
                f'  <text x="{bcx:.2f}" y="{max(py0 + 10.0, label_y):.1f}" text-anchor="middle" '
                f'font-family="{_svg_escape(_FONT_STACK)}" font-size="9" font-weight="600" fill="{OI_AXIS}">{v:.2f}</text>'
            )
        lines.append(
            f'  <text x="{gcx:.2f}" y="{py0 + ph + 19:.1f}" text-anchor="middle" '
            f'font-family="{_svg_escape(_FONT_STACK)}" font-size="10.5" fill="{OI_AXIS}">{_svg_escape(engines[ei])}</text>'
        )

    # Legend.
    lx = px0 + pw + 18.0
    ly = py0 + 16.0
    lines.append(f'  <rect x="{lx - 8:.1f}" y="{ly - 12:.1f}" width="144" height="{n_met * 24 + 14}" rx="5" fill="#F8FAFC" stroke="{OI_GRID}"/>')
    for mi, (_, _, _, mlabel, color, _) in enumerate(metrics):
        ry = ly + mi * 24.0
        lines.append(f'  <rect x="{lx:.1f}" y="{ry:.1f}" width="14" height="12" rx="2" fill="{color}" opacity="0.88"/>')
        lines.append(f'  <text x="{lx + 22:.1f}" y="{ry + 10:.1f}" font-family="{_svg_escape(_FONT_STACK)}" font-size="11" fill="{OI_AXIS}">{_svg_escape(mlabel)}</text>')

    lines.extend(_svg_watermark_overlay(W, H, smoke))
    lines.append("</svg>\n")
    svg_path = _write_text(out_dir / "retrieval_ablation.svg", "\n".join(lines))

    # TikZ PGFPlots grouped ybar using numeric x coordinates for LaTeX-safe tick labels.
    cap_prefix = f"\\textbf{{{_latex_escape(SMOKE_STAMP)}}} --- " if smoke else ""
    xtick_idx = ",".join(str(i) for i in range(len(engines)))
    xtick_labels = ",".join(f"{{{_latex_escape(e)}}}" for e in engines)
    tex_plots: List[str] = []
    for mk, lo_k, hi_k, mlabel, _, tcolor in metrics:
        pts_strs = []
        for ei, row in enumerate(rows):
            val = row.get(mk)
            if not _is_finite_num(val):
                continue
            v = float(val)
            lo_v, hi_v = row.get(lo_k), row.get(hi_k)
            if _is_finite_num(lo_v) and _is_finite_num(hi_v):
                err_plus = max(0.0, float(hi_v) - v)
                err_minus = max(0.0, v - float(lo_v))
                pts_strs.append(f"({ei},{v:.4f}) += (0,{err_plus:.4f}) -= (0,{err_minus:.4f})")
            else:
                pts_strs.append(f"({ei},{v:.4f}) += (0,0) -= (0,0)")
        if pts_strs:
            tex_plots.append(
                rf"\addplot[fill={tcolor}!85, draw=none, error bars/y dir=both, error bars/y explicit, error bars/error bar style={{draw=black, thin}}] "
                rf"coordinates {{{' '.join(pts_strs)}}};"
            )
            tex_plots.append(rf"\addlegendentry{{{_latex_escape(mlabel)}}}")

    tex_lines = [
        *_tikz_preamble(data_regime),
        r"\begin{figure}[t]",
        r"\centering",
        r"\begin{tikzpicture}",
        r"\begin{axis}[",
        r"  ybar=4pt,",
        r"  bar width=11pt,",
        r"  width=0.78\linewidth,",
        r"  height=5.2cm,",
        r"  ymin=0, ymax=1.08,",
        r"  ylabel={Score},",
        rf"  xtick={{{xtick_idx}}},",
        rf"  xticklabels={{{xtick_labels}}},",
        r"  enlarge x limits=0.25,",
        r"  ymajorgrids=true, grid style={gray!20},",
        r"  legend pos=outer north east,",
        r"  legend cell align=left,",
        r"  font=\small,",
        r"]",
        *tex_plots,
        *_tikz_watermark_node(smoke),
        r"\end{axis}",
        r"\end{tikzpicture}",
        f"\\caption{{{cap_prefix}{_latex_escape(f'Retrieval metric ablation across engines ({subtitle}). Missing metrics are omitted, never imputed as zero.')}}}",
        r"\label{fig:retrieval_ablation}",
        r"\end{figure}",
        "",
    ]
    tex_path = _write_text(out_dir / "retrieval_ablation.tex", "\n".join(tex_lines))
    return [svg_path, tex_path]


def generate_figures(results: Mapping[str, Any], out_dir: Path | str) -> List[Path]:
    """Generate all applicable SVG + TikZ publication figures from ``results``."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    smoke = _is_smoke(results)

    emitted: List[Path] = []
    emitted.extend(_render_reliability_diagram(results, target, smoke))
    emitted.extend(_render_risk_coverage(results, target, smoke))
    emitted.extend(_render_routing_pareto(results, target, smoke))
    emitted.extend(_render_retrieval_ablation(results, target, smoke))
    return emitted


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate pure-stdlib SVG + TikZ publication figures from results.json")
    parser.add_argument("--results", required=True, help="Path to results.json emitted by run_paper_experiments.py")
    parser.add_argument("--out-dir", required=True, help="Output directory for .svg and .tex figures")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    results_path = Path(args.results)
    results = json.loads(results_path.read_text(encoding="utf-8-sig"))
    if not isinstance(results, dict):
        raise ValueError(f"{results_path}: expected top-level JSON object")
    paths = generate_figures(results, Path(args.out_dir))
    stamp = SMOKE_STAMP if _is_smoke(results) else str(results.get("data_regime") or "FROZEN_EVAL")
    print(f"[{stamp}] Generated {len(paths)} figure files in {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
