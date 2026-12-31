"""Exercise the development exporter without a xang parser or target runtime."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.xang.ir import Expr, Xang, R
from tools.xang.rebuild import controllers
from tools.xang.source import dump


class TestXangSource(unittest.TestCase):
    def test_instructions_and_term_order(self):
        f = Xang()
        f.label("again")
        f.set(0, 12 + R[0] - 3 * R[1])
        f.load(11, -R[2] + 0 * R[2] + R[2])
        f.store(0, -1)
        f.copy(R[10], -2 * R[0], 1)
        f.eq(R[1], 0, "done")
        f.le(-3, R[0], "again")
        f.reset()
        f.call(1)
        f.call(8)
        f.goto("done")
        f.fail()
        f.label("done")
        f.ok()
        self.assertEqual(
            dump(f, comments={0: "start", 10: "unused"}),
            """# start
:again
set r0 12+r0-3*r1
load r11 -r2+0*r2+r2
store 0 -1
copy r10 -2*r0 1
eq r1 0 done
le -3 r0 again
reset
call 1
call 8
goto done
# unused
fail
:done
ok
""",
        )

    def test_colliding_labels_and_aliases(self):
        f = Xang()
        long = "a" * 48
        keys = [("hex", 2), "hex_2", "hex-2", long + "x", long, 3, "3"]
        for key in keys:
            f.goto(key)
        for key in keys:
            f.label(key)
        f.ok()
        names = ["hex_2_1", "hex_2", "hex_2_2", long[:46] + "_1", long, "3_1", "3"]
        self.assertEqual(
            dump(f).splitlines(), [f"goto {n}" for n in names] + [f":{n}" for n in names] + ["ok"]
        )

    def test_expression_limits(self):
        f = Xang()
        f.set(0, Expr(-2147483647, ((11, 2147483647),) * 8))
        f.ok()
        self.assertEqual(dump(f), "set r0 -2147483647" + "+2147483647*r11" * 8 + "\nok\n")
        for bad in (
            2147483648,
            -2147483648,
            -2147483648 * R[0],
            Expr(0, ((12, 0),)),
            Expr(0, ((0, 0),) * 9),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                f.ops[0] = ("set", 0, bad)
                dump(f)

    def test_program_limits(self):
        f = Xang()
        for i in range(720):
            f.label(i)
            f.ok()
        self.assertEqual(dump(f).count("ok\n"), 720)
        f.label("extra")
        f.ok()
        with self.assertRaises(ValueError):
            dump(f)
        f.ops.pop()
        f.labels["extra"] = 0
        with self.assertRaises(ValueError):
            dump(f)

    def test_source_limits(self):
        f = Xang()
        f.ok()
        self.assertEqual(len(dump(f, comments={0: "a" * 65530})), 65536)
        for text in ("a" * 65531, "日本語", "a\rb"):
            with self.assertRaises(ValueError):
                dump(f, comments={0: text})

    def test_invalid_targets(self):
        f = Xang()
        f.goto("missing")
        with self.assertRaises(ValueError):
            dump(f)
        f.label("missing")
        with self.assertRaises(ValueError):
            dump(f)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "sources"
            cmd = [sys.executable, "-B", "-m", "tools.xang.source", str(out)]
            subprocess.run(cmd, check=True)
            expected = {p.stem + ".xang": build for p, build in controllers().items()}
            self.assertEqual({p.name for p in out.iterdir()}, set(expected))
            for name, build in expected.items():
                with self.subTest(name=name):
                    data = (out / name).read_bytes()
                    self.assertLessEqual(len(data), 65536)
                    self.assertNotIn(b"\r", data)
                    self.assertTrue(data.endswith(b"\n"))
                    lines = data.decode("ascii").splitlines()
                    labels = [line[1:] for line in lines if line.startswith(":")]
                    f = build()
                    self.assertEqual(len(labels), len(f.labels))
                    self.assertEqual(len(set(labels)), len(labels))
                    for label in labels:
                        self.assertRegex(label, r"^[a-zA-Z0-9_]{1,48}$")
                    ops = [s.split() for s in lines if s and s[0] not in "#:"]
                    self.assertEqual([a[0] for a in ops], [o[0] for o in f.ops])
                    for args, op in zip(ops, f.ops):
                        if args[0] in ("goto", "le", "eq"):
                            self.assertIn(args[-1], labels)
                        if args[0] == "call":
                            self.assertEqual(args[1:], [str(op[1])])
            marker = out / next(iter(expected))
            marker.write_bytes(b"keep")
            self.assertNotEqual(
                subprocess.run(cmd, capture_output=True, check=False).returncode, 0
            )
            self.assertEqual(marker.read_bytes(), b"keep")
