"""Compare xang emission with the reference assembler on the running SUBLEQ port."""

import unittest

from tools.xang.emitter import assemble
from tools.xang.ir import Xang, R


class TestEmitter(unittest.TestCase):
    def assert_matches_reference(self, f):
        expected = f.binary()
        actual = assemble(f)
        self.assertIsInstance(actual, bytes)
        self.assertEqual(actual, expected)

    def test_signed_constants(self):
        for value in (0, 1, -1, 0x12345678, -0x12345678):
            with self.subTest(value=value):
                f = Xang()
                f.set(0, value)
                f.ok()
                self.assert_matches_reference(f)

    def test_all_registers_and_mixed_coefficients(self):
        f = Xang()
        for i in range(12):
            f.set(i, i - 5)
        f.set(11, R[11] * 2 - R[0] * 3 + R[7] - 17)
        f.set(0, R[9] - R[2] * 4 + R[9] + 23)
        f.set(5, R[3] + R[5] - R[3])
        f.ok()
        self.assert_matches_reference(f)

    def test_comparisons_in_both_directions(self):
        for op in ("eq", "le"):
            with self.subTest(op=op):
                f = Xang()
                branch = getattr(f, op)
                f.set(0, 0)
                f.set(1, 3)
                branch(R[0], R[1] - 3, "start")
                f.fail()
                f.label("start")
                f.set(0, R[0] + 1)
                branch(R[0] * 2, 2, "start")
                f.ok()
                self.assert_matches_reference(f)

    def test_forward_and_backward_goto(self):
        f = Xang()
        f.goto("check")
        f.label("error")
        f.fail()
        f.label("check")
        f.set(2, -1)
        f.le(R[2], 0, "done")
        f.goto("error")
        f.label("done")
        f.ok()
        self.assert_matches_reference(f)

    def test_load_store(self):
        f = Xang()
        f.store(0x4000, -7)
        f.load(11, 0x4000)
        f.store(0x4010, R[11] * 3 + 1)
        f.load(0, 0x4010)
        f.ok()
        self.assert_matches_reference(f)

    def test_copy(self):
        for count in (1, 7, 32):
            with self.subTest(count=count):
                f = Xang()
                f.copy(0x4000, 0x5000, count)
                f.ok()
                self.assert_matches_reference(f)

    def test_reset(self):
        f = Xang()
        f.reset()
        f.ok()
        self.assert_matches_reference(f)

    def test_call(self):
        f = Xang()
        f.call(1)
        f.ok()
        self.assert_matches_reference(f)

    def test_fail(self):
        f = Xang()
        f.fail()
        self.assert_matches_reference(f)

    def test_long_forward_branch(self):
        f = Xang()
        f.set(0, 0)
        f.eq(R[0], 1, "end")
        for i in range(256):
            f.set(0, R[0] + i - 128)
        f.label("end")
        f.ok()
        self.assert_matches_reference(f)
