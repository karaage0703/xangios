"""Cross-check the xang reader and emitter against the independent IR builder."""

import unittest

from tools.host import transfer
from tools.host.xang_app import App, assemble
from tools.xang import IMAGES, flight, reader, source
from tools.xang.ir import R, Xang
from tools.xang.proof import check


class Compiler(unittest.TestCase):
    def test_expression_and_branches(self):
        f = Xang()
        f.load(0, 32)
        f.eq(R[0], 0, "reset")
        f.load(1, 40)
        f.store(40, 1 + R[1] - 2 * R[0])
        f.copy(40, 41, 1)
        f.ok()
        f.label("reset")
        f.store(40, 100)
        f.ok()
        text = source.dump(f, comments={0: "Read the event number."})
        raw = assemble(text)
        self.assertEqual(raw, f.binary())
        check(f, raw)
        app = App(text)
        self.assertEqual(app.state[16:18], (100, 0))
        app.step(2)
        self.assertEqual(app.state[16:18], (97, 97))
        app.step(0)
        self.assertEqual(app.state[16:18], (100, 0))

    def test_flight_as_xang(self):
        for speed, gap in ((2, 120), (3, 180), (6, 240)):
            f = flight.build(speed, gap)
            raw = assemble(source.dump(f))
            self.assertEqual(raw, flight.verified_binary(speed, gap))
            state = [0] * 32
            for event in (0, 2, 1):
                state[24] = event
                state = transfer.run(raw, [], state)
            self.assertEqual(state[27], 340 - 2 * speed)

    def test_reject(self):
        for src in (
            "",
            "x=1\nok",
            "def tap(): pass",
            "goto nowhere",
            "ok\n# 日本語",
            "ok\n#" + "x" * reader.MAX_BYTES,
        ):
            with self.subTest(src=src[:20]), self.assertRaises(ValueError):
                assemble(src)

    def test_source_set(self):
        files = transfer.ROOT / "tools/xang/src"
        self.assertEqual(
            {path.stem for path in files.glob("*.xang")},
            {path.stem for path in IMAGES.glob("*.bin")},
        )
