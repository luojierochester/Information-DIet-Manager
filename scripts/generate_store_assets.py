"""Deterministic pure-Python Chrome Web Store (CWS) graphic asset generator.

Generates Spatial Liquid Glass promotional visuals and the CWS store icon using
only the Python standard library (`math`, `struct`, `zlib`), reusing the brand
geometry and color helpers from `scripts/generate_brand_icons.py`.

Outputs:
- chrome-extension/store-assets/store-icon-128.png   (128x128, 32-bit RGBA, 96x96 centered art + 16px transparent margin)
- chrome-extension/store-assets/promo-small-440x280.png   (440x280, 24-bit RGB, no alpha)
- chrome-extension/store-assets/promo-marquee-1400x560.png (1400x560, 24-bit RGB, no alpha)
"""
from __future__ import annotations

import math
from pathlib import Path
import struct
import sys
from typing import List, Sequence, Tuple
import zlib

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.generate_brand_icons import (  # noqa: E402
    _arc_distance,
    _blend_over,
    _clamp01,
    _lerp,
    _lerp_rgb,
    _png_chunk,
    _sample_icon_pixel,
    _smoothstep,
    encode_png_rgba,
)

RGB = Tuple[float, float, float]
RGBA = Tuple[float, float, float, float]
STORE_ASSETS_DIR = PROJECT_ROOT / "chrome-extension" / "store-assets"

METABOLISM_RINGS = (
    # (relative_radius, half_thickness, start_deg, sweep_deg, start_rgb, end_rgb)
    (0.65, 0.068, 0.0, 262.0, (0.063, 0.725, 0.506), (0.255, 0.890, 0.665)),
    (0.47, 0.064, 0.0, 214.0, (0.157, 0.686, 0.969), (0.443, 0.922, 0.988)),
    (0.29, 0.058, 0.0, 168.0, (0.545, 0.361, 0.965), (0.769, 0.710, 0.992)),
)


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """Encode an 8-bit 24-bit RGB PNG (color type 2, strictly no alpha channel)."""
    expected = width * height * 3
    if len(rgb) != expected:
        raise ValueError(f"Expected {expected} RGB bytes for {width}x{height}, got {len(rgb)}")
    stride = width * 3
    raw = bytearray((stride + 1) * height)
    for y in range(height):
        dst_off = y * (stride + 1)
        src_off = y * stride
        raw[dst_off] = 0  # Filter type 0 (None)
        raw[dst_off + 1 : dst_off + 1 + stride] = rgb[src_off : src_off + stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def _blend_rgb(dst: RGB, src: RGB, alpha: float) -> RGB:
    a = _clamp01(alpha)
    if a <= 1e-5:
        return dst
    inv = 1.0 - a
    return (dst[0] * inv + src[0] * a, dst[1] * inv + src[1] * a, dst[2] * inv + src[2] * a)


def _superellipse_sdf(dx: float, dy: float, half_w: float, half_h: float, exp_p: float = 4.4) -> float:
    """Approximate signed distance to a centered axis-aligned superellipse (negative inside)."""
    qx = abs(dx) / max(half_w, 1e-6)
    qy = abs(dy) / max(half_h, 1e-6)
    if qx == 0.0 and qy == 0.0:
        return -min(half_w, half_h)
    norm = (qx ** exp_p + qy ** exp_p) ** (1.0 / exp_p)
    scale = min(half_w, half_h) if abs(half_w - half_h) < 1e-3 else (
        half_w * qx + half_h * qy
    ) / max(qx + qy, 1e-6)
    return (norm - 1.0) * scale


def _rounded_rect_sdf(dx: float, dy: float, half_w: float, half_h: float, radius: float) -> float:
    """Exact signed distance to a centered rounded rectangle."""
    r = min(radius, half_w, half_h)
    qx = abs(dx) - (half_w - r)
    qy = abs(dy) - (half_h - r)
    ox = max(qx, 0.0)
    oy = max(qy, 0.0)
    return math.hypot(ox, oy) + min(max(qx, qy), 0.0) - r


def _segment_dist_and_t(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> Tuple[float, float]:
    vx, vy = x1 - x0, y1 - y0
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-6:
        return math.hypot(px - x0, py - y0), 0.0
    t = _clamp01(((px - x0) * vx + (py - y0) * vy) / seg_len_sq)
    return math.hypot(px - (x0 + vx * t), py - (y0 + vy * t)), t


def _draw_quad_bezier_dashed(
    buf: List[float],
    w: int,
    h: int,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    color: RGB,
    alpha: float,
    thickness: float,
    dash_px: float,
    gap_px: float,
    steps: int = 96,
    glow_width: float = 4.0,
) -> None:
    """Draw a smooth dashed quadratic Bezier arc directly into a float RGB buffer."""
    pts: List[Tuple[float, float, float]] = []
    arc_len = 0.0
    prev_x, prev_y = p0
    pts.append((prev_x, prev_y, 0.0))
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        arc_len += math.hypot(x - prev_x, y - prev_y)
        pts.append((x, y, arc_len))
        prev_x, prev_y = x, y

    period = dash_px + gap_px
    margin = int(math.ceil(thickness + glow_width + 2.0))
    for i in range(len(pts) - 1):
        x0, y0, s0 = pts[i]
        x1, y1, s1 = pts[i + 1]
        mid_s = 0.5 * (s0 + s1)
        if dash_px > 0.0 and period > 0.0 and (mid_s % period) > dash_px:
            continue
        # Soft fade at the very ends of the arc
        end_fade = _smoothstep(0.0, 0.08, i / max(len(pts) - 1, 1)) * (
            1.0 - _smoothstep(0.92, 1.0, i / max(len(pts) - 1, 1))
        )
        seg_alpha = alpha * end_fade
        if seg_alpha <= 1e-4:
            continue
        min_x = max(0, int(math.floor(min(x0, x1))) - margin)
        max_x = min(w - 1, int(math.ceil(max(x0, x1))) + margin)
        min_y = max(0, int(math.floor(min(y0, y1))) - margin)
        max_y = min(h - 1, int(math.ceil(max(y0, y1))) + margin)
        for py in range(min_y, max_y + 1):
            row_off = py * w * 3
            for px in range(min_x, max_x + 1):
                d, _ = _segment_dist_and_t(px + 0.5, py + 0.5, x0, y0, x1, y1)
                core = 1.0 - _smoothstep(thickness - 0.65, thickness + 0.65, d)
                glow = max(0.0, 1.0 - d / (thickness + glow_width)) ** 2.2 * 0.24
                a = _clamp01((core + glow) * seg_alpha)
                if a <= 1e-4:
                    continue
                idx = row_off + px * 3
                buf[idx] = buf[idx] * (1.0 - a) + color[0] * a
                buf[idx + 1] = buf[idx + 1] * (1.0 - a) + color[1] * a
                buf[idx + 2] = buf[idx + 2] * (1.0 - a) + color[2] * a


def _draw_circle_glow_node(
    buf: List[float],
    w: int,
    h: int,
    cx: float,
    cy: float,
    radius: float,
    color: RGB,
    halo_radius: float,
    halo_alpha: float = 0.42,
    core_alpha: float = 0.96,
    glass_ring: bool = True,
) -> None:
    max_r = max(halo_radius, radius + 3.0)
    min_x = max(0, int(math.floor(cx - max_r)))
    max_x = min(w - 1, int(math.ceil(cx + max_r)))
    min_y = max(0, int(math.floor(cy - max_r)))
    max_y = min(h - 1, int(math.ceil(cy + max_r)))
    for py in range(min_y, max_y + 1):
        dy = (py + 0.5) - cy
        row_off = py * w * 3
        for px in range(min_x, max_x + 1):
            dx = (px + 0.5) - cx
            d = math.hypot(dx, dy)
            if d > max_r:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = buf[idx], buf[idx + 1], buf[idx + 2]
            if d < halo_radius:
                ht = max(0.0, 1.0 - d / halo_radius) ** 2.4 * halo_alpha
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), color, ht)
            if glass_ring:
                ring_d = abs(d - (radius + 2.2))
                ra = (1.0 - _smoothstep(0.3, 1.2, ring_d)) * 0.28
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), (0.82, 0.94, 1.0), ra)
            ca = (1.0 - _smoothstep(radius - 0.65, radius + 0.65, d)) * core_alpha
            if ca > 1e-4:
                inner_tint = _lerp_rgb((1.0, 0.99, 0.96), color, _clamp01(d / max(radius, 1e-4)))
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), inner_tint, ca)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _draw_spark(
    buf: List[float],
    w: int,
    h: int,
    cx: float,
    cy: float,
    spark_r: float,
    outer_color: RGB = (0.984, 0.733, 0.137),
    glow_scale: float = 2.6,
) -> None:
    max_r = spark_r * glow_scale
    min_x = max(0, int(math.floor(cx - max_r)))
    max_x = min(w - 1, int(math.ceil(cx + max_r)))
    min_y = max(0, int(math.floor(cy - max_r)))
    max_y = min(h - 1, int(math.ceil(cy + max_r)))
    for py in range(min_y, max_y + 1):
        dy = (py + 0.5) - cy
        row_off = py * w * 3
        for px in range(min_x, max_x + 1):
            dx = (px + 0.5) - cx
            dist = math.hypot(dx, dy)
            if dist > max_r:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = buf[idx], buf[idx + 1], buf[idx + 2]
            glow_a = max(0.0, 1.0 - dist / max_r) ** 2.3 * 0.42
            r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), outer_color, glow_a)
            ax = abs(dx) / spark_r
            ay = abs(dy) / spark_r
            star_norm = (ax ** 0.62 + ay ** 0.62) ** (1.0 / 0.62)
            star_sdf = (star_norm - 1.0) * spark_r
            star_a = 1.0 - _smoothstep(-0.75, 0.75, star_sdf)
            if star_a > 1e-4:
                star_rgb = _lerp_rgb((1.0, 0.985, 0.88), outer_color, _clamp01(star_norm * 0.82))
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), star_rgb, star_a)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _draw_hairline_ring(
    buf: List[float],
    w: int,
    h: int,
    cx: float,
    cy: float,
    radius: float,
    half_w: float,
    color: RGB,
    alpha: float,
) -> None:
    max_r = radius + half_w + 2.0
    min_r = max(0.0, radius - half_w - 2.0)
    min_x = max(0, int(math.floor(cx - max_r)))
    max_x = min(w - 1, int(math.ceil(cx + max_r)))
    min_y = max(0, int(math.floor(cy - max_r)))
    max_y = min(h - 1, int(math.ceil(cy + max_r)))
    for py in range(min_y, max_y + 1):
        dy = (py + 0.5) - cy
        row_off = py * w * 3
        for px in range(min_x, max_x + 1):
            dx = (px + 0.5) - cx
            dist = math.hypot(dx, dy)
            if dist < min_r or dist > max_r:
                continue
            d = abs(dist - radius)
            a = (1.0 - _smoothstep(half_w - 0.5, half_w + 0.7, d)) * alpha
            if a <= 1e-4:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = _blend_rgb((buf[idx], buf[idx + 1], buf[idx + 2]), color, a)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _draw_metabolism_rings(
    buf: List[float],
    w: int,
    h: int,
    cx: float,
    cy: float,
    outer_scale: float,
    track_alpha: float = 0.24,
    halo_strength: float = 0.28,
) -> None:
    max_r = outer_scale * 0.88
    min_x = max(0, int(math.floor(cx - max_r)))
    max_x = min(w - 1, int(math.ceil(cx + max_r)))
    min_y = max(0, int(math.floor(cy - max_r)))
    max_y = min(h - 1, int(math.ceil(cy + max_r)))
    inv_scale = 1.0 / outer_scale
    for py in range(min_y, max_y + 1):
        ny = ((py + 0.5) - cy) * inv_scale
        row_off = py * w * 3
        for px in range(min_x, max_x + 1):
            nx = ((px + 0.5) - cx) * inv_scale
            r_polar = math.hypot(nx, ny)
            if r_polar > 0.88:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = buf[idx], buf[idx + 1], buf[idx + 2]
            for radius, half_w, start_deg, sweep_deg, c_start, c_end in METABOLISM_RINGS:
                px_aa = 0.9 / outer_scale
                track_d = abs(r_polar - radius) - half_w * 0.88
                if track_d < px_aa * 1.5:
                    ta = (1.0 - _smoothstep(-px_aa, px_aa, track_d)) * track_alpha
                    r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), (0.45, 0.62, 0.82), ta)
                arc_d, prog = _arc_distance(nx, ny, radius, start_deg, sweep_deg)
                if arc_d < half_w + 0.14:
                    arc_rgb = _lerp_rgb(c_start, c_end, prog)
                    halo_a = max(0.0, 1.0 - max(0.0, arc_d - half_w) / 0.12) ** 2.2 * halo_strength
                    r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), arc_rgb, halo_a)
                    stroke_a = 1.0 - _smoothstep(half_w - px_aa, half_w + px_aa, arc_d)
                    if stroke_a > 1e-4:
                        r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), arc_rgb, stroke_a)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _draw_glass_card(
    buf: List[float],
    w: int,
    h: int,
    cx: float,
    cy: float,
    half_w: float,
    half_h: float,
    radius: float,
    fill_top: RGB = (0.088, 0.155, 0.285),
    fill_bottom: RGB = (0.043, 0.086, 0.175),
    fill_alpha: float = 0.62,
    border_w: float = 1.6,
    rim_strength: float = 0.50,
    shadow_size: float = 22.0,
    superellipse: bool = False,
) -> None:
    pad = int(math.ceil(shadow_size + 4.0))
    min_x = max(0, int(math.floor(cx - half_w)) - pad)
    max_x = min(w - 1, int(math.ceil(cx + half_w)) + pad)
    min_y = max(0, int(math.floor(cy - half_h)) - pad)
    max_y = min(h - 1, int(math.ceil(cy + half_h)) + pad)
    for py in range(min_y, max_y + 1):
        dy = (py + 0.5) - cy
        row_off = py * w * 3
        v_t = _clamp01((dy + half_h) / max(2.0 * half_h, 1.0))
        for px in range(min_x, max_x + 1):
            dx = (px + 0.5) - cx
            if superellipse:
                sdf = _superellipse_sdf(dx, dy, half_w, half_h, exp_p=4.4)
            else:
                sdf = _rounded_rect_sdf(dx, dy, half_w, half_h, radius)
            if sdf > shadow_size:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = buf[idx], buf[idx + 1], buf[idx + 2]
            if sdf > -1.0:
                # Soft ambient obsidian drop shadow
                sh_t = max(0.0, 1.0 - max(0.0, sdf) / shadow_size) ** 2.1
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), (0.008, 0.015, 0.032), sh_t * 0.52)
            inside = 1.0 - _smoothstep(-0.85, 0.85, sdf)
            if inside > 1e-4:
                u_t = _clamp01((dx + half_w) / max(2.0 * half_w, 1.0))
                tint = _lerp_rgb(fill_top, fill_bottom, _clamp01(0.65 * v_t + 0.35 * u_t))
                # Upper-left specular sheen across the frosted glass surface
                sheen = max(0.0, 1.0 - (u_t * 0.72 + v_t * 1.15)) ** 1.8 * 0.14
                tint = _lerp_rgb(tint, (0.72, 0.90, 1.0), sheen)
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), tint, inside * fill_alpha)
                # Specular inner rim border (stronger top-left, subtle cyan edge bottom-right)
                band = inside * _smoothstep(-(border_w + 0.85), -border_w + 0.85, sdf)
                if band > 1e-4:
                    nx = dx / max(half_w, 1.0)
                    ny = dy / max(half_h, 1.0)
                    light = _clamp01((-nx * 0.62 - ny * 0.78 + 1.0) * 0.56)
                    rim_color = _lerp_rgb((0.36, 0.68, 0.95), (0.86, 0.96, 1.0), light)
                    rim_a = band * (0.14 + rim_strength * light)
                    r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), rim_color, rim_a)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _draw_progress_bar(
    buf: List[float],
    w: int,
    h: int,
    x0: float,
    y_center: float,
    length: float,
    half_h: float,
    fill_ratio: float,
    c_start: RGB,
    c_end: RGB,
) -> None:
    cx = x0 + length * 0.5
    half_w = length * 0.5
    min_x = max(0, int(math.floor(x0 - 2.0)))
    max_x = min(w - 1, int(math.ceil(x0 + length + 2.0)))
    min_y = max(0, int(math.floor(y_center - half_h - 3.0)))
    max_y = min(h - 1, int(math.ceil(y_center + half_h + 3.0)))
    fill_len = max(half_h * 2.0, length * _clamp01(fill_ratio))
    fill_cx = x0 + fill_len * 0.5
    fill_hw = fill_len * 0.5
    for py in range(min_y, max_y + 1):
        dy = (py + 0.5) - y_center
        row_off = py * w * 3
        for px in range(min_x, max_x + 1):
            dx_full = (px + 0.5) - cx
            sdf_bg = _rounded_rect_sdf(dx_full, dy, half_w, half_h, half_h)
            if sdf_bg > 2.0:
                continue
            idx = row_off + px * 3
            r_c, g_c, b_c = buf[idx], buf[idx + 1], buf[idx + 2]
            ta = (1.0 - _smoothstep(-0.7, 0.7, sdf_bg)) * 0.24
            r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), (0.52, 0.70, 0.90), ta)
            sdf_fg = _rounded_rect_sdf((px + 0.5) - fill_cx, dy, fill_hw, half_h, half_h)
            if sdf_fg < 1.2:
                prog = _clamp01(((px + 0.5) - x0) / max(fill_len, 1.0))
                fg_rgb = _lerp_rgb(c_start, c_end, prog)
                fa = (1.0 - _smoothstep(-0.7, 0.7, sdf_fg)) * 0.94
                r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), fg_rgb, fa)
            buf[idx] = r_c
            buf[idx + 1] = g_c
            buf[idx + 2] = b_c


def _make_nebula_canvas(
    w: int,
    h: int,
    glows: Sequence[Tuple[float, float, float, float, RGB, float]],
    base_top: RGB = (0.020, 0.036, 0.082),
    base_bottom: RGB = (0.038, 0.072, 0.145),
    grid_step: int = 8,
) -> List[float]:
    """Render smooth obsidian + radial nebula background via bilinear upsampling."""
    gw = max(2, (w + grid_step - 1) // grid_step + 1)
    gh = max(2, (h + grid_step - 1) // grid_step + 1)
    grid: List[Tuple[float, float, float]] = []
    for gy in range(gh):
        v = min(1.0, (gy * grid_step) / max(h - 1, 1))
        for gx in range(gw):
            u = min(1.0, (gx * grid_step) / max(w - 1, 1))
            diag = _clamp01(u * 0.48 + v * 0.78)
            r_c, g_c, b_c = _lerp_rgb(base_top, base_bottom, diag)
            for cx_n, cy_n, rx_n, ry_n, col, strength in glows:
                dx = (u - cx_n) / rx_n
                dy = (v - cy_n) / ry_n
                d2 = dx * dx + dy * dy
                if d2 < 2.2:
                    falloff = math.exp(-d2 * 2.1) * strength
                    r_c, g_c, b_c = _blend_rgb((r_c, g_c, b_c), col, falloff)
            # Subtle vignette toward outer corners
            edge = math.hypot((u - 0.5) * 1.15, (v - 0.5) * 1.25)
            vig = _smoothstep(0.45, 1.15, edge) * 0.34
            r_c *= 1.0 - vig
            g_c *= 1.0 - vig
            b_c *= 1.0 - vig
            grid.append((r_c, g_c, b_c))

    buf = [0.0] * (w * h * 3)
    for py in range(h):
        fy = py / grid_step
        iy = min(gh - 2, int(fy))
        ty = fy - iy
        row0 = iy * gw
        row1 = (iy + 1) * gw
        out_row = py * w * 3
        for px in range(w):
            fx = px / grid_step
            ix = min(gw - 2, int(fx))
            tx = fx - ix
            c00 = grid[row0 + ix]
            c10 = grid[row0 + ix + 1]
            c01 = grid[row1 + ix]
            c11 = grid[row1 + ix + 1]
            idx = out_row + px * 3
            for ch in range(3):
                top = c00[ch] + (c10[ch] - c00[ch]) * tx
                bot = c01[ch] + (c11[ch] - c01[ch]) * tx
                buf[idx + ch] = top + (bot - top) * ty
    return buf


def _scatter_ambient_stars(buf: List[float], w: int, h: int, count: int, seed: int = 2026) -> None:
    """Deterministic soft ambient starfield dots (LCG PRNG, zero external deps)."""
    state = seed & 0xFFFFFFFF

    def rand01() -> float:
        nonlocal state
        state = (1664525 * state + 1013904223) & 0xFFFFFFFF
        return state / 4294967296.0

    palette: Sequence[RGB] = (
        (0.76, 0.92, 1.0),
        (0.55, 0.93, 0.80),
        (0.84, 0.78, 1.0),
        (1.0, 0.94, 0.78),
    )
    for _ in range(count):
        sx = rand01() * (w - 4) + 2.0
        sy = rand01() * (h - 4) + 2.0
        sr = 0.75 + rand01() * 1.15
        col = palette[int(rand01() * len(palette)) % len(palette)]
        alpha = 0.14 + rand01() * 0.34
        _draw_circle_glow_node(
            buf, w, h, sx, sy, sr, col, sr * 4.0, halo_alpha=alpha * 0.45, core_alpha=alpha, glass_ring=False
        )


def _float_buf_to_rgb_bytes(buf: Sequence[float]) -> bytes:
    return bytes(int(round(_clamp01(v) * 255.0)) for v in buf)


def render_store_icon_128() -> bytes:
    """Render 128x128 32-bit RGBA PNG with exact 96x96 centered artwork and 16px transparent margin."""
    canvas_size = 128
    margin = 16
    art_size = canvas_size - margin * 2  # 96
    supersample = 6
    inv_ss = 1.0 / supersample
    total_samples = float(supersample * supersample)
    # Remap [16, 112) so the brand squircle (sq_r=0.90) meets the 96x96 boundary cleanly
    # while fading to alpha=0 strictly before rows/cols 15 and 112.
    edge_scale = 0.90 / ((art_size * 0.5 - 0.15) / (art_size * 0.5))

    rgba = bytearray(canvas_size * canvas_size * 4)
    for py in range(margin, canvas_size - margin):
        for px in range(margin, canvas_size - margin):
            acc_r = 0.0
            acc_g = 0.0
            acc_b = 0.0
            acc_a = 0.0
            for sy in range(supersample):
                uy = (((py - margin) + (sy + 0.5) * inv_ss) * (2.0 / art_size)) - 1.0
                for sx in range(supersample):
                    ux = (((px - margin) + (sx + 0.5) * inv_ss) * (2.0 / art_size)) - 1.0
                    sr, sg, sb, sa = _sample_icon_pixel(ux * edge_scale, uy * edge_scale, art_size)
                    acc_r += sr * sa
                    acc_g += sg * sa
                    acc_b += sb * sa
                    acc_a += sa
            mean_a = acc_a / total_samples
            if mean_a <= 1e-4:
                continue
            # Ensure outermost non-zero pixels strictly sit within [16, 112)
            out_idx = (py * canvas_size + px) * 4
            rgba[out_idx] = int(round(_clamp01((acc_r / total_samples) / mean_a) * 255.0))
            rgba[out_idx + 1] = int(round(_clamp01((acc_g / total_samples) / mean_a) * 255.0))
            rgba[out_idx + 2] = int(round(_clamp01((acc_b / total_samples) / mean_a) * 255.0))
            rgba[out_idx + 3] = int(round(_clamp01(mean_a) * 255.0))
    return encode_png_rgba(canvas_size, canvas_size, bytes(rgba))


def render_promo_small_440x280() -> bytes:
    """Render 440x280 24-bit RGB (no alpha) Spatial Liquid Glass small promo tile."""
    w, h = 440, 280
    glows = (
        (0.24, 0.25, 0.34, 0.48, (0.045, 0.380, 0.310), 0.44),
        (0.74, 0.32, 0.36, 0.50, (0.075, 0.355, 0.560), 0.46),
        (0.50, 0.78, 0.42, 0.44, (0.240, 0.165, 0.470), 0.38),
        (0.50, 0.49, 0.18, 0.26, (0.480, 0.340, 0.080), 0.26),
    )
    buf = _make_nebula_canvas(w, h, glows, grid_step=6)
    _scatter_ambient_stars(buf, w, h, count=34, seed=440280)

    cx, cy = w * 0.5, h * 0.5
    # Concentric architectural reticle halos behind the central emblem card
    _draw_hairline_ring(buf, w, h, cx, cy, 108.0, 0.65, (0.36, 0.78, 0.94), 0.14)
    _draw_hairline_ring(buf, w, h, cx, cy, 146.0, 0.65, (0.28, 0.78, 0.66), 0.10)
    _draw_hairline_ring(buf, w, h, cx, cy, 184.0, 0.65, (0.64, 0.56, 0.96), 0.07)

    # Subtle flanking serendipity arcs and resonance nodes
    _draw_quad_bezier_dashed(
        buf, w, h, (54.0, 174.0), (112.0, 96.0), (168.0, 134.0),
        (0.28, 0.88, 0.72), alpha=0.55, thickness=1.1, dash_px=6.0, gap_px=5.5,
    )
    _draw_quad_bezier_dashed(
        buf, w, h, (272.0, 132.0), (328.0, 82.0), (384.0, 114.0),
        (0.32, 0.80, 0.98), alpha=0.55, thickness=1.1, dash_px=6.0, gap_px=5.5,
    )
    _draw_quad_bezier_dashed(
        buf, w, h, (86.0, 82.0), (138.0, 128.0), (166.0, 152.0),
        (0.68, 0.58, 0.98), alpha=0.38, thickness=0.95, dash_px=4.5, gap_px=5.5,
    )
    _draw_quad_bezier_dashed(
        buf, w, h, (274.0, 154.0), (326.0, 198.0), (364.0, 192.0),
        (0.98, 0.78, 0.28), alpha=0.40, thickness=0.95, dash_px=4.5, gap_px=5.5,
    )

    flanking_nodes = (
        (54.0, 174.0, 5.2, (0.14, 0.84, 0.62), 20.0),
        (86.0, 82.0, 4.0, (0.66, 0.54, 0.98), 16.0),
        (384.0, 114.0, 5.4, (0.28, 0.78, 0.99), 22.0),
        (364.0, 192.0, 4.2, (0.98, 0.78, 0.24), 17.0),
        (114.0, 214.0, 3.0, (0.45, 0.86, 0.98), 12.0),
        (330.0, 68.0, 3.0, (0.22, 0.88, 0.68), 12.0),
    )
    for nx, ny, nr, col, halo in flanking_nodes:
        _draw_circle_glow_node(buf, w, h, nx, ny, nr, col, halo)

    # Outer frosted Liquid Glass showcase card framing the hero icon
    _draw_glass_card(
        buf, w, h, cx, cy, half_w=104.0, half_h=92.0, radius=32.0,
        fill_top=(0.105, 0.190, 0.340), fill_bottom=(0.042, 0.088, 0.180),
        fill_alpha=0.52, border_w=1.4, rim_strength=0.48, shadow_size=26.0,
    )
    # Inner superellipse brand squircle with 3-ring metabolism emblem
    _draw_glass_card(
        buf, w, h, cx, cy, half_w=64.0, half_h=64.0, radius=24.0,
        fill_top=(0.058, 0.125, 0.255), fill_bottom=(0.032, 0.072, 0.155),
        fill_alpha=0.90, border_w=1.9, rim_strength=0.58, shadow_size=18.0,
        superellipse=True,
    )
    _draw_metabolism_rings(buf, w, h, cx, cy, outer_scale=66.0, track_alpha=0.25, halo_strength=0.30)
    _draw_spark(buf, w, h, cx, cy, spark_r=8.2, glow_scale=2.7)

    return encode_png_rgb(w, h, _float_buf_to_rgb_bytes(buf))


def render_promo_marquee_1400x560() -> bytes:
    """Render 1400x560 24-bit RGB (no alpha) widescreen Spatial Liquid Glass marquee."""
    w, h = 1400, 560
    glows = (
        (0.28, 0.42, 0.26, 0.56, (0.042, 0.390, 0.320), 0.48),
        (0.64, 0.26, 0.32, 0.52, (0.068, 0.340, 0.575), 0.46),
        (0.84, 0.68, 0.28, 0.50, (0.255, 0.160, 0.490), 0.42),
        (0.30, 0.50, 0.10, 0.22, (0.500, 0.350, 0.085), 0.25),
        (0.14, 0.78, 0.22, 0.40, (0.145, 0.140, 0.380), 0.30),
    )
    buf = _make_nebula_canvas(w, h, glows, grid_step=10)
    _scatter_ambient_stars(buf, w, h, count=78, seed=1400560)

    hero_cx, hero_cy = 408.0, 280.0
    # Sweeping architectural orbital arcs radiating from the hero emblem
    for radius, col, alpha in (
        (196.0, (0.34, 0.80, 0.96), 0.14),
        (268.0, (0.22, 0.80, 0.66), 0.10),
        (360.0, (0.64, 0.56, 0.98), 0.07),
        (480.0, (0.38, 0.74, 0.94), 0.045),
    ):
        _draw_hairline_ring(buf, w, h, hero_cx, hero_cy, radius, 0.85, col, alpha)

    # Dashed serendipity resonance bridges linking the hero emblem to constellation clusters
    arcs = (
        ((528.0, 232.0), (664.0, 114.0), (804.0, 132.0), (0.28, 0.90, 0.72), 0.64, 1.5, 9.0, 7.5),
        ((536.0, 304.0), (682.0, 258.0), (842.0, 314.0), (0.32, 0.80, 0.99), 0.60, 1.4, 8.5, 7.5),
        ((520.0, 344.0), (662.0, 456.0), (848.0, 444.0), (0.68, 0.56, 0.99), 0.52, 1.35, 7.5, 7.5),
        ((804.0, 132.0), (1020.0, 56.0), (1236.0, 126.0), (0.36, 0.84, 0.98), 0.48, 1.25, 7.0, 6.5),
        ((1236.0, 126.0), (1316.0, 258.0), (1302.0, 438.0), (0.22, 0.88, 0.68), 0.44, 1.2, 6.5, 6.5),
        ((848.0, 444.0), (1076.0, 524.0), (1302.0, 438.0), (0.98, 0.78, 0.28), 0.48, 1.25, 7.0, 7.0),
        ((152.0, 398.0), (206.0, 252.0), (284.0, 232.0), (0.24, 0.86, 0.66), 0.42, 1.2, 7.0, 7.0),
        ((182.0, 146.0), (252.0, 152.0), (298.0, 198.0), (0.64, 0.54, 0.98), 0.36, 1.15, 6.0, 6.5),
    )
    for p0, p1, p2, col, alpha, thick, dash, gap in arcs:
        _draw_quad_bezier_dashed(
            buf, w, h, p0, p1, p2, col, alpha=alpha, thickness=thick, dash_px=dash, gap_px=gap, steps=128
        )

    # Secondary translucent Spatial Liquid Glass cards on the right (abstract metabolism / digestion motif, zero text)
    _draw_glass_card(
        buf, w, h, 1020.0, 210.0, half_w=172.0, half_h=72.0, radius=22.0,
        fill_top=(0.095, 0.175, 0.320), fill_bottom=(0.042, 0.088, 0.180),
        fill_alpha=0.52, border_w=1.4, rim_strength=0.45, shadow_size=24.0,
    )
    _draw_progress_bar(buf, w, h, 884.0, 178.0, 272.0, 6.2, 0.82, (0.063, 0.725, 0.506), (0.255, 0.890, 0.665))
    _draw_progress_bar(buf, w, h, 884.0, 210.0, 272.0, 6.2, 0.64, (0.157, 0.686, 0.969), (0.443, 0.922, 0.988))
    _draw_progress_bar(buf, w, h, 884.0, 242.0, 272.0, 6.2, 0.48, (0.545, 0.361, 0.965), (0.769, 0.710, 0.992))

    # Floating lower glass digestion rhythm pill card (circadian bar spectrum motif, zero text)
    _draw_glass_card(
        buf, w, h, 1072.0, 368.0, half_w=186.0, half_h=60.0, radius=20.0,
        fill_top=(0.090, 0.165, 0.305), fill_bottom=(0.038, 0.080, 0.168),
        fill_alpha=0.50, border_w=1.35, rim_strength=0.42, shadow_size=22.0,
    )
    bar_specs = (
        (0.24, (0.36, 0.68, 0.96)),
        (0.42, (0.18, 0.82, 0.64)),
        (0.68, (0.12, 0.86, 0.60)),
        (0.92, (0.25, 0.88, 0.68)),
        (0.58, (0.24, 0.78, 0.98)),
        (0.36, (0.58, 0.48, 0.96)),
        (0.76, (0.28, 0.80, 0.99)),
        (0.84, (0.14, 0.85, 0.62)),
        (0.48, (0.68, 0.56, 0.98)),
        (0.62, (0.98, 0.78, 0.24)),
        (0.38, (0.26, 0.76, 0.97)),
    )
    for idx_b, (frac, col) in enumerate(bar_specs):
        bx = 918.0 + idx_b * 28.0
        bh = 12.0 + frac * 50.0
        by_bottom = 398.0
        bar_cy = by_bottom - bh * 0.5
        _draw_glass_card(
            buf, w, h, bx + 6.0, bar_cy, half_w=6.5, half_h=bh * 0.5, radius=5.0,
            fill_top=_lerp_rgb(col, (1.0, 1.0, 1.0), 0.22), fill_bottom=col,
            fill_alpha=0.82, border_w=0.8, rim_strength=0.22, shadow_size=6.0,
        )

    # Outer Liquid Glass hero frame & central 3-ring brand squircle emblem
    _draw_glass_card(
        buf, w, h, hero_cx, hero_cy, half_w=172.0, half_h=172.0, radius=48.0,
        fill_top=(0.105, 0.192, 0.345), fill_bottom=(0.040, 0.084, 0.175),
        fill_alpha=0.46, border_w=1.8, rim_strength=0.52, shadow_size=38.0,
        superellipse=True,
    )
    _draw_glass_card(
        buf, w, h, hero_cx, hero_cy, half_w=126.0, half_h=126.0, radius=36.0,
        fill_top=(0.056, 0.122, 0.252), fill_bottom=(0.030, 0.070, 0.150),
        fill_alpha=0.92, border_w=2.4, rim_strength=0.60, shadow_size=26.0,
        superellipse=True,
    )
    _draw_metabolism_rings(buf, w, h, hero_cx, hero_cy, outer_scale=130.0, track_alpha=0.26, halo_strength=0.30)
    _draw_spark(buf, w, h, hero_cx, hero_cy, spark_r=15.5, glow_scale=2.9)

    # Constellation anchor nodes placed cleanly in negative space around glass cards
    constellation_nodes = (
        (804.0, 132.0, 8.8, (0.12, 0.86, 0.64), 34.0),
        (1236.0, 126.0, 8.2, (0.28, 0.80, 0.99), 30.0),
        (842.0, 314.0, 9.2, (0.24, 0.78, 0.99), 36.0),
        (848.0, 444.0, 8.2, (0.68, 0.56, 0.98), 32.0),
        (1302.0, 438.0, 7.6, (0.98, 0.78, 0.24), 28.0),
        (152.0, 398.0, 7.2, (0.14, 0.84, 0.62), 28.0),
        (182.0, 146.0, 6.2, (0.66, 0.54, 0.98), 24.0),
        (706.0, 88.0, 5.2, (0.36, 0.86, 0.98), 20.0),
        (728.0, 486.0, 5.0, (0.98, 0.80, 0.30), 20.0),
        (1292.0, 96.0, 5.6, (0.66, 0.58, 0.98), 22.0),
        (1338.0, 494.0, 5.4, (0.16, 0.84, 0.66), 22.0),
    )
    for nx, ny, nr, col, halo in constellation_nodes:
        _draw_circle_glow_node(buf, w, h, nx, ny, nr, col, halo)

    return encode_png_rgb(w, h, _float_buf_to_rgb_bytes(buf))


def generate_all_store_assets(output_dir: Path = STORE_ASSETS_DIR) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    targets = (
        ("store-icon-128.png", render_store_icon_128),
        ("promo-small-440x280.png", render_promo_small_440x280),
        ("promo-marquee-1400x560.png", render_promo_marquee_1400x560),
    )
    written: List[Path] = []
    for filename, renderer in targets:
        dest = output_dir / filename
        dest.write_bytes(renderer())
        written.append(dest)
    return written


if __name__ == "__main__":
    paths = generate_all_store_assets()
    for p in paths:
        rel = p.relative_to(PROJECT_ROOT) if p.is_relative_to(PROJECT_ROOT) else p
        print(f"Generated {rel} ({p.stat().st_size} bytes)")
