"""Exercise the sample calculator slot without the training code or weights."""

import unittest
from itertools import product
from pathlib import Path
from struct import Struct, iter_unpack, unpack_from

from tools.host.emulate import Loop
from tools.host.reference import run

DATA = (Path(__file__).resolve().parents[2] / "samples/apps/calc.bin").read_bytes()
N = unpack_from("<I", DATA)[0]
CODE = tuple(iter_unpack("<HHH", DATA[4 : 4 + 6 * N]))
CELLS = Struct("<24i")
KEYS = "C0123456789+-="
INITIAL = [0, -1, 1] + [0] * 21


class Calculator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engines = [Loop(cpu, DATA) for cpu in ("arm64", "rv32i")]

    def press(self, cells, label):
        m = cells.copy()
        m[3] = KEYS.index(label)
        out = run(CODE, m)
        for loop in self.engines:
            self.assertEqual(loop.execute(CELLS.pack(*m)), CELLS.pack(*out))
        self.assertEqual(out[:5], m[:5])
        self.assertEqual(out[9:12], [0, 0, 0])
        self.assertEqual(out[12:], m[12:])
        return out

    def test_key_sequences(self):
        for keys, expected in (
            ("12+7=", [19, 0, 0, 2]),
            ("8-13=", [-5, 0, 0, 2]),
            ("8-3==", [5, 0, 0, 2]),
            ("31+-2=", [29, 0, 0, 2]),
            ("8+=", [8, 0, 0, 2]),
            ("42-6+2=", [38, 0, 0, 2]),
            ("7-8=+10=", [9, 0, 0, 2]),
            ("99+1=0", [0, 0, 0, 0]),
            ("000008-", [8, 8, 2, 1]),
            ("875-71C", [0, 0, 0, 0]),
            ("1234", [0, 0, 0, 3]),
            ("999+1=", [0, 0, 0, 3]),
            ("999+1-", [0, 0, 0, 3]),
            ("0-999-1=", [0, 0, 0, 3]),
            ("999+1==+C", [0, 0, 0, 0]),
            ("1000+7+2=", [9, 0, 0, 2]),
        ):
            with self.subTest(keys=keys):
                cells = INITIAL.copy()
                cells[5:] = [-(2**31)] * 19
                for label in "C" + keys:
                    cells = self.press(cells, label)
                self.assertEqual(cells[5:9], expected)

    def test_enter(self):
        for value, digit in product(range(1000), range(10)):
            m = INITIAL.copy()
            m[5:9] = value, -321, 2, 0
            out = self.press(m, str(digit))
            result = value * 10 + digit
            expected = [result, -321, 2, 0] if result <= 999 else [0, 0, 0, 3]
            self.assertEqual(out[5:9], expected)

    def test_total(self):
        for left, op, right in product(range(-999, 1000), (1, 2), (0, 1, 999)):
            m = INITIAL.copy()
            m[5:9] = right, left, op, 0
            out = self.press(m, "=")
            value = left + right if op == 1 else left - right
            self.assertEqual(
                out[5:9], [value, 0, 0, 2] if abs(value) <= 999 else [0, 0, 0, 3]
            )
