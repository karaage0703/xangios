# /// script
# requires-python = ">=3.10"
# dependencies = ["z3-solver==4.15.4.0"]
# ///
"""Run with uv run tools/host/verify_app/test_check.py."""

import json
import subprocess
import sys
import unittest
import zlib
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest.mock import patch

import z3
from check import check
from subleq import paths

# A one-instruction XSQT program. Subtract one from cell 4 to return success.
EXIT = pack("<4s5I4H", b"XSQT", 1, 1, 20, 10, 1, 2, 4, 1, 0)
DATA = pack("<4s6I", b"XAR2", 28 + 2 * len(EXIT), 16384, 2, 28, 60, 92) + EXIT * 2


class Verification(unittest.TestCase):
    def test_app_without_setup_or_fixed_bundle_name(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("spec", "formal", "generated/verification"):
                (root / name).mkdir(parents=True)
            (root / "player.json").write_text('{"bundle":"pair.xapp"}')
            (root / "pair.xapp").write_text('{"entry":"a.xang","modules":["b.xang"]}')
            (root / "spec/README.md").write_text("Leave the input unchanged.")
            (root / "formal/properties.py").write_text(
                "from types import SimpleNamespace\n"
                "from z3 import Int\n"
                "x = Int('x')\n"
                "def cases(): yield SimpleNamespace(name='same', assumptions=[x > 0])\n"
            )
            bindings = root / "generated/verification/bindings.py"
            bindings.write_text(
                "from properties import x\n"
                "def prepare(data, modules): return None\n"
                "def bind(case, init, modules): return ('b',), {42:x}, [], {42:x}\n"
            )
            image = pack("<4sIII", b"XAZ3", len(DATA), 1280, 720) + zlib.compress(DATA)
            (root / "pair.bin").write_bytes(image)
            cmd = [
                sys.executable,
                Path(__file__).with_name("check.py").resolve(),
                "pair.bin",
            ]

            def run(flag):
                return subprocess.run(
                    [*cmd, flag], cwd=root, capture_output=True, text=True
                )

            saved = run("--write-result")
            self.assertEqual(saved.returncode, 0, saved.stderr)
            result = bindings.with_name("result.json")
            before = result.read_bytes()
            self.assertEqual(json.loads(before)["case_modules"], {"same": [1]})
            self.assertEqual(run("--check-result").returncode, 0)
            bindings.write_text(bindings.read_text().replace("42", "43"))
            self.assertIn("does not match", run("--check-result").stderr)
            bindings.write_text(bindings.read_text().replace("[],", "[x < 0],"))
            self.assertIn("empty or undecidable", run("--write-result").stderr)
            self.assertEqual(result.read_bytes(), before)

    def test_exit_and_mailbox(self):
        check(DATA, [0], "reset", {576: 1, 577: 9}, [], {576: 0, 577: 0})
        with self.assertRaisesRegex(ValueError, "counterexample"):
            check(DATA, [0, 1], "early exit", {}, [], {576: 0})
        for chain in ([], [1, 0], [1] * 33):
            with self.assertRaisesRegex(ValueError, "invalid dispatch"):
                check(DATA, chain, "invalid", {}, [], {576: 0})

    def test_handoff_obligations(self):
        flag = z3.Int("flag")

        def step(code, ram, budget):
            self.assertEqual([ram[i] for i in range(576, 580)], [0] * 4)
            if 42 not in ram:
                yield {**ram, 42: 3, 576: flag, 578: 12}, [], set(), (10, 20)
            else:
                self.assertEqual(budget, (10, 20))
                yield ram, [], set(), budget

        with patch("subleq.paths", step):
            check(DATA, [0, 1], "handoff", {}, [flag == 1], {42: 3})
            with self.assertRaisesRegex(ValueError, "counterexample"):
                check(DATA, [0, 1], "conditional exit", {}, [flag >= 0], {42: 3})

    def test_dispatch_limit(self):
        # The entry calls module 1 repeatedly. The last call can exit or repeat.
        next_id = z3.Int("next_id")

        def step(code, ram, budget):
            n = ram[42] + 1
            yield {**ram, 42: n, 576: next_id if n == 32 else 1}, [], set(), budget

        with patch("subleq.paths", step):
            full = [0] + [1] * 31
            check(DATA, full[:-1], "prefix", {42: 0}, [], {576: 1})
            for chain, start in ((full, 0), (full[1:], 1)):
                with self.subTest(entry=chain[0]):
                    inputs = {42: start}
                    check(DATA, chain, "exit", inputs, [next_id == 0], {42: 32})
                    with self.assertRaisesRegex(ValueError, "dispatch limit=32 next=1"):
                        check(DATA, chain, "repeat", inputs, [next_id == 1], {42: 32})
                    either = [next_id >= 0, next_id <= 1]
                    with self.assertRaisesRegex(ValueError, "counterexample"):
                        check(DATA, chain, "either", inputs, either, {42: 32})
            with self.assertRaisesRegex(ValueError, "invalid dispatch"):
                check(DATA, [1] * 32, "no entry", {42: 0}, [next_id == 0], {42: 32})

    def test_limits_and_addresses(self):
        with self.assertRaisesRegex(ValueError, "instruction limit"):
            list(paths([(2, 4, 1)], {}, (0, 1)))
        with self.assertRaisesRegex(ValueError, "copy limit"):
            list(paths([(1, 7, 1)], {0: 3}, (10, 0)))
        address = z3.Int("address")
        with self.assertRaisesRegex(ValueError, "counterexample"):
            check(DATA, [0], "alias", {address: 4, 3: 5}, [address == 3], {3: 5})


if __name__ == "__main__":
    unittest.main()
