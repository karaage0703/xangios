"""Check display palette order and ROM installation without a font provider."""

import ctypes as ct
import json
import unittest
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.host.external import font, skin


class Skin(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def load(self, **changes):
        path = self.root / "skin.json"
        path.write_text(json.dumps({**skin.DATA, **changes}), encoding="utf-8")
        return skin.load(path)

    def test_palette_order(self):
        data, palette = self.load(
            background="#000000",
            panel="#010203",
            accent="#abcdef",
            ink="#FFFFFF",
            muted="#999999",
            edge="#123456",
            style="terminal",
            radius=0,
        )
        self.assertEqual(data["style"], "terminal")
        self.assertEqual(
            palette,
            (
                0,
                0x010203,
                0xABCDEF,
                0xFFFFFF,
                0x999999,
                0x123456,
                0xA79AFF,
                0x191A31,
                0xFFCC76,
            ),
        )
        self.assertEqual(self.load(radius=8)[0]["radius"], 8)

    def test_invalid_design(self):
        for change in (
            {"accent": "#abc"},
            {"ink": "000000"},
            {"edge": 0},
            {"prompt": None},
            {"brand": "a\0b"},
            {"name": []},
            {"style": "other"},
            {"radius": True},
            {"radius": 1.5},
            {"radius": -1},
            {"radius": 9},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.load(**change)

    def test_install_all_levels_and_preserve_synthetic_tile(self):
        path = self.root / "font.rom"
        base = font.ROM + font.BMP
        index = array("i", [base]) * font.BMP
        index[65] += font.BLOCK
        source = array("i", (v for pair in font.STYLES for v in font._palette(*pair)))
        fake = array("i", [0xABCDEF]) * font.BLOCK
        raw = (index + fake + source).tobytes()
        path.write_bytes(raw)
        ram = (ct.c_int32 * font.words(path))()
        default = (0x101020, 0x242543, 0x62F5CE, 0xEFF3FF, 0xB2B3D0)
        with patch.object(skin, "PALETTE", default):
            font.install(ram, path)
        self.assertEqual(bytes(ram)[font.ROM * 4 :], raw)

        _, palette = self.load(
            background="#000000",
            ink="#ffffff",
            panel="#FF00FF",
            muted="#123456",
            accent="#00FF00",
        )
        with patch.object(skin, "PALETTE", palette):
            font.install(ram, path)
        self.assertEqual(ram[font.ROM : base + font.BLOCK], list(index + fake))
        bg, panel, accent, ink, muted = palette[:5]
        for i, pair in enumerate(
            (
                (ink, bg),
                (ink, panel),
                (accent, bg),
                (muted, bg),
                (bg, accent),
                (accent, panel),
            )
        ):
            start = ram[font.ROM + 65] + i * font.GLYPH
            self.assertEqual(ram[start : start + font.GLYPH], font._palette(*pair))
        self.assertEqual(path.read_bytes(), raw)
