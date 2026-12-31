"""Check an installed, three-column program with and without predecoding."""

import os
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path

from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference.core import Graph, read, write
from tools.inference.kernels import kernels
from tools.inference.lower import Linker
from tools.inference.ports import HALT, REG, REQUEST, RESULT, SCORE, Assembler, Reg, src

WIDTH = 3
TABLE = 8
N = 65536


def build():
    code = kernels()
    p = Assembler({"move": code["move"]})
    ram = p.ram(0, TABLE + WIDTH * 256)
    output = p.ram(0, 2)
    p.ram(0, 4)  # CLI model name
    # Input IDs occupy ram[0:3]. Each column has a different signed lookup.
    for column, values in enumerate(
        ({0: 7, 255: -5}, {255: -11, 0: 13}, {1: 17, 2: -19})
    ):
        for digit, value in values.items():
            p.write(ram, TABLE + column * 256 + digit, value)

    hi = array("i", (x >> 8 for x in range(N)))
    lo = array("i", (x & 255 for x in range(N)))
    hi[65534] = 256  # The invalid high digit must cause a RAM fault.
    linker = Linker(p, Graph({}, p.programs), [ram], (hi + lo).tobytes())
    p.emit("move", [src(5, Reg(REQUEST)), src(6, -3), src(22, 1)], base=0)
    linker.stream(
        0,
        WIDTH,
        [
            read(0, 0, WIDTH, 1),
            read(1, 0, 0, port=1, index=0, count=N),
            read(2, N, 0, port=1, index=0, count=N),
            read(3, TABLE, 0, 256, index=1, count=256),
            read(4, TABLE, 0, 256, index=2, count=256),
        ],
    )
    # Expose both accumulators and the remaining loop count.
    p.emit(
        "move",
        [src(RESULT, 2)],
        [(5, output, ~0), (6, output, ~1), (SCORE, REG, 7)],
        base=0,
    )
    p.jump(HALT)
    return p


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Predecode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = build()
        self.steps = len(self.p.blocks) + 2 * (WIDTH - 1)
        self.image = self.root / "program.xsi"
        source = generate(self.p)
        self.assertTrue(source)
        (self.root / "predecoded.h").write_text(source)
        compile_cpu(
            self.root / "fast", "portable", ["-DXOS_PREDECODE", "-iquote", self.root]
        )
        compile_cpu(self.root / "slow", "portable")

    def compare(self, ids="255,65280,258", seed=2, limit=None, *, matched=1):
        def run(name):
            result = subprocess.run(
                [self.root / name, self.root, "ids", str(seed), "auto"],
                input=ids,
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
                env={
                    "XOS_WATCHDOG": str(limit or self.steps),
                    "OMP_NUM_THREADS": "1",
                    "TRACE": "1",
                },
            )
            trace, _, errors = result.stderr.partition("\n")
            count = matched if name == "fast" else 0
            self.assertEqual(trace, f"{count} predecoded pairs")
            return result.returncode, result.stdout, errors

        slow = run("slow")
        self.assertEqual(run("fast"), slow)
        return slow

    def test_loop(self):
        for xsqt in [True, False]:
            self.p.save(self.image, xsqt=xsqt)
            self.assertEqual(self.compare(), (0, "-11 8 0\n", ""))
            self.assertEqual(self.compare("65280,255,513"), (0, "13 -16 0\n", ""))
            rejected = (3, "", "program rejected\n")
            for ids in ("255,-1,258", "255,65536,258", "255,65280,65534"):
                self.assertEqual(self.compare(ids), rejected)
            self.assertEqual(self.compare(seed=-(1 << 31)), rejected)
            self.assertEqual(self.compare("65280,255,513", (1 << 31) - 1), rejected)
            for n in range(self.steps - 7, self.steps):
                self.assertEqual(
                    self.compare(limit=n), (4, "", "watchdog limit exceeded\n")
                )
            self.assertEqual(
                self.compare("255,65280,65534", limit=self.steps - 3)[0], 4
            )

    def test_serial_loops(self):
        # Continue after the three-column stream using an indexed read,
        # a guarded jump, an expanded long program and a RAM write.
        p = self.p
        p.blocks.pop()  # HALT
        p.programs.update(kernels())
        remaining = p.var()
        p.emit(
            "move",
            [
                src(18, -(1 << 29)),
                src(20, 1 << 29),
                src(21, -1),
                src(22, 1),
                src(23, 0),
            ],
            base=0,
        )
        for _ in range(8):
            p.set(remaining, 12)
            loop = p.label()
            p.mark(loop)
            p.read(Reg(0), 1, 0)
            p.require(Reg(0), 1000)
            p.emit("mul16", [src(1, -65536)], base=0)
            p.write(1, 0, Reg(9))
            p.sub(remaining, remaining, 1)
            p.le(1, remaining, loop)
        p.jump(HALT)
        p.save(self.image, xsqt=True)
        source = generate(p)
        self.assertTrue("#define XOS_LOOP_FIRST" in source)
        (self.root / "predecoded.h").write_text(source)
        compile_cpu(
            self.root / "fast", "portable", ["-DXOS_PREDECODE", "-iquote", self.root]
        )
        budget = self.steps + 1 + 8 * (1 + 12 * 6)
        self.assertEqual(self.compare(limit=budget), (0, "-11 8 0\n", ""))
        for left in (1, 19, 20, 21, 139, budget - self.steps - 1):
            self.assertEqual(self.compare(limit=budget - left)[0], 4)
        # Change a runtime literal, then restore it and rewire the input
        # of the last loop. The new wiring must not reuse a stale decoder.
        last = loop.target
        operand = p.blocks[last + 3][4]
        operand[0] = src(1, 0)
        p.save(self.image, xsqt=True)
        self.assertEqual(self.compare(limit=budget), (0, "0 8 0\n", ""))
        operand[0] = src(1, -65536)
        p.blocks[last][4][0] = (24, 1, ~1)
        p.save(self.image, xsqt=True)
        self.assertEqual(self.compare(limit=budget), (0, "-8 8 0\n", ""))

    def test_image_changes(self):
        # A valid but different instruction or pin must not reuse the decoder.
        raw = self.p.programs["fold_loop"]
        self.p.programs["fold_loop"] = raw[:4] + b"\x04\x00" + raw[6:]
        self.p.save(self.image, xsqt=True)
        self.assertEqual(self.compare(matched=0), (0, "13 8 0\n", ""))
        self.p.programs["fold_loop"] = raw
        block = next(b for b in self.p.blocks if b[0] == "fold_loop")
        block[4][0] = (3, 0, 29)
        self.p.save(self.image, xsqt=True)
        self.assertEqual(self.compare(matched=0), (0, "13 8 0\n", ""))

    def test_columns(self):
        # Unequal lane loads, a real 16-bit media bank and signed reductions.
        for rows in (131, 160):
            with self.subTest(rows=rows):
                self.columns(rows)

    def columns(self, rows):
        width = 1024
        graph = Graph({}, kernels())
        p = Assembler(kernels())
        table = 2 * rows
        ram = p.ram(0, table + width * 256)
        out = p.ram(0, 2 * rows)
        p.ram(0, 4)
        medium = p.bank(2, rows * width)
        for i in range(width):
            p.write(ram, table + 256 * i + 1, i + 1)
            p.write(ram, table + 256 * i + 2, -i - 1)
        data = array(
            "H",
            (
                0x0104 if (row + i * i) % 11 < 4 else 0x0203
                for row in range(rows)
                for i in range(width)
            ),
        )
        (self.root / "source-0").write_bytes(data.tobytes())
        expected = [
            sum(
                (i + 1) * (-1 if data[row * width + i] == 0x0104 else 1)
                for i in range(width)
            )
            for row in range(rows)
        ]
        # The low ROM is deliberately not the low byte of the medium.
        lut = array("i", (v >> 8 for v in range(N))) + array(
            "i", ((v - 2) & 255 for v in range(N))
        )
        link = Linker(p, graph, [ram, None, medium], lut.tobytes())
        start, done = p.label(), p.label()
        p.launch(start)
        p.jump(done)
        p.mark(start)

        def projection():
            link.rows(
                "fold",
                rows,
                width,
                [
                    read(0, 0, width, 1, port=2),
                    read(1, 0, 0, port=1, index=0, count=N),
                    read(2, N, 0, port=1, index=0, count=N),
                    read(3, table, 0, 256, index=1, count=256),
                    read(4, table, 0, 256, index=2, count=256),
                ],
                [write(5, 0), write(6, rows)],
                [0] * 22 + [1, 0],
                False,
                -1,
            )

        projection()
        p.jump(HALT)
        p.mark(done)
        # Only the immutable 16-bit bank may be reused. Change the first
        # column of the writable table before dispatching the same worker.
        p.read(Reg(0), ram, 0)
        p.require(expected[0], Reg(0))
        p.require(Reg(0), expected[0])
        p.write(ram, table + 1, 42)
        p.write(ram, table + 2, -42)
        p.launch(start)
        for i in range(rows):
            expected[i] += -41 if data[i * width] == 0x0104 else 41
        if rows % 32 == 0:
            # The third launch reuses the transposed medium only. Then
            # a different PC needs the original data at the same port.
            p.read(Reg(0), ram, 0)
            p.require(expected[0], Reg(0))
            p.require(Reg(0), expected[0])
            p.write(ram, table + 1, 56)
            p.write(ram, table + 2, -56)
            p.launch(start)
            for i in range(rows):
                expected[i] += -14 if data[i * width] == 0x0104 else 14
                p.read(Reg(0), ram, i)
                p.require(expected[i], Reg(0))
                p.require(Reg(0), expected[i])
            other, finish = p.label(), p.label()
            p.launch(other)
            p.jump(finish)
            p.mark(other)
            projection()
            p.jump(HALT)
            p.mark(finish)
        for i in range(2 * rows):
            p.read(Reg(0), ram, i)
            p.write(out, i, Reg(0))
        # The projection results have been saved. Refill the live table
        # using the real digit loop and check both sides of each row.
        values = (16777215, -16777215, 1)
        p.write(ram, 0, values[0])
        p.write(ram, 1, values[1])
        p.write(ram, 2, Reg(REQUEST))
        start, done = p.label(), p.label()
        p.launch(start)
        p.jump(done)
        p.mark(start)
        link.rows(
            "digits",
            len(values),
            128,
            [read(0, 0)],
            [write(2, table + 127, 256, -1), write(3, table + 128, 256, 1)],
            [0] * 18 + [-(1 << 29), 0, 1 << 29, -1, 1, 0],
            True,
            -1,
        )
        p.jump(HALT)
        p.mark(done)
        for i, x in enumerate(values):
            for j in range(256):
                p.read(Reg(0), ram, table + i * 256 + j)
                p.require(x * (128 - j), Reg(0))
                p.require(Reg(0), x * (128 - j))
        p.emit("move", [src(RESULT, 2 * rows)], base=0)
        p.jump(HALT)
        p.save(self.image, [0], xsqt=True)
        source = generate(p)
        self.assertTrue(source)
        (self.root / "predecoded.h").write_text(source)
        compile_cpu(
            self.root / "media", "portable", ["-DXOS_PREDECODE", "-iquote", self.root]
        )
        # Exercise row decoding, overflow, cancellation and code mutations
        # even when CI has no CUDA toolkit or GPU.
        driver = self.root / "driver.o"
        root = Path(__file__).resolve().parents[1]
        subprocess.run(
            [
                "cc",
                "-O2",
                "-DXOS_GPU",
                "-c",
                root / "tools/host/inference/machine.c",
                "-o",
                driver,
            ],
            check=True,
        )
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                "-O2",
                driver,
                root / "tests/test_rows.cpp",
                "-o",
                self.root / "rows",
            ],
            check=True,
        )
        binaries = ["media", "slow", "rows"]
        if os.getenv("XOS_TEST_CUDA") == "1":
            compile_cuda(self.root, predecode=True)
            binaries.append("gpu")
        for name in binaries:
            result = subprocess.run(
                [self.root / name, self.root, "ids", "1", "auto"],
                input="0",
                text=True,
                capture_output=True,
                check=False,
                timeout=15,
                env={
                    **os.environ,
                    "OMP_NUM_THREADS": "4",
                    "XOS_GPU_LANES": "127",
                    "TRACE": "1",
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            if name == "gpu":
                tiled = 2 if rows % 32 == 0 else 0
                count = tiled + 2
                self.assertIn(
                    f"CUDA: {count + 1} SUBLEQ dispatches, 127 lanes", result.stderr
                )
                self.assertIn("CUDA: 1 digit loops", result.stderr)
                self.assertIn(f"CUDA: {count} predecoded row loops", result.stderr)
                self.assertIn(f"CUDA: {tiled} tiled row loops", result.stderr)
                words = rows * width * (count // 2)
                self.assertIn(
                    f"{words} medium words copied, {words} reused", result.stderr
                )
                self.assertIn(f"{count // 2} predecoded pairs", result.stderr)
            self.assertEqual(
                list(map(int, result.stdout.split())),
                expected + [-v for v in expected] + [0],
            )
