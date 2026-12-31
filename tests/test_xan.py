"""Compile xan with the installed terminal and execute its standalone output."""

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import program_table
from tools.host import reference


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux development terminal")
class Xan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        cls.cli = cls.base / "bin" / "xang"
        subprocess.run(
            ["sh", "tools/build-xang.sh", cls.cli.parent, "--geometry-only"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
        )

    def setUp(self):
        self.source = self.base / "input.xan"
        self.out = self.base / (self._testMethodName + ".bin")

    def invoke(self, data, reject=False):
        self.source.write_bytes(data)
        result = subprocess.run(
            [self.cli, "xan", self.source, self.out],
            cwd=self.base,
            env={"PATH": "/nonexistent"},
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, int(reject), result.stderr)

    def test_add(self):
        self.invoke(b"000124")
        raw = self.out.read_bytes()
        self.assertEqual(program_table.body(raw), raw)
        self.assertEqual(program_table.COUNT.unpack_from(raw), (4,))
        code = list(program_table.INSTRUCTION.iter_unpack(raw[4:]))
        cells = [4, 3, 2, 1, -4, 0] + [0] * 18
        self.assertEqual(reference.run(code, cells)[:6], [0, 3, -2, 1, -4, 0])

    def test_single_word(self):
        self.invoke(b"800")
        raw = program_table.body(self.out.read_bytes())
        self.assertEqual(program_table.COUNT.unpack_from(raw), (1,))

    def test_conditional(self):
        self.invoke(b"401002003")
        raw = program_table.body(self.out.read_bytes())
        code = list(program_table.INSTRUCTION.iter_unpack(raw[4:]))
        for left, expected in ((0, 2), (1, 3)):
            cells = [left, 0, 0, 0, 0, 0, 1, -1] + [0] * 16
            self.assertEqual(reference.run(code, cells)[0], expected)

    def test_nested_sequence(self):
        # If M[0] <= M[1], set M[0] to 2 then add M[4]. Otherwise leave it alone.
        self.invoke(b"401900002104800")
        code = list(program_table.INSTRUCTION.iter_unpack(self.out.read_bytes()[4:]))
        for left, expected in ((0, 5), (1, 1)):
            cells = [left, 0, 0, 0, 3, 0, 1, -1] + [0] * 16
            self.assertEqual(reference.run(code, cells)[0], expected)

    def test_max_words_with_newline(self):
        self.invoke(b"009" * 64 + b"\n")
        raw = program_table.body(self.out.read_bytes())
        self.assertEqual(program_table.COUNT.unpack_from(raw), (640,))

    def test_reject(self):
        for data in (
            b"",
            b"\n",
            b"00",
            b"0000",
            b"000\n\n",
            b"000\r\n",
            b"000\n00",
            b" 00",
            b"+00",
            b"0\x000",
            "０".encode(),
            b"800" * 65,
            b"030",
            b"801",
            b"900000",
            b"400800",
        ):
            with self.subTest(data=data):
                self.invoke(data, reject=True)
                self.assertFalse(self.out.exists())

    def test_no_overwrite(self):
        self.out.write_bytes(b"keep")
        self.invoke(b"800", reject=True)
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_no_symlink(self):
        target = self.base / "missing"
        self.out.symlink_to(target)
        self.invoke(b"800", reject=True)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
