"""Exercise both carry paths and both gain lookups in a real two-bank tape."""

import os
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path

from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference.bridge import emit
from tools.inference.core import checked_kernels
from tools.inference.lower import Linker
from tools.inference.models.muse import MuseGraph, norm_table
from tools.inference.ports import HALT, RESULT, Assembler, Reg


def factor(s, bits, precision, eps):
    t = sum(x * x for x in s) >> bits
    g = 0
    while t >= 4096:
        t >>= 4
        g += 1
    return list(norm_table(precision, eps, [g]))[t]


def mul(x, y, bits):
    a = (abs(x * y) + (1 << (bits - 1))) >> bits
    return -a if x * y < 0 else a


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class BatchNorm(unittest.TestCase):
    def test_both(self):
        cols, rows = 128, 4
        words = cols * rows
        gain = [65536, 32768, -32768, -65536]
        codes = checked_kernels()
        p = Assembler(codes)
        values = p.ram(0, words)
        dest = p.ram(0, words)
        p.ram(0, 4)
        state = p.ram(0, words)
        post = p.bank(2, cols)
        pre = p.bank(2, cols, offset=cols * 2)
        table = (
            list(norm_table(15, 1e-8, range(6)))
            + list(norm_table(6, 1e-5, range(6)))
            + gain
            + [0] * (65536 - len(gain))
        )
        rom = p.table(table)
        g = MuseGraph({"pre": 24576, "post": 0}, codes)
        link = Linker(p, g, [values, rom, post, pre], b"")
        # The predecoder requires a complete read pair in the image.
        zero, pc = p.var(), Reg(26)
        p.set(zero, 0)
        p.set(pc, len(p.blocks) + 3)
        p.emit("move", [(24, values, zero.i)])
        p.emit("move", [(24, values, zero.i)], target=pc)
        count = p.var()
        p.set(count, rows)
        worker, done = p.label(), p.label()
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        emit(link, count, rows, cols, values, state, dest, (2, 49152), (3, 49152))
        p.mark(done)
        p.set(Reg(RESULT), words)
        p.jump(HALT)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p.save(root / "program.xsi", [0], xsqt=True)
            (root / "source-0").write_bytes(
                array(
                    "H",
                    [i % 4 for i in range(cols)] + [(i + 1) % 4 for i in range(cols)],
                ).tobytes()
            )
            compile_cpu(root / "cpu", "portable")
            gpu = os.environ.get("XOS_TEST_CUDA") == "1"
            if gpu:
                source = generate(p)
                self.assertIn("#define XOS_BRIDGE 1", source)
                (root / "predecoded.h").write_text(source)
                compile_cuda(root, predecode=True)

            def run(engine, inputs):
                r = subprocess.run(
                    [root / engine, root, "ids", "0", "auto"],
                    check=False,
                    input=",".join(map(str, inputs)),
                    env=dict(
                        os.environ, OMP_NUM_THREADS="2", XOS_GPU_LANES="32", TRACE="1"
                    ),
                    text=True,
                    capture_output=True,
                    timeout=15,
                )
                return r

            data = []
            expected = []
            for k in [0, 10000, 20000000, 130000000]:
                x = [k + j for j in range(cols)]
                data.extend(x)
                a = factor(x, 21, 15, 1e-8)
                s = [mul(mul(t, a, 20), gain[i % 4], 16) for i, t in enumerate(x)]
                b = factor(s, 20, 6, 1e-5)
                expected.extend(
                    mul(mul(t, b, 15), gain[(i + 1) % 4], 16) for i, t in enumerate(s)
                )
            for engine in ["cpu", "gpu"] if gpu else ["cpu"]:
                result = run(engine, data)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    list(map(int, result.stdout.split()))[:words], expected
                )
                if engine == "gpu":
                    self.assertIn("1 consecutive joins", result.stderr)
                bad = run(engine, [1 << 29] * words)
                self.assertEqual(bad.returncode, 3, bad.stderr)
