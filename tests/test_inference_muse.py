"""Offline tests of the checked-in programs. No model files required."""

import hashlib
import json
import math
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from functools import cache
from pathlib import Path
from unittest.mock import patch

from tools.host.inference import fixture, longcheck
from tools.host.inference import run as cli
from tools.inference.core import HERE, PC, POS, SCORE_OUT, C, check_shape, read, write
from tools.inference.fixed import bf
from tools.inference.kernels import kernels
from tools.inference.models import load_model
from tools.inference.models.muse import (
    FULL_STRIDE,
    LOCAL_STRIDE,
    WINDOW,
    WORDS,
    compile_graph,
    constants,
    ram_words,
)
from tools.inference.models.muse import MuseGraph as Graph


@cache
def ops(name):
    data = (HERE / f"{name}.bin").read_bytes()
    (n,) = struct.unpack_from("<I", data)
    if len(data) != 4 + 6 * n:
        raise ValueError(name)
    return list(struct.iter_unpack("<3H", data[4:]))


def run(name, fields, regs=None):
    code = ops(name)
    if regs is None:
        regs = [0] * 24
        regs[18:23] = [-C, 0, C, -1, 1]
    for cell, value in fields.items():
        regs[cell] = value
    pc = 0
    while pc < len(code):
        a, b, j = code[pc]
        if not pc < j <= len(code):
            raise ValueError("branch")
        regs[b] -= regs[a]
        if not -(1 << 31) <= regs[b] < (1 << 31):
            raise OverflowError((name, pc))
        pc = j if regs[b] <= 0 else pc + 1
    return regs


def rnd(n, k):
    return (-1 if n < 0 else 1) * ((abs(n) + (1 << (k - 1))) >> k)


class Programs(unittest.TestCase):
    def test_rebuild(self):
        graphs, blobs = compile_graph()
        self.assertEqual(
            {p.stem: p.read_bytes() for p in HERE.glob("*.bin")}, kernels()
        )
        # Pinned schedules for 1+1, 2+1 and 1+3 with shared lookup tables.
        expected = {
            "wires": "8d1e6c2881921a7892835987542172c931886f6b8518e91da0ceb7a1a527accb",
            "pair": "3929f6e322b5caef79f5bd1dac6d27a37cfe39abb8a0c831cae3cbd5a8c6dc3e",
            "generate": "e938199524e0ca90ff3fa1d4ea75b20835e31ecc38883f2c2f21ce51e9e19c3f",
        }
        for name, digest in expected.items():
            self.assertEqual(hashlib.sha256(blobs[name]).hexdigest(), digest)
        for g in graphs.values():
            self.assertEqual(sum(k == "lm_head.weight" for k, _ in g.tensors), 1)
            for layer in range(52):
                self.assertEqual(
                    sum(
                        k == f"model.language_model.layers.{layer}.mlp.down_proj.weight"
                        for k, _ in g.tensors
                    ),
                    1,
                )

    def test_lengths(self):
        offsets, _ = constants()
        code = kernels()
        g = Graph(offsets, code).build(1, 16384)
        self.assertLessEqual(len(g.stages), 65536)
        for shape in [(0, 1), (1, 0), (1, 1 << 31)]:
            with self.assertRaises(ValueError):
                Graph(offsets, code).build(*shape)

    def test_long_images(self):
        offsets, _ = constants()

        def build(a, b):
            return Graph(offsets, kernels()).build(a, b)

        short = build(9, 1)
        long = build(1210, 3200)
        maxlen = build(1, 1048576)
        self.assertEqual(len(short.wire()), len(build(1036, 393).wire()))
        self.assertEqual(len(long.wire()), len(maxlen.wire()))
        self.assertEqual(short.tensors, long.tensors)
        self.assertEqual(long.tensors, maxlen.tensors)
        self.assertEqual(len(long.stages) - len(short.stages), 79)
        self.assertEqual(
            maxlen.words,
            WORDS + 1048577 + WINDOW * LOCAL_STRIDE + 1048576 * FULL_STRIDE,
        )
        self.assertEqual(maxlen.result + maxlen.outputs, WORDS + 1048577)
        self.assertLess(SCORE_OUT, POS)
        self.assertLess(PC, 10000)
        self.assertEqual(struct.unpack_from("<Q", maxlen.wire(), 40)[0], maxlen.words)
        self.assertGreater(maxlen.words, 2**32)
        self.assertGreater(struct.unpack_from("<Q", maxlen.wire(), 48)[0], 2**38)
        self.assertEqual(ram_words(10001) - ram_words(10000), FULL_STRIDE + 1)
        for length in [3, WINDOW, WINDOW + 1, 100000, 1048576]:
            graph = build(1, length)
            banks = [graph.bank(layer) for layer in range(52)]
            self.assertEqual(len({b.base for b in banks}), 52)
            self.assertEqual(min(b.base for b in banks), WORDS + length + 1)
            self.assertEqual(
                max(b.base + (b.count - 1) * b.stride + 512 for b in banks), graph.words
            )

    def test_configurable_context(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch("tools.inference.models.muse.check_config"),
        ):
            snapshot = Path(d)
            for capacity in (4096, 32768, 1048576):
                (snapshot / "config.json").write_text(
                    json.dumps(
                        {
                            "model_type": "muse_glimmer",
                            "text_config": {"max_position_embeddings": capacity},
                        }
                    )
                )
                self.assertEqual(load_model(snapshot).context_limit("auto"), capacity)
                self.assertEqual(load_model(snapshot).context_limit("1024"), 1024)
                self.assertEqual(check_shape(1024, capacity - 1023, capacity), capacity)
                self.assertRaises(
                    ValueError, check_shape, 1024, capacity - 1022, capacity
                )
                for bad in (0, -1, "invalid", capacity + 1):
                    self.assertRaises(
                        ValueError, load_model(snapshot).context_limit, bad
                    )
            self.assertEqual(check_shape(1210, 32000, 65536), 33209)
            self.assertRaises(ValueError, check_shape, 1210, 32000, 32768)

    def test_slot_wrap(self):
        for slot in range(WINDOW):
            self.assertEqual(
                run("next_slot", {0: slot, 1: WINDOW})[0], (slot + 1) % WINDOW
            )
            for distance in [0, 1, slot, WINDOW - 1]:
                self.assertEqual(
                    run("history_slot", {0: slot, 1: distance, 3: 1 - WINDOW})[0],
                    (slot - distance) % WINDOW,
                )

    def test_control_boundaries(self):
        for pos in [0, 1, 8, 392, 1035, WINDOW - 1, WINDOW, 1048575]:
            for limit in (-1, 0, WINDOW - 1, 1048575):
                fields = {0: pos, 1: limit, 2: 91, 3: 37}
                self.assertEqual(run("branch", fields)[2], 91 if pos <= limit else 37)
                step = run("advance", fields)
                self.assertEqual(
                    (step[0], step[2]), (pos + 1, 91 if pos >= limit else 37)
                )
            origin = run("sum", {0: pos, 1: 1 - WINDOW})[1]
            first = run("maximum", {0: origin, 1: 0})[1]
            self.assertEqual(first, max(0, pos - WINDOW + 1))
            self.assertLess(pos - first, WINDOW)

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_replay_and_trip_limit(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cpu = root / "bus"
            subprocess.run(
                [
                    "cc",
                    "-std=gnu11",
                    "-O2",
                    "-fopenmp",
                    Path(cli.__file__).with_name("machine.c"),
                    "-o",
                    cpu,
                ],
                check=True,
            )
            longcheck.check(cpu, 9, 17)
            longcheck.check(cpu, 1, 393)
            longcheck.check(cpu, 393, 1)
            # Unexpected write index and a deliberate back edge both fail closed.
            code = kernels()

            def invoke(g):
                g.inputs = g.outputs = 1
                g.words = 10000
                g.tensor("test", 1)
                return fixture.invoke(cpu, g, "3", watchdog=10000)

            g = Graph({}, code)
            g.stage("move", 1, 1, [], [write(0, 1, selector=0, count=2)])
            result = invoke(g)
            self.assertEqual((result.returncode, result.stdout), (3, ""))
            g = Graph({}, code)
            g.label("repeat")
            g.choose(0, 10, "repeat")
            result = invoke(g)
            self.assertEqual((result.returncode, result.stdout), (4, ""))
            self.assertIn("limit exceeded", result.stderr)

    def test_bf16_digits(self):
        offsets, data = constants()
        rom = memoryview(data).cast("i")
        for bits in (13, 15):
            hi, lo = offsets["high", bits], offsets["low", bits]
            for word in range(65536):
                value = bf(word)
                q = round(value * 2**bits) if math.isfinite(value) else 32768
                if -32768 <= q < 32640:
                    self.assertEqual(
                        q, 256 * (rom[hi + word] - 128) + rom[lo + word] - 128
                    )
                else:
                    self.assertEqual(rom[hi + word], 256)

    def test_products(self):
        rng = random.Random(31)
        for k in (10, 15, 16, 18, 20, 21):
            for x, y in [
                (1, 1 << (k - 1)),
                (-1, 1 << (k - 1)),
                (0, C - 1),
                (1, C - 1),
                (-5, -8),
            ] + [
                (rng.randrange(-800000, 800000), rng.randrange(-800000, 800000))
                for _ in range(50)
            ]:
                self.assertEqual(run(f"mul{k}", {0: x, 1: y})[9], rnd(x * y, k))
        for k in (16, 20, 21):
            r = None
            total = 0
            for x in [0, -8, 20883, -523417, 1246218, 493913]:
                r = run(f"squares{k}", {0: x}, r)
                total += x * x
                self.assertEqual(C * r[9] + r[10], total << (29 - k))

    def test_limb_regression(self):
        # The readout for "Hello" crossed two high bits of a low partial sum.
        for low in [0, 127, 128, 255, C - 1, C, 2 * C, 3 * C, (1 << 31) - 1]:
            for sign in [1, -1]:
                self.assertEqual(
                    run("combine", {0: -1001, 1: sign * low})[3],
                    rnd(-1001 + rnd(sign * low, 8), 2),
                )
        with self.assertRaises(OverflowError):
            run("fold", {3: -1, 5: (1 << 31) - 1})

    def test_indices(self):
        fields = {3 + i: -(4096 << (4 * i)) for i in range(5)}
        fields.update({11 + i: 4096 * i for i in range(6)})
        for x in [0, 1, (1 << 31) - 1] + [
            (4096 << (4 * i)) + j for i in range(5) for j in (-1, 0, 1)
        ]:
            i = 0
            while x >> (4 * i) >= 4096:
                i += 1
            self.assertEqual(
                run("index", {0: x, **fields})[9], i * 4096 + (x >> (4 * i))
            )
        for x in [0, 63, 64, 1 << 22, (1 << 31) - 1]:
            for y in [x, -x]:
                self.assertEqual(
                    run("logistic", {0: y, 3: 32768, 4: 65536})[2],
                    max(0, min(65536, 32768 + rnd(y, 7))),
                )

    def test_first_max(self):
        r = None
        for score in [-48, -10, 23, 23, 0, 12]:
            r = run("argmax", {0: score, **({2: -C} if r is None else {})}, r)
        self.assertEqual(r[2:5], [23, 6, 2])

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_bus(self):
        # Feed a synthetic BF16 matrix through the real indexed reads and
        # two-limb accumulator. Check that an invalid lookup cannot emit a result.
        offsets, rom = constants()
        programs = kernels()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cpu = root / "cpu"
            subprocess.run(
                [
                    "cc",
                    "-std=gnu11",
                    "-O2",
                    "-fopenmp",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    Path(cli.__file__).with_name("machine.c"),
                    "-o",
                    cpu,
                ],
                check=True,
            )
            graph = Graph(offsets, programs)
            graph.inputs, graph.outputs, graph.words = 2, 1, 6100000
            graph.linear("fixture", 0, 100, 128, 2)
            graph.stage("move", 1, 1, [read(0, 100)], [write(0, 0)])
            graph.stage("move", 1, 1, [read(0, 101)], [write(0, 1)])
            weights = root / "weights"

            def execute(ids):
                return fixture.invoke(
                    cpu, graph, ids, rom=rom, weights=weights.read_bytes(), lanes=2
                )

            weights.write_bytes(struct.pack("<4H", 0x3E80, 0xBE00, 0x3D80, 0xBB80) * 64)
            result = execute("128,-256")
            self.assertEqual((result.returncode, result.stdout), (0, "2048 288\n"))
            for ids in ["128", "128,3,2", "128,xyz", "2147483647,1"]:
                result = execute(ids)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
            weights.write_bytes(struct.pack("<H", 0x7FC0) * 256)
            result = execute("0,0")
            self.assertEqual((result.returncode, result.stdout), (3, ""))
