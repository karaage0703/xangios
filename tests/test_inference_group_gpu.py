"""Check eight linked projection workers with ordinary and compressed lookups."""

import os
import subprocess
import sys
import unittest
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference.core import Graph, checked_kernels, read, write
from tools.inference.fusion import INIT
from tools.inference.lower import Linker
from tools.inference.ports import HALT, RESULT, Assembler, Reg

N = 65536
ROWS = 128
WIDTH = 1024
GROUP = 8


def build(change, ahead=False, *, compact=False, initial=(), workers=GROUP, rows=ROWS):
    code = checked_kernels()
    p = Assembler(code)
    inputs = GROUP * WIDTH
    outputs = GROUP * rows
    table = inputs + outputs * 2
    ram = p.ram(0, table + inputs * 256)
    output = p.ram(0, outputs * 2)
    p.ram(0, 4)
    data = p.bank(2, rows * WIDTH)
    if ahead:
        # Give the next medium at least 1 MiB, and leave room in the
        # circular copy buffer. Its contents differ from the active rows.
        following = p.bank(2, 524288, offset=2 * rows * WIDTH)
        p.bank(2, 2097152)
    lut = array("i", (x >> 8 for x in range(N))) + array(
        "i", (x & 255 for x in range(N))
    )
    if compact:
        # Exactly 4095 valid digit pairs plus the trap code.
        for i in range(N):
            lut[i], lut[N + i] = divmod(i % 4095, 256)
        lut[N - 1] = 256
    for j, value in enumerate(initial):
        p.write(ram, j, value)
    link = Linker(p, Graph({}, code), [ram, None, data], lut.tobytes())

    def start():
        run, done = p.label(), p.label()
        p.launch(run)
        p.jump(done)
        p.mark(run)
        return done

    done = start()
    link.rows(
        "digits",
        inputs,
        128,
        [read(0, 0)],
        [write(2, table + 127, 256, -1), write(3, table + 128, 256, 1)],
        INIT,
        True,
        -1,
    )
    p.jump(HALT)
    p.mark(done)
    if change:
        p.write(ram, table, 13)
    done = start()
    scratch = p.cursor
    for k in range(workers):
        p.cursor = scratch
        at = table + k * WIDTH * 256
        base = inputs + k * rows
        link.rows(
            "fold",
            rows,
            WIDTH,
            [
                read(0, 0, WIDTH, 1, port=2),
                read(1, 0, 0, port=1, index=0, count=N),
                read(2, N, 0, port=1, index=0, count=N),
                read(3, at, 0, 256, index=1, count=256),
                read(4, at, 0, 256, index=2, count=256),
            ],
            [write(5, base), write(6, base + outputs)],
            INIT,
            False,
            -1,
        )
        if k + 1 < workers:
            p.jump(len(p.blocks) + 1)
    p.jump(HALT)
    p.mark(done)
    if ahead:
        done = start()
        link.ports.append(following)
        link.rows(
            "fold",
            rows,
            WIDTH,
            [
                read(0, 0, WIDTH, 1, port=3),
                read(1, 0, 0, port=1, index=0, count=N),
                read(2, N, 0, port=1, index=0, count=N),
                read(3, table, 0, 256, index=1, count=256),
                read(4, table, 0, 256, index=2, count=256),
            ],
            [write(5, inputs), write(6, inputs + outputs)],
            INIT,
            False,
            -1,
        )
        p.jump(HALT)
        p.mark(done)
    i, j, v = p.var(), p.var(), p.var()
    p.set(i, 0)
    loop = p.label()
    p.mark(loop)
    p.add(j, inputs, i)
    p.read(v, ram, j)
    p.write(output, i, v)
    p.add(i, i, 1)
    p.le(i, outputs * 2 - 1, loop)
    p.set(Reg(RESULT), 2 * outputs)
    p.jump(HALT)
    return p


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class GroupScan(unittest.TestCase):
    def test_values(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")
            matrix = array("H", ((i * 19 + 7) % 65536 for i in range(ROWS * WIDTH)))
            matrix[:4] = array("H", [128] * 4)
            (root / "source-0").write_bytes(matrix.tobytes())
            inputs = [i % 211 - 100 for i in range(WIDTH * GROUP)]
            large = (1 << 24) - 1
            examples = [
                (False, inputs, 0, 0),
                (True, inputs, 0, 1),
                (False, [large, -large, *inputs[2:]], 0, 1),
                # The final sum would fit after cancellation. The second
                # subtraction must still trap, with no output words.
                (False, [large, large, -large, -large, *inputs[4:]], 3, 1),
            ]

            def execute(name, values):
                return subprocess.run(
                    [root / name, root, "ids", "0", "auto"],
                    input=",".join(map(str, values)),
                    text=True,
                    capture_output=True,
                    timeout=20,
                    check=False,
                    env=dict(
                        os.environ, OMP_NUM_THREADS="4", TRACE="1", XOS_GPU_LANES="128"
                    ),
                )

            gpu = os.getenv("XOS_TEST_CUDA") == "1"
            if gpu:
                (root / "predecoded.h").write_text(generate(build(False)))
                compile_cuda(root, predecode=True)
            for change, values, status, retries in examples:
                build(change).save(root / "program.xsi", [0], xsqt=True)
                answer = execute("cpu", values)
                self.assertEqual(answer.returncode, status, answer.stderr[-240:])
                if status == 0:
                    self.assertEqual(len(answer.stdout.split()), GROUP * ROWS * 2 + 1)
                else:
                    self.assertFalse(answer.stdout)
                if gpu:
                    fast = execute("gpu", values)
                    self.assertEqual(fast.returncode, status, fast.stderr)
                    self.assertEqual(fast.stdout, answer.stdout)
                    self.assertIn(f"1 groups, {retries} retries", fast.stderr)

            if gpu:
                second = array("H", [0x7E8F]) * (2097152 - len(matrix))
                (root / "source-0").write_bytes((matrix + second).tobytes())
                build(False, True).save(root / "program.xsi", [0], xsqt=True)
                reference = execute("cpu", inputs)
                fast = execute("gpu", inputs)
                self.assertEqual(reference.returncode, 0)
                self.assertEqual(fast.returncode, 0, fast.stderr)
                self.assertEqual(fast.stdout, reference.stdout)
                self.assertIn("1 read-ahead copies, 1 hits", fast.stderr)
