"""Test private row workers, portable lane and CUDA specialization."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from random import Random

from tests.test_inference_history import transfer
from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference.core import checked_kernels
from tools.inference.lower import Linker
from tools.inference.models.muse import FACTOR, KEY, MuseGraph, constants
from tools.inference.norm import emit, match
from tools.inference.ports import HALT, RESULT, Assembler, Reg


def sample(n, tables, grouped):
    offsets, rom = tables
    code = checked_kernels()
    graph = MuseGraph(offsets, code)
    graph.layout(1)
    graph.inputs = graph.outputs = 1
    graph.qk("x", KEY, n)
    graph.stages = graph.stages[-4:]
    p = Assembler(code)
    size = n * 128
    src = p.ram(0, size)
    dst = p.ram(0, size + n)
    p.ram(0, 128)
    ram = p.ram(0, graph.scratch)
    lut = p.bank(1, len(rom) // 4, rom)
    link = Linker(p, graph, [ram, lut], rom)
    zero, pc = p.var(), Reg(26)
    p.set(zero, 0)
    p.set(pc, len(p.blocks) + 3)
    p.emit("move", [(24, src, zero.i)])
    p.emit("move", [(24, src, zero.i)], target=pc)
    transfer(p, size, src, 0, ram, KEY)
    if grouped:
        start, done = p.label(), p.label()
        p.launch(start)
        p.jump(done)
        p.mark(start)
        emit(link, *match(graph, 0))
        p.mark(done)
    else:
        link.stages(0, 0)
    transfer(p, size, ram, KEY, dst, 0)
    transfer(p, n, ram, FACTOR, dst, size)
    p.set(Reg(RESULT), size + n)
    p.jump(HALT)
    return graph, p, zero


class Norm(unittest.TestCase):
    def test_match(self):
        graph, _, _ = sample(2, constants(), False)
        self.assertIsNotNone(match(graph, 0))
        for i in range(4):
            orig = graph.stages[i]
            data = bytearray(orig)
            data[-1] ^= 1
            graph.stages[i] = bytes(data)
            self.assertIsNone(match(graph, 0))
            graph.stages[i] = orig

    def test_rows(self):
        tables = constants()
        rng = Random(401)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")

            def run(exe, x, width=3, watchdog=1 << 40):
                res = subprocess.run(
                    [exe, root, "ids", "0", "auto"],
                    env=dict(
                        os.environ,
                        TRACE="1",
                        XOS_GPU_LANES=str(width),
                        OMP_WAIT_POLICY="PASSIVE",
                        OMP_NUM_THREADS=str(width),
                        XOS_WATCHDOG=str(watchdog),
                    ),
                    text=True,
                    input=",".join(map(str, x)),
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                self.assertIn(res.returncode, (0, 3, 4), res.stderr)
                if res.returncode:
                    self.assertFalse(res.stdout)
                return res.returncode, res.stdout

            for n in (2, 32):
                path = root / "program.xsi"
                _, old, _ = sample(n, tables, False)
                _, new, zero = sample(n, tables, True)
                xs = [[0] * (128 * n)]
                for a in (10000, 120000, 1000000):
                    xs.append([rng.randint(-a, a) for _ in range(128 * n)])
                for bad in [-(1 << 31), (1 << 29) - 1, 1 << 29]:
                    data = xs[1].copy()
                    data[-1] = bad
                    xs.append(data)
                old.save(path, xsqt=True)
                expected = [run(cpu, x) for x in xs]
                self.assertEqual([v[0] for v in expected[:5]], [0, 0, 0, 0, 3])
                new.save(path, xsqt=True)
                for x, want in zip(xs, expected, strict=True):
                    self.assertEqual(run(cpu, x), want)
                self.assertEqual(run(cpu, xs[0], 1, 8)[0], 4)
                source = generate(new)
                self.assertIn("#define XOS_NORM 1", source)
                if os.environ.get("XOS_TEST_CUDA") != "1":
                    continue
                (root / "predecoded.h").write_text(source)
                compile_cuda(root, predecode=True)
                gpu = root / "gpu"
                for x, want in zip(xs, expected, strict=True):
                    self.assertEqual(run(gpu, x, 32), want)
                self.assertEqual(run(gpu, xs[1], 1), expected[1])
                pc = next(iter(new.norms))
                new.blocks[pc][4][1] = (47, -2, zero.i)
                new.save(path, xsqt=True)
                self.assertEqual(run(gpu, xs[1], 32), expected[1])
