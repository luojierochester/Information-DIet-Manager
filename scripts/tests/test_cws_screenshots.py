"""Pure-stdlib verification tests for CWS 1280x800 screenshots, README showcases, and png_to_rgb."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts import png_to_rgb  # noqa: E402

CWS_SCREENSHOTS = (
    "screenshot-1-workbench-dark-1280x800.png",
    "screenshot-2-workbench-light-1280x800.png",
    "screenshot-3-nutrition-drawer-1280x800.png",
    "screenshot-4-spotlight-search-1280x800.png",
    "screenshot-5-extension-popup-1280x800.png",
)

SHOWCASE_ASSETS = (
    "showcase-observatory-dark.png",
    "showcase-receipt-light.png",
    "showcase-constellation-light.png",
    "showcase-digestion-gallery.png",
    "showcase-curtain-search.png",
)


def _encode_filtered_rgba_png(width: int, height: int, rgba: bytes, filter_type: int) -> bytes:
    stride = width * 4
    raw = bytearray((stride + 1) * height)
    prev = bytes(stride)
    for y in range(height):
        row = rgba[y * stride : (y + 1) * stride]
        dst = y * (stride + 1)
        raw[dst] = filter_type
        for i in range(stride):
            left = row[i - 4] if i >= 4 else 0
            up = prev[i]
            up_left = prev[i - 4] if i >= 4 else 0
            if filter_type == 0:
                pred = 0
            elif filter_type == 1:
                pred = left
            elif filter_type == 2:
                pred = up
            elif filter_type == 3:
                pred = (left + up) >> 1
            elif filter_type == 4:
                pred = png_to_rgb._paeth_predictor(left, up, up_left)
            else:
                raise ValueError(filter_type)
            raw[dst + 1 + i] = (row[i] - pred) & 0xFF
        prev = row
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        png_to_rgb.PNG_SIGNATURE
        + png_to_rgb._png_chunk(b"IHDR", ihdr)
        + png_to_rgb._png_chunk(b"IDAT", zlib.compress(bytes(raw), level=6))
        + png_to_rgb._png_chunk(b"IEND", b"")
    )


class CwsScreenshotsTests(unittest.TestCase):
    def test_cws_screenshots_exact_dimensions_rgb_no_alpha_and_variance(self) -> None:
        store_dir = PROJECT_ROOT / "chrome-extension" / "store-assets"
        for name in CWS_SCREENSHOTS:
            path = store_dir / name
            self.assertTrue(path.is_file(), f"Missing CWS screenshot: {path}")
            data = path.read_bytes()
            info = png_to_rgb.parse_png(data, require_filter_zero=True)
            self.assertEqual(info["width"], 1280, f"{name} width must be 1280")
            self.assertEqual(info["height"], 800, f"{name} height must be 800")
            self.assertEqual(info["bit_depth"], 8, f"{name} bit depth must be 8")
            self.assertEqual(info["color_type"], 2, f"{name} must be 24-bit RGB (color_type=2, no alpha)")
            self.assertFalse(info["has_trns"], f"{name} must not contain tRNS chunk")
            self.assertEqual(info["chunk_types"][0], "IHDR")
            self.assertEqual(info["chunk_types"][-1], "IEND")

            stats = png_to_rgb.compute_pixel_stats(info["pixels"], stride_pixels=53)
            self.assertGreater(stats["unique_colors"], 25, f"{name} looks flat/blank: {stats}")
            self.assertGreater(stats["channel_stddev"], 10.0, f"{name} variance too low: {stats}")

    def test_readme_showcase_assets_rgb_no_alpha_and_landscape_curtain(self) -> None:
        docs_assets = PROJECT_ROOT / "docs" / "assets"
        for name in SHOWCASE_ASSETS:
            path = docs_assets / name
            self.assertTrue(path.is_file(), f"Missing showcase asset: {path}")
            data = path.read_bytes()
            info = png_to_rgb.parse_png(data, require_filter_zero=True)
            self.assertEqual(info["bit_depth"], 8, f"{name} bit depth must be 8")
            self.assertEqual(info["color_type"], 2, f"{name} must be 24-bit RGB (color_type=2, no alpha)")
            self.assertFalse(info["has_trns"], f"{name} must not contain tRNS chunk")
            self.assertGreater(info["width"], info["height"], f"{name} must be landscape for symmetric grid")

            stats = png_to_rgb.compute_pixel_stats(info["pixels"], stride_pixels=53)
            self.assertGreater(stats["unique_colors"], 25, f"{name} looks flat/blank: {stats}")
            self.assertGreater(stats["channel_stddev"], 10.0, f"{name} variance too low: {stats}")

    def test_png_to_rgb_flattens_all_filter_types_accurately(self) -> None:
        w, h = 4, 3
        rgba = bytes(
            [
                255, 0, 0, 255,   255, 255, 255, 128,   0, 0, 255, 0,     10, 20, 30, 255,
                12, 34, 56, 200,  200, 100, 50, 100,    0, 255, 0, 255,   240, 240, 240, 64,
                1, 2, 3, 0,       250, 128, 10, 255,    100, 150, 200, 127, 80, 90, 100, 255,
            ]
        )
        bg = (6, 11, 20)
        expected = bytearray(w * h * 3)
        for i in range(w * h):
            a = rgba[i * 4 + 3]
            inv = 255 - a
            expected[i * 3] = (rgba[i * 4] * a + bg[0] * inv + 127) // 255
            expected[i * 3 + 1] = (rgba[i * 4 + 1] * a + bg[1] * inv + 127) // 255
            expected[i * 3 + 2] = (rgba[i * 4 + 2] * a + bg[2] * inv + 127) // 255

        for flt in (0, 1, 2, 3, 4):
            src = _encode_filtered_rgba_png(w, h, rgba, flt)
            out = png_to_rgb.flatten_to_rgb_png(src, bg_rgb=bg)
            info = png_to_rgb.parse_png(out, require_filter_zero=True)
            self.assertEqual((info["width"], info["height"], info["bit_depth"], info["color_type"]), (w, h, 8, 2))
            self.assertEqual(info["pixels"], bytes(expected), f"Mismatch for filter type {flt}")

    def test_parse_png_rejects_corrupt_crc(self) -> None:
        w, h = 2, 2
        good = png_to_rgb.encode_png_rgb(w, h, bytes(range(w * h * 3)))
        corrupted = bytearray(good)
        corrupted[-5] ^= 0xFF
        with self.assertRaisesRegex(ValueError, "CRC mismatch"):
            png_to_rgb.parse_png(bytes(corrupted))

    def test_parse_hex_color_strict_and_cli_requires_explicit_mode(self) -> None:
        self.assertEqual(png_to_rgb.parse_hex_color("#060b14"), (6, 11, 20))
        self.assertEqual(png_to_rgb.parse_hex_color("060b14"), (6, 11, 20))
        for bad in ("-10000", "##00ff00", "#abc", "0x112233", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                png_to_rgb.parse_hex_color(bad)

        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.png"
            sample.write_bytes(png_to_rgb.encode_png_rgb(1, 1, b"\x01\x02\x03"))
            with self.assertRaises(SystemExit) as ctx:
                png_to_rgb.main([str(sample)])
            self.assertEqual(ctx.exception.code, 2)

    def test_parse_png_structural_guards_and_rgb_trns_flattening(self) -> None:
        ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
        # Pixel 0 matches tRNS (10, 20, 30); pixel 1 stays (40, 50, 60)
        raw = b"\x00\x0a\x14\x1e\x28\x32\x3c"
        trns = struct.pack(">HHH", 10, 20, 30)
        rgb_trns_png = (
            png_to_rgb.PNG_SIGNATURE
            + png_to_rgb._png_chunk(b"IHDR", ihdr)
            + png_to_rgb._png_chunk(b"tRNS", trns)
            + png_to_rgb._png_chunk(b"IDAT", zlib.compress(raw))
            + png_to_rgb._png_chunk(b"IEND", b"")
        )
        flattened = png_to_rgb.flatten_to_rgb_png(rgb_trns_png, bg_rgb=(1, 2, 3))
        out_info = png_to_rgb.parse_png(flattened, require_filter_zero=True)
        self.assertFalse(out_info["has_trns"])
        self.assertEqual(out_info["pixels"], bytes([1, 2, 3, 40, 50, 60]))

        # Non-contiguous IDAT rejected
        split_idat = (
            png_to_rgb.PNG_SIGNATURE
            + png_to_rgb._png_chunk(b"IHDR", ihdr)
            + png_to_rgb._png_chunk(b"IDAT", zlib.compress(raw)[:4])
            + png_to_rgb._png_chunk(b"tEXt", b"k\x00v")
            + png_to_rgb._png_chunk(b"IDAT", zlib.compress(raw)[4:])
            + png_to_rgb._png_chunk(b"IEND", b"")
        )
        with self.assertRaisesRegex(ValueError, "Non-contiguous IDAT"):
            png_to_rgb.parse_png(split_idat)

        # Duplicate IHDR rejected
        dup_ihdr = (
            png_to_rgb.PNG_SIGNATURE
            + png_to_rgb._png_chunk(b"IHDR", ihdr)
            + png_to_rgb._png_chunk(b"IHDR", ihdr)
            + png_to_rgb._png_chunk(b"IDAT", zlib.compress(raw))
            + png_to_rgb._png_chunk(b"IEND", b"")
        )
        with self.assertRaisesRegex(ValueError, "Duplicate IHDR"):
            png_to_rgb.parse_png(dup_ihdr)

        # Oversized decompressed payload rejected without unbounded allocation
        bomb_png = (
            png_to_rgb.PNG_SIGNATURE
            + png_to_rgb._png_chunk(b"IHDR", ihdr)
            + png_to_rgb._png_chunk(b"IDAT", zlib.compress(b"\x00" * 1024))
            + png_to_rgb._png_chunk(b"IEND", b"")
        )
        with self.assertRaisesRegex(ValueError, "Unexpected decompressed PNG payload length"):
            png_to_rgb.parse_png(bomb_png)

        # Trailing bytes after IEND rejected
        with self.assertRaisesRegex(ValueError, "Trailing bytes"):
            png_to_rgb.parse_png(flattened + b"junk")


if __name__ == "__main__":
    unittest.main()
