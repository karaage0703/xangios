"""Check the shipped calculator pages independently of the arithmetic page."""

import unittest
from pathlib import Path
from struct import Struct, iter_unpack, unpack_from

from samples.tools import calc_ui
from tools import panel_ui
from tools.host.emulate import Loop
from tools.host.reference import run

ROOT = Path(__file__).resolve().parents[2]
CELLS = Struct("<24i")
IDS = panel_ui.atlas()[0]
INITIAL = [0, -1, 1, -1, 7, 0, -321, 0, 0] + [42] * 9 + [4, 0, 0, 0, 42, 42]


def slot(name):
    return (ROOT / "samples/apps" / f"{name}.bin").read_bytes()


def decode(data):
    (count,) = unpack_from("<I", data)
    return tuple(iter_unpack("<HHH", data[4 : 4 + count * 6]))


INPUT = decode(slot("calc_input"))
VIEW = decode(slot("calc_view"))


def expected(x, y):
    if 53 <= x < 85 and 10 <= y < 28:
        return 0, -1
    if 5 <= x < 85 and 59 <= y < 143:
        rows = ((8, 9, 10, 0), (5, 6, 7, 12), (2, 3, 4, 11), (1, 1, 13, 13))
        return 4, rows[(y - 59) // 21][(x - 5) // 20]
    return 4, -1


class Calculator(unittest.TestCase):
    def test_slots(self):
        for name, build in (
            ("calc_input", calc_ui.input_slot),
            ("calc_view", calc_ui.view_slot),
        ):
            data = slot(name)
            self.assertEqual(len(data), 4096)
            self.assertEqual(data, build())
            code = decode(data)
            self.assertTrue(1 <= len(code) <= 682)
            for pc, (a, b, target) in enumerate(code):
                self.assertTrue(a < 24 and b < 24 and pc < target <= len(code))

    def test_all_pixels(self):
        m = INITIAL.copy()
        m[3] = 13
        for y in range(160):
            for x in range(90):
                m[19:21] = x, y
                out = run(INPUT, m)
                self.assertEqual((out[18], out[3]), expected(x, y), (x, y))
                self.assertEqual(out[4:9], m[4:9])

    def frame(self, value, op, status, loops=()):
        m = INITIAL.copy()
        m[5], m[7], m[8] = value, op, status
        result = []
        for step in range(8):
            out = run(VIEW, m)
            for loop in loops:
                self.assertEqual(loop.execute(CELLS.pack(*m)), CELLS.pack(*out))
            self.assertEqual(out[:9], m[:9])
            self.assertEqual((out[18], out[21]), (4, step + 1))
            if not out[19]:
                return result
            result.append(out[19])
            m = out
        self.fail("unterminated frame")

    def test_digits(self):
        for value in range(-999, 1000):
            op = abs(value) % 3
            names = ["base", "calc", f"op{op}", "sign1" if value < 0 else "sign0"]
            for place, digit in zip(("hundreds", "tens", "ones"), f"{abs(value):3}"):
                names.append(place + "_" + ("10" if digit == " " else digit))
            self.assertEqual(self.frame(value, op, 0), [IDS[n] for n in names], value)
        self.assertEqual(
            self.frame(-999, 2, 3), [IDS[n] for n in ("base", "calc", "error")]
        )

    def test_cpu(self):
        points = calc_ui.key_points()
        keys = ("AC", *"0123456789+-=", "HOME")
        self.assertEqual(set(points), set(keys))
        for cpu in ("rv32i", "arm64"):
            m = INITIAL.copy()
            m[18:21] = 0, 45, 147
            menu = Loop(cpu, slot("panel_input"))
            m = list(CELLS.unpack(menu.execute(CELLS.pack(*m))))
            self.assertEqual((m[18], m[3]), (4, 0))
            touch = Loop(cpu, slot("calc_input"))
            for key, label in enumerate(keys):
                m[19:21] = points[label]
                out = run(INPUT, m)
                self.assertEqual(touch.execute(CELLS.pack(*m)), CELLS.pack(*out))
                self.assertEqual(
                    (out[18], out[3]), (0, -1) if label == "HOME" else (4, key)
                )
            view = Loop(cpu, slot("calc_view"))
            for value, op, status in ((0, 0, 0), (12, 1, 1), (-999, 0, 2), (999, 2, 3)):
                self.frame(value, op, status, (view,))
