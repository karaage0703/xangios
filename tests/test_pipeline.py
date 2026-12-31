"""Compare the expanded SUBLEQ paths with the ordinary checked steps on any CPU."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from struct import iter_unpack

from tools.host.inference.predecode import PIPELINE, emit_pair
from tools.host.inference.unroll import carry_run, generate_slots
from tools.inference.kernels import kernels
from tools.inference.ports import Assembler


class Pipeline(unittest.TestCase):
    def test_carry_sequence(self):
        ops = list(iter_unpack("<3H", kernels()["mul16"][4:]))
        start, end, count = carry_run(ops)
        self.assertEqual((end - start, count), (35 * 29, 29))
        step = [(a, b, t - start) for a, b, t in ops[start : start + 35]]
        for j, (a, b, t) in enumerate(step):
            altered = step.copy()
            altered[j] = (a, b, t + 1)
            self.assertIsNone(carry_run(altered))

    def test_prefix_and_tape(self):
        root = Path(__file__).resolve().parents[1]
        plain = emit_pair(0, PIPELINE).replace('#include "pipeline.cuh"', "")
        fast = emit_pair(1, PIPELINE)
        self.assertIn('#include "pipeline.cuh"', fast)
        programs = kernels()
        slots = {k: programs[k] for k in ("squares20", "mul16")}
        code = "\n".join(generate_slots(Assembler(slots)))
        device = code.replace("straight_", "gpu_straight_").replace(
            "int unrolled(", "int gpu_unrolled("
        )
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "compare.h").write_text(
                f"{code}\n#define __CUDACC__\n{device}\n{plain}\n{fast}"
            )
            exe = tmp / "pair"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-O2",
                    "-I",
                    root / "tools/host/inference",
                    "-I",
                    tmp,
                    Path(__file__).with_suffix(".cpp"),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True, timeout=20)
