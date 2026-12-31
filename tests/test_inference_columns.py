"""Compare the column workers with the ordinary SUBLEQ row loop."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.host.inference.pack import compile_cpu
from tools.inference.cache import CacheLayout
from tools.inference.core import C, Graph, checked_kernels, read, write
from tools.inference.lower import Linker, independent
from tools.inference.ports import HALT, RESULT, Assembler, Reg


def frame(width, indexed):
    source = read(0, 0, 128, 1)
    if indexed:
        return (
            "mul16",
            32,
            width,
            [
                read(17, 4096, 0),
                source,
                read(1, 0, 0, 1, port=1, index=17, count=2, scale=128),
            ],
            [write(9, 4224, 128, 1)],
        )
    return "mul20", 32, width, [source, read(1, 4096)], [write(9, 0, 128, 1)]


class Columns(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_grouped_transfers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")
            for layer in (0, 1):
                self.check_groups(root, cpu, layer)

    def check_groups(self, root, cpu, layer):
        graph = Graph({}, checked_kernels())
        graph.cache = CacheLayout((True, False), 3, 512)
        graph.scratch = 8192
        graph.layout(5)
        bank = graph.bank(layer)
        expected = {}
        values = [j * 11 - 15347 for j in range(4096)]
        cases = [
            (0, values),
            (bank.count - 1, values),
            (-1, values),
            (bank.count, values),
            (0, [-(1 << 31)]),
            (0, [(1 << 31) - 1, 1, -1]),
        ]
        for grouped in (False, True):
            p = Assembler(checked_kernels())
            ram, out = p.ram(0, graph.scratch), p.ram(0, 2080)
            p.ram(0, 4)
            link = Linker(p, graph, [ram], b"")
            kv, base, scale = link.memory(0, bank.base + 128, bank.count, bank.stride)
            for slot in range(bank.count):
                for j in range(128):
                    p.write(kv, slot * scale + base + j, 1000 * slot - j)
            steps = [
                ("sum", 32, 128, [read(0, 1, 128, 1)], [write(1, 4100)], False),
                (
                    "move",
                    16,
                    128,
                    [read(17, 0, 0), bank.load(0, 128, 1)],
                    [write(0, 4200, 128, 1)],
                    True,
                ),
            ]
            for name, n, m, inputs, outputs, every in steps:
                args = name, n, m, inputs, outputs, [0] * 24, every
                if grouped:
                    self.assertTrue(link.grouped(*args))
                else:
                    link.rows(*args, -1)
            for i in range(2080):
                p.read(Reg(0), ram, 4100 + i if i < 32 else 4200 + i - 32)
                p.write(out, i, Reg(0))
            p.set(Reg(RESULT), 2080)
            p.jump(HALT)
            p.save(root / "program.xsi", xsqt=True)
            for i, (slot, data) in enumerate(cases):
                result = subprocess.run(
                    [cpu, root, "ids", "1", "auto"],
                    check=False,
                    text=True,
                    input=",".join(map(str, [slot, *data])),
                    capture_output=True,
                    timeout=10,
                )
                if not grouped:
                    self.assertEqual(
                        result.returncode, 0 if i < 2 else 3, result.stderr
                    )
                    expected[i] = result.returncode, result.stdout
                self.assertEqual((result.returncode, result.stdout), expected[i])
                if i < 2:
                    self.assertEqual(
                        list(map(int, result.stdout.split()))[32:-1],
                        [slot * 1000 - j for j in range(128)] * 16,
                    )

    def test_dependencies(self):
        for indexed in (True, False):
            name, n, m, inputs, outputs = frame(64, indexed)
            self.assertTrue(independent(name, n, m, inputs, outputs))
            self.assertFalse(independent("squares20", n, m, inputs, outputs))
            self.assertFalse(independent(name, n, m, inputs, [write(9, 1, 128, 1)]))
            self.assertFalse(independent(name, n, m, inputs, [write(9, 4096, 128, 1)]))
            self.assertFalse(independent(name, n, m, inputs, [write(9, 0, 32, 1)]))

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")
            for m, indexed in ((128, False), (128, True), (64, True)):
                self.compare(root, cpu, m, indexed)

    def compare(self, root, cpu, width, indexed):
        name, n, m, reads, writes = frame(width, indexed)
        data = [i * 17 - 40000 for i in range(4096)]
        data.extend([1] if indexed else [i * 17003 - 170001 for i in range(n)])
        code = checked_kernels()
        reference = None
        for parallel in (False, True):
            p = Assembler(code)
            ram, output = p.ram(0, 8320), p.ram(0, 4096)
            p.ram(0, 4)
            rom = p.table([i * 471 - 71212 for i in range(256)])
            link = Linker(p, Graph({}, code), [ram, rom], b"", parallel=parallel)
            args = name, n, m, reads, writes, [0] * 18 + [-C, 0, C, -1, 1, 0]
            if parallel:
                start, end = p.label(), p.label()
                p.launch(start)
                p.jump(end)
                p.mark(start)
                link.columns(*args)
                p.jump(HALT)
                p.mark(end)
            else:
                link.rows(*args, True, -1)
            # Include all gaps between the half rows in the comparison.
            for i in range(4096):
                p.read(Reg(0), ram, writes[0][1] + i)
                p.write(output, i, Reg(0))
            p.set(Reg(RESULT), 4096)
            p.jump(HALT)
            p.save(root / "program.xsi", xsqt=True)
            for lanes in (1, 7) if parallel else (1,):
                result = subprocess.run(
                    [cpu, root, "ids", "1", "auto"],
                    input=",".join(map(str, data)),
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=10,
                    env={
                        **os.environ,
                        "OMP_NUM_THREADS": str(lanes),
                        "OMP_DYNAMIC": "FALSE",
                    },
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                values = list(map(int, result.stdout.split()))
                self.assertEqual(len(values), 4097)
                self.assertTrue(any(values[:-1]))
                if not parallel:
                    reference = values
                self.assertEqual(values, reference)
