"""Compare layer-wise SUBLEQ control with the position-major interpreter."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.host.inference.pack import compile_cpu
from tools.inference.boot import boot
from tools.inference.cache import CacheLayout
from tools.inference.core import POS, SLOT, Graph, checked_kernels, read, write
from tools.inference.ports import Assembler


class Tape(Graph):
    # The live vector contains the current token, position and ring slot.
    # Two separate running totals make wrong section ordering observable.
    scratch = 64
    cache = CacheLayout((True, False), 3, 1)
    prefill_state = (20, 3)

    def position(self):
        self.stage(
            "move",
            1,
            1,
            [read(17, POS), read(0, self.tokens, index=17, count=self.length)],
            [write(0, 20)],
        )
        self.unary("move", POS, 21, 1)
        self.unary("move", SLOT, 22, 1)
        self.prefill_ends = [len(self.stages)]
        for i in range(2):
            self.stage(
                "sum", 1, 1, [read(0, 21 + i), read(1, 30 + i)], [write(1, 30 + i)]
            )
            self.stage("sum", 1, 1, [read(0, 30 + i), read(1, 20)], [write(1, 20)])
            self.prefill_ends.append(len(self.stages))

    def project(self):
        self.stage(
            "move",
            1,
            1,
            [read(0, 20)],
            [
                write(0, self.tokens + 1, selector=POS, count=self.length),
                write(0, self.score),
            ],
        )


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Prefill(unittest.TestCase):
    def test_causal_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            cpu = d / "cpu"
            compile_cpu(cpu, "portable")
            code = checked_kernels()
            for count in (1, 2, 3, 8, 32):
                p = Assembler(code, 128)
                p.ram(1, 0)
                p.ram(1, 0)
                p.ram(0, 128)
                g = Tape({}, code).build(1, 64)
                boot(p, g, 1000000, [p.ram(0, g.words)], b"", batch_size=count)
                p.save(d / "program.xsi", xsqt=True)
                for n in (1, 2, 3, 4, 7, 8, 9, 19, 61):
                    for lanes in (1, 4):
                        with self.subTest(count=count, n=n, lanes=lanes):
                            result = subprocess.run(
                                [cpu, d, "ids", "4", "64"],
                                input=",".join(str(1 + i) for i in range(n)),
                                text=True,
                                capture_output=True,
                                check=False,
                                timeout=10,
                                env={"OMP_NUM_THREADS": str(lanes)},
                            )
                            self.assertEqual(result.returncode, 0, result.stderr)
                            token = n
                            expected = []
                            for pos in range(n - 1, n + 3):
                                token += sum(j + j % 3 for j in range(pos + 1))
                                expected.append(token)
                            self.assertEqual(
                                list(map(int, result.stdout.split())),
                                expected + [token],
                            )
