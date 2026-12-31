"""Exercise the compiled painter with three synthetic glyphs and no Pillow."""

import unittest
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.host import transfer
from tools.host.external import font


class FrameFont(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = font.paint().binary()
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.path = Path(folder.name) / "tiny.rom"
        base = font.ROM + font.BMP
        index = array("i", [base]) * font.BMP
        index[ord("A")] += font.BLOCK
        index[ord("字")] += 2 * font.BLOCK
        with cls.path.open("wb") as stream:
            index.tofile(stream)
            for glyph in (1, 2, 3):
                for style in range(6):
                    for row in range(16):
                        value = glyph * 1000 + style * 100 + row
                        (array("i", [value]) * 16).tofile(stream)

    def setUp(self):
        self.ram = (transfer.Cell * font.words(self.path))()
        font.install(self.ram, self.path)

    def command(self, text, x=0, y=0, width=400, top=0, bottom=740, style=0):
        i = self.ram[40]
        addr = 3000 + i * 100
        self.ram[addr : addr + len(text) + 1] = [len(text), *map(ord, text)]
        cmd = 2048 + 8 * i
        self.ram[cmd : cmd + 8] = [addr, x, y, width, top, bottom, style, 0]
        self.ram[40] += 1

    def render(self):
        self.assertEqual(transfer.port(self.raw, self.ram, 100_000), 0)

    def row(self, y):
        offset = font.FB + 400 * y
        return self.ram[offset : offset + 400]

    def test_wrap_and_newline(self):
        self.command("A字A\n字", x=5, width=23)
        self.render()
        for line, (value, width) in enumerate(
            ((2000, 8), (3000, 16), (2000, 8), (3000, 16))
        ):
            for row in range(16):
                expected = [0] * 400
                expected[5 : 5 + width] = [value + row] * width
                self.assertEqual(self.row(24 * line + 4 + row), expected)

    def test_fallback_and_styles(self):
        for style in range(6):
            self.command("\0😀\u0378A", y=24 * style, style=style)
        self.render()
        for style in range(6):
            delta = style * 100
            self.assertEqual(
                self.row(24 * style + 4)[:57],
                [1000 + delta] * 48 + [2000 + delta] * 8 + [0],
            )

    def test_clipping_and_frame_edges(self):
        self.command("字", y=-10, top=-1, bottom=3)
        self.command("字", x=384, y=730, top=737, bottom=900, style=5)
        self.command("字A", x=392, y=16, width=8)
        self.command("A", x=-1)
        self.render()
        self.assertFalse(any(self.ram[90000 : font.FB]))
        self.assertFalse(any(self.ram[396000 : font.ROM]))
        for y in range(740):
            expected = [0] * 400
            if y < 3:
                expected[:16] = [3006 + y] * 16
            if 20 <= y < 36:
                expected[392:] = [2000 + y - 20] * 8
            if y >= 737:
                expected[384:] = [3500 + y - 734] * 16
            self.assertEqual(self.row(y), expected)

    def test_limits(self):
        for _ in range(64):
            self.command("A")
        self.render()
        for address, value in (
            (40, 65),
            (2048, -1),
            (2048, font.FB),
            (2048, font.ROM),
            (3000, font.FB - 3000),
            (2054, 6),
        ):
            with self.subTest(address=address, value=value):
                old = self.ram[address]
                self.ram[address] = value
                self.assertNotEqual(transfer.port(self.raw, self.ram, 100_000), 0)
                self.ram[address] = old

    def test_rom_bounds(self):
        with self.assertRaises(ValueError):
            font.install((transfer.Cell * (len(self.ram) - 1))(), self.path)
        bad = self.path.with_name("bad.rom")
        bad.write_bytes(bytes(self.path.stat().st_size))
        with self.assertRaises(ValueError):
            font.install(self.ram, bad)
