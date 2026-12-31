"""Test the compiled terminal with no Python on PATH and no source checkout in cwd."""

import ctypes as ct
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from tools.host import transfer
from tools.host.xang_app import App
from tools.xang import IMAGES, pipeline, raster
from tools.xang.ir import R, Xang

SOURCE = """load r0 32
eq r0 0 init
eq r0 1 tick
eq r0 2 tap
eq r0 3 key
goto draw
:init
store 40 10
goto draw
:tap
copy 33 40 1
goto draw
:tick
set r1 2
goto add
:key
load r1 35
:add
load r2 40
store 40 r1+r2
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


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux development terminal")
class Terminal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        terms = cls.base / "terms"
        terms.write_text(
            "にほんご 日本語 10\nへんかん 変換 20\nへんかん 返還 30\n", encoding="utf-8"
        )
        subprocess.run(
            [
                "sh",
                "tools/build-xang.sh",
                cls.base / "bin",
                "--terms",
                terms,
                "--latin",
                "--sizes",
                "16",
                "24",
            ],
            cwd=transfer.ROOT,
            check=True,
        )

    def setUp(self):
        self.source = self.base / "case.xang"
        self.out = self.base / self._testMethodName
        self.source.write_text(SOURCE, encoding="utf-8")

    def invoke(self, *args, reject=False, command="xang"):
        result = subprocess.run(
            [self.base / "bin" / command, *map(str, args)],
            cwd=self.base,
            env={"PATH": "/nonexistent"},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, int(reject), result.stderr)
        return result.stderr if reject else result.stdout.strip()

    def test_rebuilt_firmware(self):
        images = self.base / "bin/images"
        self.assertEqual({p.name for p in images.iterdir()}, {p.name for p in IMAGES.glob("*.bin")})
        for path in images.iterdir():
            self.assertEqual(path.read_bytes(), (IMAGES / path.name).read_bytes(), path.name)

    def test_reader_can_change_its_own_language(self):
        # Give the new reader an additional comment marker. It can now
        # read a version of itself that the original seeds must reject.
        before, after = self.base / "old", self.base / "new"
        for directory in (before, after):
            directory.mkdir()
            for name in ("assemble.bin", "emit.bin"):
                shutil.copyfile(IMAGES / name, directory / name)
        shutil.copyfile(IMAGES / "read.bin", before / "read.bin")
        text = (transfer.ROOT / "tools/xang/src/read.xang").read_text(encoding="ascii")
        text = text.replace("eq r1 35 comment", "eq r1 33 comment\neq r1 35 comment")
        new = after / "read.bin"
        self.source.write_text(text, encoding="ascii")
        self.invoke(before, self.source, new, command="xangc")
        self.assertNotEqual(new.read_bytes(), (before / "read.bin").read_bytes())
        self.source.write_text("! new syntax\n" + text, encoding="ascii")
        self.invoke(before, self.source, self.out, command="xangc", reject=True)
        self.assertFalse(self.out.exists())
        self.invoke(after, self.source, self.out, command="xangc")
        self.assertEqual(new.read_bytes(), self.out.read_bytes())
        new.unlink()
        self.invoke(after, self.source, new, command="xangc", reject=True)
        self.assertFalse(new.exists())

    def test_xang_program(self):
        self.source.write_text(
            "# port\n:entry\nreset\nset r11 3\n:loop\nset r11 -1+r11\n"
            "le r11 0 done\ngoto loop\n:done\nstore 25 42+3*r11-r11+0*r0\n"
            "copy 25 26 1\ncall 1\nok",
            encoding="ascii",
        )
        self.invoke(self.base / "bin/images", self.source, self.out, command="xangc")
        f = Xang()
        f.reset()
        f.set(11, 3)
        f.label("loop")
        f.set(11, R[11] - 1)
        f.le(R[11], 0, "done")
        f.goto("loop")
        f.label("done")
        f.store(25, 42 + 3 * R[11] - R[11] + 0 * R[0])
        f.copy(25, 26, 1)
        f.call(1)
        f.ok()
        raw = self.out.read_bytes()
        self.assertEqual(raw, f.binary())
        child = struct.pack("<IHHH", 1, 1, 23, 1)
        ram = transfer.run(raw, [child], [0] * 30)
        self.assertEqual((ram[23], ram[25], ram[26]), (1, 42, 42))

    def test_xang_limits(self):
        f = Xang()
        f.set(0, -2147483647)
        f.set(1, 2147483647)
        f.set(11, -2147483647 * R[0])
        f.ok()
        for name, text, raw in (
            (
                "signed",
                "set r0 -2147483647\nset r1 2147483647\nset r11 -2147483647*r0\nok",
                f.binary(),
            ),
            ("bytes", "ok\n#" + "x" * 65532, None),
            ("ops", "ok\n" * 720, None),
        ):
            self.source.write_text(text, encoding="ascii")
            out = self.base / (name + ".bin")
            self.invoke(IMAGES, self.source, out, command="xangc")
            self.assertTrue(out.stat().st_size)
            if raw:
                self.assertEqual(out.read_bytes(), raw)

    def test_xang_errors(self):
        for source in (
            "",
            "oops\nok",
            "ok extra",
            "goto missing",
            "ok\n:end",
            ":used\n:used\nok",
            ":" + "x" * 49 + "\nok",
            "call 0\nok",
            "set r12 1\nok",
            "set r0 2147483648\nok",
            "copy 0 1\nok",
            "load r1 1+2\nok",
            "set r0 r1+\nok",
            "set r0 r1*2\nok",
            "set r1 " + "+".join(["r0"] * 9) + "\nok",
            "ok\n" * 721,
            "reset",
            "ok\n# " + "x" * 65536,
        ):
            with self.subTest(source=source[:40]):
                self.source.write_text(source, encoding="ascii")
                self.invoke(IMAGES, self.source, self.out, command="xangc", reject=True)
                self.assertFalse(self.out.exists())

    def test_event_sequence(self):
        events = [(2, 30, 12, 0), (1, 0, 0, 0), (3, 0, 0, 5), (4, 0, 0, 0)]
        self.invoke("app", self.source, self.out, *(x for event in events for x in event))
        reference = App(SOURCE)
        for event in events:
            reference.step(*event)
        self.assertEqual((self.out / "control.bin").read_bytes(), reference.control)
        self.assertEqual(
            (self.out / "state.bin").read_bytes(), struct.pack("<104i", *reference.state)
        )
        self.assertEqual((self.out / "frame.png").read_bytes(), reference.pixels)
        with Image.open(self.out / "frame.png") as img:
            self.assertEqual(img.convert("RGB").getpixel((37, 5)), (0, 153, 255))

    def test_assembly_proof(self):
        self.invoke("app", self.source, self.out)
        path = self.out / "control.bin"
        self.invoke("check", self.source, path)
        data = bytearray(path.read_bytes())
        # Redirect selector zero to the next step, still structurally valid.
        data[8:10] = data[14:16]
        path.write_bytes(data)
        self.assertIn("Z3 transition", self.invoke("check", self.source, path, reject=True))

    def test_romaji_and_conversion(self):
        self.assertEqual(self.invoke("convert", "nihongohenkan"), "日本語変換")
        self.assertEqual(self.invoke("convert", "nihongohenkan", 0, 1), "日本語返還")
        self.assertEqual(self.invoke("convert", "☂gakkou"), "☂がっこう")
        self.assertEqual(self.invoke("convert", "a" * 420), "あ" * 420)
        self.invoke("convert", "a" * 421, reject=True)
        self.invoke("convert", "a", 10001, reject=True)
        self.invoke("convert", "a", -2, reject=True)
        self.assertEqual(self.invoke("convert", "a", *([0] * 420)), "あ")

    def test_touch(self):
        source = transfer.ROOT / "tools/xang/examples/touch.xang"
        self.invoke("app", source, self.out, 2, 120, 50, 0)
        with Image.open(self.out / "frame.png") as image:
            rgb = image.convert("RGB")
            self.assertEqual(rgb.getpixel((120, 120)), (0, 153, 255))
            self.assertEqual(rgb.getpixel((30, 120)), (17, 34, 51))
        self.invoke("check", source, self.out / "control.bin")

    def test_sparse_slots_and_redraw(self):
        # Last slot is a line. A disabled middle slot must leave no trace.
        self.source.write_text(
            """load r0 32
eq r0 4 last
store 136 1
store 137 255
:last
store 888 4
store 889 16711680
store 890 5
store 891 10
store 892 15
store 893 10
store 894 1
ok
"""
        )
        self.invoke("app", self.source, self.out, 4, 0, 0, 0)
        with Image.open(self.out / "frame.png") as image:
            self.assertEqual(image.getpalette()[6:9], [0, 0, 0])
            rgb = image.convert("RGB")
            self.assertEqual(rgb.getpixel((1, 1)), (0, 0, 0))
            self.assertEqual(rgb.getpixel((10, 10)), (255, 0, 0))

    def test_glyphs(self):
        self.source.write_text(
            """load r0 32
eq r0 2 tap
set r1 16
goto draw
:tap
load r1 33
:draw
store 40 2
store 41 65
store 42 97
store 128 5
store 129 4386
store 130 60
store 131 60
store 132 40
store 133 r1
store 136 6
store 137 1122867
store 138 60
store 139 120
store 140 -12
store 141 r1
ok
"""
        )
        areas = []
        for size in (16, 24):
            out = self.base / f"glyphs{size}"
            self.invoke("app", self.source, out, 2, size, 0, 0)
            with Image.open(out / "frame.png") as image:
                counts = image.histogram()
                self.assertTrue(counts[1] and counts[2])
                areas.append(counts[1] + counts[2])
        self.assertLess(*areas)
        self.invoke("app", self.source, self.out, 2, 23, 0, 0, reject=True)
        self.assertFalse(self.out.exists())

    def test_bad_programs(self):
        for source in (
            "",
            "def draw(): pass",
            "store 896 1",
            "call 1",
            "store 128 -1",
            "store 128 7",
            "store 128 1\nstore 129 -1",
            "store 128 3\nstore 129 16777216",
            "store 128 5\nstore 132 39\nstore 133 16",
            "store 128 5\nstore 132 127\nstore 127 1\nstore 133 16",
            "store 128 5\nstore 132 40\nstore 40 1\nstore 41 23383\nstore 133 16",
            "store 128 3\nstore 132 2049",
        ):
            with self.subTest(source=source):
                self.source.write_text(source + "\nok" if source else "")
                self.invoke("app", self.source, self.out, reject=True)
                self.assertFalse(self.out.exists())

    def test_wrong_extension(self):
        other = self.source.with_suffix(".txt")
        other.write_text(SOURCE)
        self.invoke("app", other, self.out, reject=True)
        self.invoke("check", other, self.out, reject=True)
        self.assertFalse(self.out.exists())


class EventCommit(unittest.TestCase):
    def test_late_failure_keeps_previous_state_and_pixels(self):
        class Stage(ct.Structure):
            _fields_ = [
                ("image", ct.c_char_p),
                ("size", ct.c_size_t),
                ("start", ct.c_size_t),
                ("words", ct.c_size_t),
                ("fuel", ct.c_uint32),
            ] + ([("reserved", ct.c_uint32 * 3)] if ct.sizeof(ct.c_void_p) == 4 else [])

        chain = transfer.driver().xos_chain_work
        chain.argtypes = [
            ct.c_char_p,
            ct.c_size_t,
            ct.POINTER(ct.c_int32),
            ct.c_size_t,
            ct.c_uint32,
            ct.POINTER(Stage),
            ct.c_size_t,
        ]
        root = transfer.image((IMAGES / "event.bin").read_bytes())
        app, display = Xang(), Xang()
        app.store(40, 7)
        app.ok()
        display.store(raster.FB, 5)
        display.ok()
        images = [transfer.image(xang.binary()) for xang in (app, display)]
        images.insert(1, transfer.image((IMAGES / "assets.bin").read_bytes()))
        stages = (Stage * len(images))(
            *(
                Stage(img, len(img), 0, words, fuel)
                for img, (_, _, words, fuel) in zip(images, pipeline.EVENT, strict=True)
            )
        )
        ram = (ct.c_int32 * pipeline.FRAME_WORDS)()

        def step():
            return chain(root, len(root), ram, len(ram), 256, stages, len(stages))

        self.assertEqual(step(), 0)
        self.assertEqual(ram[pipeline.STATE + 16], 7)
        self.assertEqual(ram[pipeline.FRONT], 5)
        old = ram[pipeline.STATE :]
        bad = Xang()
        bad.store(raster.FB, 8)
        bad.fail()
        image = transfer.image(bad.binary())
        stages[2] = Stage(image, len(image), 0, pipeline.SCREEN, 2)
        ram[pipeline.INPUT] = 2
        self.assertEqual(step(), 4)
        self.assertEqual(ram[raster.FB], 8)
        self.assertEqual(ram[pipeline.STATE :], old)
        stages[2].fuel = 1
        self.assertEqual(step(), 7)
        self.assertEqual(ram[pipeline.STATE :], old)
        for event in (-1, 5):
            ram[pipeline.INPUT] = event
            self.assertEqual(step(), 4)
            self.assertEqual(ram[pipeline.STATE :], old)
