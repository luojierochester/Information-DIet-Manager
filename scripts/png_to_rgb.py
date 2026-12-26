"""Pure-stdlib PNG RGBA -> 24-bit RGB (color_type=2) flattener and verifier.

Zero third-party dependencies (no Pillow required). Supports standard 8-bit
non-interlaced PNG inputs with any scanline filter type (0=None, 1=Sub, 2=Up,
3=Average, 4=Paeth) and color types 2 (RGB) or 6 (RGBA). Always emits a clean,
metadata-free 8-bit 24-bit RGB PNG (color_type=2, filter=0) containing only
IHDR, IDAT, and IEND chunks with verified CRC-32 checksums.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import secrets
import struct
import sys
import time
from typing import Dict, List, Optional, Tuple
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def parse_hex_color(value: str) -> Tuple[int, int, int]:
    """Parse ``#rrggbb`` or ``rrggbb`` into an ``(r, g, b)`` integer tuple."""
    match = _HEX_COLOR_RE.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Expected 6-digit hex color (e.g. #060b14), got {value!r}")
    raw = match.group(1)
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> bytearray:
    stride = width * bpp
    expected_len = height * (stride + 1)
    if len(raw) != expected_len:
        raise ValueError(f"Unexpected decompressed PNG payload length: {len(raw)} != {expected_len}")

    out = bytearray(height * stride)
    prev_row = bytearray(stride)

    for y in range(height):
        src_off = y * (stride + 1)
        filter_type = raw[src_off]
        row = bytearray(raw[src_off + 1 : src_off + 1 + stride])
        if filter_type == 0:
            pass
        elif filter_type == 1:  # Sub
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filter_type == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif filter_type == 3:  # Average
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                row[i] = (row[i] + ((left + up) >> 1)) & 0xFF
        elif filter_type == 4:  # Paeth
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter type {filter_type} on row {y}")

        dst_off = y * stride
        out[dst_off : dst_off + stride] = row
        prev_row = row

    return out


def parse_png(data: bytes, *, require_filter_zero: bool = False) -> Dict[str, object]:
    """Validate PNG signature, chunk CRCs, structure, and return decoded pixel info."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Invalid PNG signature")

    pos = 8
    ihdr: Optional[Tuple[int, int, int, int, int, int, int]] = None
    idat_parts: List[bytes] = []
    chunk_types: List[str] = []
    saw_idat = False
    after_idat = False
    saw_iend = False
    trns_payload: Optional[bytes] = None

    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError("Truncated PNG chunk header")
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_end = pos + 12 + length
        if chunk_end > len(data):
            raise ValueError("Truncated PNG chunk payload")
        ctype = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        crc_actual = struct.unpack(">I", data[pos + 8 + length : chunk_end])[0]
        crc_expected = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        if crc_actual != crc_expected:
            raise ValueError(f"CRC mismatch on chunk {ctype!r}: {crc_actual:#x} != {crc_expected:#x}")

        chunk_name = ctype.decode("ascii", errors="replace")
        if not chunk_types and ctype != b"IHDR":
            raise ValueError(f"First PNG chunk must be IHDR, got {chunk_name!r}")
        chunk_types.append(chunk_name)
        if ctype == b"IHDR":
            if ihdr is not None:
                raise ValueError("Duplicate IHDR chunk")
            if length != 13:
                raise ValueError(f"Invalid IHDR length: {length}")
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif ctype == b"tRNS":
            if trns_payload is not None:
                raise ValueError("Duplicate tRNS chunk")
            if saw_idat:
                raise ValueError("tRNS chunk must appear before IDAT")
            trns_payload = payload
        elif ctype == b"IDAT":
            if after_idat:
                raise ValueError("Non-contiguous IDAT chunks")
            saw_idat = True
            idat_parts.append(payload)
        elif ctype == b"IEND":
            if length != 0:
                raise ValueError(f"Invalid IEND length: {length}")
            saw_iend = True
            pos = chunk_end
            break
        elif saw_idat:
            after_idat = True
        pos = chunk_end

    if ihdr is None:
        raise ValueError("Missing IHDR chunk")
    if not saw_iend:
        raise ValueError("Missing IEND chunk")
    if pos != len(data):
        raise ValueError("Trailing bytes after IEND chunk")
    if not idat_parts:
        raise ValueError("Missing IDAT chunk")

    width, height, bit_depth, color_type, comp, flt, interlace = ihdr
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid dimensions: {width}x{height}")
    if bit_depth != 8:
        raise ValueError(f"Unsupported bit depth {bit_depth}; expected 8")
    if color_type not in (2, 6):
        raise ValueError(f"Unsupported color_type {color_type}; expected 2 (RGB) or 6 (RGBA)")
    if (comp, flt, interlace) != (0, 0, 0):
        raise ValueError(f"Unsupported PNG compression/filter/interlace tuple: {(comp, flt, interlace)}")

    trns_rgb: Optional[Tuple[int, int, int]] = None
    if trns_payload is not None:
        if color_type == 6:
            raise ValueError("tRNS chunk is invalid for RGBA (color_type=6) PNG")
        if len(trns_payload) != 6:
            raise ValueError(f"Invalid RGB tRNS length: {len(trns_payload)} != 6")
        trns_rgb = struct.unpack(">HHH", trns_payload)

    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    expected_len = height * (stride + 1)
    decomp = zlib.decompressobj()
    decompressed = decomp.decompress(b"".join(idat_parts), expected_len + 1)
    if len(decompressed) <= expected_len:
        decompressed += decomp.flush()
    if len(decompressed) != expected_len or decomp.unconsumed_tail:
        raise ValueError(
            f"Unexpected decompressed PNG payload length: {len(decompressed)} != {expected_len}"
        )

    filter_types_seen = {decompressed[y * (stride + 1)] for y in range(height)}
    if require_filter_zero and filter_types_seen != {0}:
        raise ValueError(f"Expected filter type 0 on all scanlines, saw {sorted(filter_types_seen)}")

    pixels = _unfilter_scanlines(decompressed, width, height, bpp)
    return {
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "bpp": bpp,
        "chunk_types": chunk_types,
        "filter_types": sorted(filter_types_seen),
        "has_trns": trns_payload is not None,
        "trns_rgb": trns_rgb,
        "pixels": bytes(pixels),
    }


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """Encode an 8-bit 24-bit RGB PNG (color_type=2, filter=0, strictly no alpha)."""
    expected = width * height * 3
    if len(rgb) != expected:
        raise ValueError(f"Expected {expected} RGB bytes for {width}x{height}, got {len(rgb)}")
    stride = width * 3
    raw = bytearray((stride + 1) * height)
    for y in range(height):
        dst_off = y * (stride + 1)
        src_off = y * stride
        raw[dst_off] = 0
        raw[dst_off + 1 : dst_off + 1 + stride] = rgb[src_off : src_off + stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), level=9)
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def flatten_to_rgb_png(data: bytes, bg_rgb: Tuple[int, int, int] = (6, 11, 20)) -> bytes:
    """Convert an RGB or RGBA 8-bit PNG into a clean 24-bit RGB (color_type=2) PNG."""
    info = parse_png(data)
    width = int(info["width"])
    height = int(info["height"])
    color_type = int(info["color_type"])
    pixels = info["pixels"]
    assert isinstance(pixels, (bytes, bytearray))

    if color_type == 2:
        trns_rgb = info.get("trns_rgb")
        if trns_rgb is not None:
            tr, tg, tb = trns_rgb
            br, bg, bb = bg_rgb
            out = bytearray(pixels)
            for off in range(0, len(out), 3):
                if out[off] == tr and out[off + 1] == tg and out[off + 2] == tb:
                    out[off] = br
                    out[off + 1] = bg
                    out[off + 2] = bb
            rgb_bytes = bytes(out)
        else:
            rgb_bytes = bytes(pixels)
    else:
        br, bg, bb = bg_rgb
        pixel_count = width * height
        out = bytearray(pixel_count * 3)
        for i in range(pixel_count):
            si = i * 4
            di = i * 3
            a = pixels[si + 3]
            if a == 255:
                out[di] = pixels[si]
                out[di + 1] = pixels[si + 1]
                out[di + 2] = pixels[si + 2]
            elif a == 0:
                out[di] = br
                out[di + 1] = bg
                out[di + 2] = bb
            else:
                inv = 255 - a
                out[di] = (pixels[si] * a + br * inv + 127) // 255
                out[di + 1] = (pixels[si + 1] * a + bg * inv + 127) // 255
                out[di + 2] = (pixels[si + 2] * a + bb * inv + 127) // 255
        rgb_bytes = bytes(out)

    return encode_png_rgb(width, height, rgb_bytes)


def compute_pixel_stats(rgb: bytes, stride_pixels: int = 37) -> Dict[str, object]:
    """Compute sampled color variance and unique RGB triples to reject blank images."""
    if len(rgb) % 3 != 0 or not rgb:
        raise ValueError("Invalid non-empty RGB buffer")
    total_pixels = len(rgb) // 3
    step = max(1, stride_pixels)
    samples: List[Tuple[int, int, int]] = []
    sum_r = sum_g = sum_b = 0
    for idx in range(0, total_pixels, step):
        off = idx * 3
        r, g, b = rgb[off], rgb[off + 1], rgb[off + 2]
        samples.append((r, g, b))
        sum_r += r
        sum_g += g
        sum_b += b
    n = len(samples)
    mean_r, mean_g, mean_b = sum_r / n, sum_g / n, sum_b / n
    var_sum = sum((r - mean_r) ** 2 + (g - mean_g) ** 2 + (b - mean_b) ** 2 for r, g, b in samples)
    stddev = math.sqrt(var_sum / (n * 3))
    return {
        "sampled_pixels": n,
        "unique_colors": len(set(samples)),
        "channel_stddev": round(stddev, 3),
    }


def _parse_expect_size(spec: str) -> Tuple[int, int]:
    parts = spec.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Expected WxH size spec, got {spec!r}")
    w, h = int(parts[0]), int(parts[1])
    if w <= 0 or h <= 0:
        raise ValueError(f"Dimensions must be positive: {spec!r}")
    return w, h


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Flatten RGBA PNG to 24-bit RGB (color_type=2) and verify.")
    parser.add_argument("input", type=Path, help="Input PNG path")
    parser.add_argument("--out", type=Path, default=None, help="Output PNG path")
    parser.add_argument("--in-place", action="store_true", help="Overwrite input PNG in place")
    parser.add_argument("--bg", default="#060b14", help="Background hex color for alpha flattening (default: #060b14)")
    parser.add_argument("--verify-only", action="store_true", help="Verify PNG without modifying")
    parser.add_argument("--expect-size", default=None, help="Optional expected WxH dimensions (e.g. 1280x800)")
    args = parser.parse_args(argv)

    modes_selected = sum((bool(args.verify_only), args.out is not None, bool(args.in_place)))
    if modes_selected != 1:
        parser.error("Specify exactly one of --verify-only, --out PATH, or --in-place.")

    src_bytes = args.input.read_bytes()
    expect_size = _parse_expect_size(args.expect_size) if args.expect_size else None

    if args.verify_only:
        info = parse_png(src_bytes, require_filter_zero=True)
        if info["color_type"] != 2:
            raise ValueError(f"Expected color_type=2 (24-bit RGB), got {info['color_type']}")
        if info["has_trns"]:
            raise ValueError("Unexpected tRNS transparency chunk in RGB PNG")
        if expect_size and (info["width"], info["height"]) != expect_size:
            raise ValueError(f"Expected size {expect_size}, got {(info['width'], info['height'])}")
        stats = compute_pixel_stats(info["pixels"])
        print(
            json.dumps(
                {
                    "path": str(args.input),
                    "width": info["width"],
                    "height": info["height"],
                    "bit_depth": info["bit_depth"],
                    "color_type": info["color_type"],
                    "bytes": len(src_bytes),
                    **stats,
                }
            )
        )
        return 0

    bg_rgb = parse_hex_color(args.bg)
    out_bytes = flatten_to_rgb_png(src_bytes, bg_rgb=bg_rgb)
    out_info = parse_png(out_bytes, require_filter_zero=True)
    if expect_size and (out_info["width"], out_info["height"]) != expect_size:
        raise ValueError(f"Expected size {expect_size}, got {(out_info['width'], out_info['height'])}")

    target = args.input if args.in_place else args.out
    assert target is not None
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.{secrets.token_hex(6)}.tmp")
    try:
        tmp_path.write_bytes(out_bytes)
        last_err: Optional[OSError] = None
        for attempt in range(5):
            try:
                os.replace(tmp_path, target)
                last_err = None
                break
            except OSError as exc:
                last_err = exc
                time.sleep(0.05 * (attempt + 1))
        if last_err is not None:
            raise last_err
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
    stats = compute_pixel_stats(out_info["pixels"])
    print(
        json.dumps(
            {
                "path": str(target),
                "width": out_info["width"],
                "height": out_info["height"],
                "bit_depth": out_info["bit_depth"],
                "color_type": out_info["color_type"],
                "bytes": len(out_bytes),
                **stats,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
