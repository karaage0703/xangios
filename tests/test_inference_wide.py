"""Exercise the actual checked SUBLEQ programs, including cross-part carries."""

import math
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference import wide
from tools.inference.core import C, checked_kernels
from tools.inference.lower import Linker
from tools.inference.models.muse import H, MuseGraph, X, Y
from tools.inference.ports import HALT, RESULT, Assembler, Reg


def expected(total):
    segment = next(i for i in range(11) if total < 4096 << (4 * i))
    rounded = (total >> (4 * segment)) << (4 * segment)
    return round(32768 / math.sqrt(rounded / (H * 32768) + 1e-8))


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Wide(unittest.TestCase):
    def test_match(self):
        graph = MuseGraph({"post": 0, "pre": 24576}, checked_kernels())
        graph.norm(Y, X, "post")
        self.assertIsNotNone(wide.match(graph, 0))
        graph.stages[1] = graph.stages[2]
        self.assertIsNone(wide.match(graph, 0))
        graph = MuseGraph({"post": 0, "pre": 24576}, checked_kernels())
        graph.norm(Y, X, "pre")
        self.assertIsNone(wide.match(graph, 0))

    def test_wide_post(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            code = checked_kernels()
            g = MuseGraph({"post": 0}, code)
            p = Assembler(code)
            parts = H // 16
            bank = p.ram(0, 3 * parts)
            out = p.ram(0, 1)
            p.ram(0, 4)
            ram = p.ram(0, 1)
            rom = p.table(
                round(32768 / math.sqrt((q << (i * 4)) / (H * 32768) + 1e-8))
                for i in range(6)
                for q in range(4096)
            )
            wide.fold(Linker(p, g, [ram, rom], b""), bank, parts, 0)
            p.read(Reg(0), ram, 0)
            p.write(out, 0, Reg(0))
            p.set(Reg(RESULT), 1)
            p.jump(HALT)
            p.save(root / "program.xsi", xsqt=True)
            compile_cpu(root / "cpu", "portable")

            def check(whole, fraction):
                total = sum(whole) + sum(fraction) // C
                # Shift each part into the 29-bit limbs, carrying
                # discarded bits forward so segment edges stay exact.
                limbs = []
                tail = 0
                for w, f in zip(whole, fraction):
                    chunk, tail = divmod(w * C + f + tail, 256)
                    limbs.append(divmod(chunk, C))
                high = [m // C for m, v in limbs]
                mid = [m % C for m, v in limbs]
                low = [v for m, v in limbs]
                r = subprocess.run(
                    [root / "cpu", root, "ids", "1", "auto"],
                    input=",".join(map(str, mid + low + high)),
                    text=True,
                    capture_output=True,
                    env=dict(os.environ, OMP_NUM_THREADS="1"),
                    check=True,
                    timeout=8,
                )
                self.assertEqual(int(r.stdout.split()[0]), expected(total), total)

            for value in [0, 1, 2535107565, (4 * C - 1) * parts] + [
                (1 << n) + offset
                for n in (12, 16, 20, 24, 28, 29, 31, 32, 36, 40, 44, 48)
                for offset in (-1, 0, 1)
            ]:
                q, r = divmod(value, parts)
                check([q + int(j < r) for j in range(parts)], [0] * parts)
            check(
                [1295368341, 1239739223] + [0] * (parts - 2),
                [C - 1, 1] + [0] * (parts - 2),
            )
            # A single fractional carry changes the lookup segment.
            for n in (12, 16, 20, 24, 28, 29, 32, 36):
                q, r = divmod((1 << n) - 1, parts)
                whole = [q + int(j < r) for j in range(parts)]
                check(whole, [C - 1] + [0] * (parts - 2) + [1])
            check([4 * C - 1] * parts, [C - 1] * parts)
            rng = random.Random(7019)
            for maximum in (100, C // 100, 4 * C):
                check(
                    [rng.randrange(maximum) for _ in range(parts)],
                    [rng.randrange(C) for _ in range(parts)],
                )

    def test_post_stages(self):
        for batch_size in (1, 2):
            with self.subTest(batch_size=batch_size):
                self.check_post_stages(batch_size)

    def check_post_stages(self, batch_size):
        from tests.test_inference_history import transfer
        from tools.inference.models.muse import FACTOR, constants

        offsets, data = constants()
        code = checked_kernels()
        graph = MuseGraph(offsets, code)
        graph.inputs = graph.outputs = 1
        graph.words = graph.scratch
        graph.norm(Y, X, "post")
        graph.stages = graph.stages[:3]
        graph.prefill_state = (Y, H)
        graph.prefill_ends = [3]
        p = Assembler(code)
        source = p.ram(0, H)
        out = p.ram(0, 1)
        p.ram(0, 4)
        ram = p.ram(0, FACTOR + 1)
        rom = p.bank(1, len(data) // 4, data)
        zero, pc = p.var(), Reg(26)
        p.set(zero, 0)
        p.set(pc, len(p.blocks) + 3)
        p.emit("move", [(24, source, zero.i)])
        p.emit("move", [(24, source, zero.i)], target=pc)
        transfer(p, H, source, 0, ram, Y)
        Linker(p, graph, [ram, rom], data).stages(0, 0, batch_size=batch_size)
        p.read(Reg(0), ram, FACTOR)
        p.write(out, 0, Reg(0))
        p.set(Reg(RESULT), 1)
        p.jump(HALT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p.save(root / "program.xsi", xsqt=True)
            compile_cpu(root / "cpu", "portable")

            cuda = batch_size == 1 and os.environ.get("XOS_TEST_CUDA") == "1"
            if cuda:
                (root / "predecoded.h").write_text(generate(p))
                compile_cuda(root, predecode=True)

            def run(values, engine="cpu"):
                return subprocess.run(
                    [root / engine, root, "ids", "1", "auto"],
                    input=",".join(map(str, values)),
                    text=True,
                    capture_output=True,
                    env=dict(os.environ, OMP_NUM_THREADS="3"),
                    check=False,
                    timeout=15,
                )

            # Place each square in a separate worker, keeping every part in int32.
            for total in (2535107565, 1 << 32, 1 << 28):
                remaining = total << 21
                values = [0] * H
                for j in range(0, H, 16):
                    if not remaining:
                        break
                    values[j] = -min(1 << 25, math.isqrt(remaining))
                    remaining -= values[j] ** 2
                self.assertEqual(remaining, 0)
                result = run(values)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(int(result.stdout.split()[0]), expected(total))
            for z in [1 << 25, 1 << 27, C - 1, 1 - C]:
                values = [z] * H
                for engine in ("cpu", "gpu") if cuda else ("cpu",):
                    result = run(values, engine)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        int(result.stdout.split()[0]), expected(H * z * z >> 21)
                    )
            for engine in ("cpu", "gpu") if cuda else ("cpu",):
                for z in (C, -C):
                    self.assertEqual(run([z] + [0] * (H - 1), engine).returncode, 3)
