"""Pure-stdlib verification tests for Chrome Web Store graphic assets."""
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

from scripts import generate_store_assets as gsa  # noqa: E402

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def parse_png(data: bytes) -> tuple[int, int, int, int, bytes]:
    """Parse an uncompressed-filter-0 PNG and return (w, h, bit_depth, color_type, raw_pixels)."""
    assert data[:8] == PNG_SIGNATURE, "Invalid PNG signature"
    pos = 8
    ihdr = None
    idat_parts: list[bytes] = []
    saw_iend = False
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        crc_actual = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])[0]
        crc_expected = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        assert crc_actual == crc_expected, f"CRC mismatch on chunk {ctype!r}"
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif ctype == b"IDAT":
            idat_parts.append(payload)
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos += 12 + length
    assert ihdr is not None and saw_iend
    w, h, bit_depth, color_type, comp, flt, interlace = ihdr
    assert (comp, flt, interlace) == (0, 0, 0)
    bpp = {2: 3, 6: 4}[color_type]
    decompressed = zlib.decompress(b"".join(idat_parts))
    stride = w * bpp
    assert len(decompressed) == h * (stride + 1)
    pixels = bytearray(h * stride)
    for y in range(h):
        src_off = y * (stride + 1)
        assert decompressed[src_off] == 0
        pixels[y * stride : (y + 1) * stride] = decompressed[src_off + 1 : src_off + 1 + stride]
    return w, h, bit_depth, color_type, bytes(pixels)


def alpha_bbox(w: int, h: int, rgba: bytes) -> tuple[int, int, int, int]:
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    for y in range(h):
        for x in range(w):
            if rgba[(y * w + x) * 4 + 3] > 0:
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    assert max_x >= min_x and max_y >= min_y, "Image is completely transparent"
    return min_x, min_y, max_x + 1, max_y + 1


class StoreAssetsTests(unittest.TestCase):
    def test_committed_store_assets_exist_and_match_cws_specs(self) -> None:
        assets_dir = PROJECT_ROOT / "chrome-extension" / "store-assets"

        icon_bytes = (assets_dir / "store-icon-128.png").read_bytes()
        w, h, bd, ct, rgba = parse_png(icon_bytes)
        self.assertEqual((w, h, bd, ct), (128, 128, 8, 6))
        self.assertEqual(alpha_bbox(w, h, rgba), (16, 16, 112, 112))

        small_bytes = (assets_dir / "promo-small-440x280.png").read_bytes()
        sw, sh, sbd, sct, srgb = parse_png(small_bytes)
        self.assertEqual((sw, sh, sbd, sct), (440, 280, 8, 2))
        self.assertEqual(len(srgb), 440 * 280 * 3)
        self.assertGreater(len(set(srgb[::997])), 12)

        marquee_bytes = (assets_dir / "promo-marquee-1400x560.png").read_bytes()
        mw, mh, mbd, mct, mrgb = parse_png(marquee_bytes)
        self.assertEqual((mw, mh, mbd, mct), (1400, 560, 8, 2))
        self.assertEqual(len(mrgb), 1400 * 560 * 3)
        self.assertGreater(len(set(mrgb[::1999])), 12)

    def test_generator_is_byte_for_byte_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            out1 = gsa.generate_all_store_assets(Path(d1))
            out2 = gsa.generate_all_store_assets(Path(d2))
            self.assertEqual([p.name for p in out1], [p.name for p in out2])
            for p1, p2 in zip(out1, out2):
                self.assertEqual(p1.read_bytes(), p2.read_bytes())

    def test_encode_png_rgb_rejects_wrong_buffer_size(self) -> None:
        with self.assertRaises(ValueError):
            gsa.encode_png_rgb(4, 4, b"\x00" * 64)


if __name__ == "__main__":
    unittest.main()
