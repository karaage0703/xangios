"""Exercise the checked-in programs through the same XSQT transfer path."""

import ctypes as ct
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from tools.host import transfer
from tools.host.xang_app import App
from tools.xang import IMAGES, kana, lexicon, rebuild, romaji
from tools.xang.ir import Xang

SOURCE = """load r0 32
eq r0 2 tap
store 40 5
goto draw
:tap
copy 33 40 1
:draw
store 128 1
store 129 1122867
store 136 2
store 137 39423
copy 40 138 1
store 139 3
store 140 10
store 141 8
ok
"""


class Applications(unittest.TestCase):
    def test_images(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "images"
            rebuild.rebuild(out)
            for original in IMAGES.glob("*.bin"):
                self.assertEqual(
                    (out / original.name).read_bytes(), original.read_bytes(), original.name
                )

    def test_tap_and_failed_render(self):
        with patch.object(Xang, "binary", side_effect=AssertionError("reference assembler")):
            app = App(SOURCE)
            original = Image.open(BytesIO(app.pixels)).convert("RGB")
            self.assertEqual(original.size, (360, 480))
            self.assertEqual(original.getpixel((5, 3)), (0, 153, 255))
            moved = Image.open(BytesIO(app.step(2, 29, 10))).convert("RGB")
        self.assertEqual(moved.getpixel((5, 3)), (17, 34, 51))
        self.assertEqual(moved.getpixel((29, 3)), (0, 153, 255))
        before = app.state, app.pixels
        with (
            patch("tools.host.xang_app.render", side_effect=ValueError("refused")),
            self.assertRaises(ValueError),
        ):
            app.step(2, 100, 10)
        self.assertEqual((app.state, app.pixels), before)
        with self.assertRaises(ValueError):
            app.step(2, -1, 0)
        self.assertEqual((app.state, app.pixels), before)

    def test_conversion(self):
        with TemporaryDirectory() as d:
            terms, rom = Path(d) / "terms.tsv", Path(d) / "words.rom"
            terms.write_text(
                "にほんご 日本語 10\nへんかん 変換 20\nへんかん 返還 30\n", encoding="utf-8"
            )
            digest = lexicon.build(rom, terms=terms)
            with self.assertRaises(ValueError):
                kana.Dictionary(rom, "0" * 64)
            table = kana.Dictionary(rom, digest)
            reading = romaji.convert("nihongohenkan", True)
            self.assertEqual(reading, "にほんごへんかん")
            self.assertEqual(table.convert(reading)["text"], "日本語変換")
            self.assertEqual(table.convert(reading, 1, [0, 1])["text"], "日本語返還")
            self.assertEqual(table.convert(reading)["text"], "日本語変換")
            self.assertEqual(table.convert("☂")["text"], "☂")
        self.assertEqual(romaji.convert("nihon"), "にほn")
        self.assertEqual(romaji.convert("gakkou"), "がっこう")
        self.assertEqual(romaji.convert("a" * 420), "あ" * 420)
        with self.assertRaises(ValueError):
            romaji.convert("a" * 421)

    def test_reference_loop_and_native(self):
        xang = Xang()
        xang.store(25, 42)
        xang.ok()
        image = transfer.image(xang.binary())
        for native in {False, transfer.NATIVE}:
            driver = transfer.driver(native)
            cells = ct.c_int32 * 26
            ram, scratch = cells(), cells()
            self.assertNotEqual(driver.xos_transfer(image, len(image), ram, ram, 26, 2), 0)
            self.assertNotEqual(driver.xos_transfer(image, len(image), ram, scratch, 26, 1), 0)
            self.assertEqual(ram[25], 0)
            self.assertEqual(driver.xos_transfer(image, len(image), ram, scratch, 26, 2), 0)
            self.assertEqual(ram[25], 42)
