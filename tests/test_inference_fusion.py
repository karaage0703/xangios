"""Compare combined SUBLEQ forks and split reductions to the serial program."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from random import Random

from tools.host.inference.pack import compile_cpu
from tools.inference import fusion, join
from tools.inference.core import C, Graph, checked_kernels, read, write
from tools.inference.lower import Linker
from tools.inference.ports import HALT, RESULT, Assembler, Reg


def model(rotation):
    g = Graph({}, checked_kernels())
    g.scratch = 24601
    if rotation:

        def rot(m, base, coeff, dst):
            g.stage(
                "mul16",
                32,
                m,
                [
                    read(17, 0, 0),
                    read(0, base, 128, 1),
                    read(1, coeff, 0, 1, port=1, index=17, count=3, scale=128),
                ],
                [write(9, dst, 128, 1)],
                every=True,
            )

        rot(128, 1, 0, 8193)
        rot(64, 65, 384, 12289)
        rot(64, 1, 448, 12353)
        g.stage("sum", 4096, 1, [read(0, 12289), read(1, 8193)], [write(1, 8193)])
        g.mul(8193, 4097, 16385, 4096, 10)
    else:
        g.diff(4097, 1, 8193, 4096)
        g.stage(
            "mul16",
            32,
            128,
            [read(0, 8193, 128, 1), read(1, 12289, 1, 0)],
            [write(9, 4097, 128, 1)],
            every=True,
        )
        g.stage("sum", 4096, 1, [read(0, 4097), read(1, 1)], [write(1, 1)])
    return g


def build(root, rotation, single):
    g = model(rotation)
    count, values = fusion.match(g, 0)
    assert count == len(g.stages)
    p = Assembler(checked_kernels())
    mem = p.ram(0, g.scratch)
    out = p.ram(0, 12288)
    p.ram(0, 4)
    lut = p.table([(i * 1979) % 130903 - 64000 for i in range(768)])
    link = Linker(p, g, [mem, lut], b"")
    if single:
        run, end = p.label(), p.label()
        p.launch(run)
        p.jump(end)
        p.mark(run)
        fusion.emit(link, values)
        p.mark(end)
    else:
        for f in g.stages:
            name, n, m, r, w, every = fusion.shape(g, f)
            link.rows(name, n, m, r, w, fusion.INIT, every, -1)
    for j in range(12288):
        p.read(Reg(0), mem, j + (8193 if rotation else 1))
        p.write(out, j, Reg(0))
    p.set(Reg(RESULT), 12288)
    p.jump(HALT)
    p.save(root / "program.xsi", xsqt=True)


def squares(root, bits, parallel, width):
    p = Assembler(checked_kernels())
    ram = p.ram(0, width)
    out = p.ram(0, 1)
    p.ram(0, 4)
    g = Graph({}, p.programs)
    g.scratch = width
    link = Linker(p, g, [ram], b"")
    args = (
        f"squares{bits}",
        1,
        width,
        [read(0, 0, 0, 1)],
        [write(9, 0)],
        fusion.INIT,
        False,
    )
    if parallel:
        assert link.grouped(*args)
    else:
        link.rows(*args, -1)
    p.read(Reg(0), ram, 0)
    p.write(out, 0, Reg(0))
    p.set(Reg(RESULT), 1)
    p.jump(HALT)
    p.save(root / "program.xsi", xsqt=True)


def norm_graph(residual):
    g = Graph({("gain", True): 0}, checked_kernels())
    g.hidden = 128
    g.scratch = 513
    g.mul(0, 512, 128, 128, 20 if residual else 15, True)
    g.gain(2, True, 256)
    g.mul(128, 256, 128, 128, 16)
    if residual:
        g.stage("sum", 128, 1, [read(0, 128), read(1, 384)], [write(1, 384)])
    return g


def norm_image(root, residual, joined, invalid):
    g = norm_graph(residual)
    count, args = join.match(g, 0)
    assert count == len(g.stages)
    p = Assembler(checked_kernels())
    mem = p.ram(0, g.scratch)
    out = p.ram(0, 384)
    p.ram(0, 4)
    lut = p.table([C if invalid and i == 127 else 40000 + i * 17 for i in range(128)])
    words = p.table(range(128))
    link = Linker(p, g, [mem, lut, words], b"")
    if joined:
        worker, done = p.label(), p.label()
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        join.emit(link, args)
        p.mark(done)
    else:
        for frame in g.stages:
            name, n, m, r, w, every = fusion.shape(g, frame)
            link.rows(name, n, m, r, w, fusion.INIT, every, -1)
    for j in range(384):
        p.read(Reg(0), mem, j + 128)
        p.write(out, j, Reg(0))
    p.set(Reg(RESULT), 384)
    p.jump(HALT)
    p.save(root / "program.xsi", xsqt=True)


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Fusion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        compile_cpu(cls.root / "cpu", "portable")

    def execute(self, data, lanes):
        p = subprocess.run(
            [self.root / "cpu", self.root, "ids", "1", "auto"],
            check=False,
            input=",".join(map(str, data)),
            text=True,
            capture_output=True,
            env=dict(os.environ, OMP_DYNAMIC="FALSE", OMP_NUM_THREADS=str(lanes)),
            timeout=12,
        )
        return p.returncode, p.stdout

    def test_disjoint(self):
        for rotation in (False, True):
            g = model(rotation)
            self.assertIsNotNone(fusion.match(g, 0))
            g.scratch = 8192
            self.assertIsNone(fusion.match(g, 0))
            g = model(rotation)
            g.stages[1] = g.stages[0]
            self.assertIsNone(fusion.match(g, 0))
            g = model(rotation)
            g.stages.pop()
            self.assertIsNone(fusion.match(g, 0))

    def test_normalization(self):
        rng = Random(2401)
        valid = [rng.randint(-65536, 65536) for _ in range(512)] + [1 << 16]
        bad = valid.copy()
        bad[94] = -(1 << 31)
        for residual in (False, True):
            g = norm_graph(residual)
            g.scratch -= 1
            self.assertIsNone(join.match(g, 0))
            g = norm_graph(residual)
            g.stages[1] = g.stages[0]
            self.assertIsNone(join.match(g, 0))
            for invalid in (False, True):
                norm_image(self.root, residual, False, invalid)
                expected = [self.execute(v, 1) for v in (valid, bad)]
                self.assertEqual([x[0] for x in expected], [3 if invalid else 0, 3])
                norm_image(self.root, residual, True, invalid)
                for lanes in (1, 7, 128):
                    for v, answer in zip((valid, bad), expected, strict=True):
                        self.assertEqual(self.execute(v, lanes), answer)

    def test_forks(self):
        rng = Random(99999)
        for rotation in (False, True):
            valid = [
                [i] + [rng.randint(-65535, 65535) for _ in range(12321)]
                for i in (0, 1, 2)
            ]
            fault = (
                [[-1], [3]]
                if rotation
                else [[0, -2147483648] + [0] * 4095 + [2147483647]]
            )
            build(self.root, rotation, False)
            expected = [self.execute(a, 1) for a in valid + fault]
            self.assertEqual(
                [r[0] for r in expected], [0] * len(valid) + [3] * len(fault)
            )
            build(self.root, rotation, True)
            for lanes in [1, 7, 16]:
                for i, inputs in enumerate(valid + fault):
                    with self.subTest(rotation=rotation, lanes=lanes, case=i):
                        self.assertEqual(self.execute(inputs, lanes), expected[i])

    def test_fractional_carry(self):
        width = 1024
        rng = Random(981)
        for bits in (16, 20, 21):
            # Every individual group rounds down to zero in the first case.
            # Overflow across groups in the last two must reject the request.
            small = 1 << (bits // 2 - 3)
            large = 1 << ((bits + 22) // 2)
            cases = (
                [small] * width,
                [rng.randint(-50000, 50000) for _ in range(width)],
                [0] * (width - 1) + [-(1 << 31)],
                [large] * width,
                [0] * (width - 1) + [1 << 28],
            )
            for parallel in (False, True):
                squares(self.root, bits, parallel, width)
                for lanes in (1, 7) if parallel else (1,):
                    for index, values in enumerate(cases):
                        with self.subTest(
                            bits=bits, parallel=parallel, lanes=lanes, case=index
                        ):
                            status, output = self.execute(values, lanes)
                            value = sum(v * v for v in values) >> bits
                            if value >= 1 << 31:
                                self.assertEqual((status, output), (3, ""))
                            else:
                                self.assertEqual(status, 0)
                                self.assertEqual(int(output.split()[0]), value)
