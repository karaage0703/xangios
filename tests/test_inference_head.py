"""Compare a packed final projection with sequential selection on CPU."""

import os
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path
from unittest.mock import patch

from tests.test_inference_image import tiny_bpe
from tools.host.inference.pack import compile_cpu
from tools.inference import split
from tools.inference.boot import boot, select_model
from tools.inference.cache import CacheLayout
from tools.inference.core import SLOT, Graph, checked_kernels, read, write
from tools.inference.ports import Assembler


class HeadGraph(Graph):
    supports_draft = scalar_digits = True
    cache = CacheLayout((True,), 39, 1)
    vocab = 262
    prefill_state = (32, 2)
    high, low, table, scratch = 400, 700, 1000, 1600

    def position(self):
        self.stage(
            "move",
            2,
            1,
            [read(17, SLOT, 0), read(0, 0, 0, port=1, index=17, count=39)],
            [write(0, 32)],
        )
        self.prefill_ends = [len(self.stages)]

    def project(self):
        norm = len(self.stages)
        self.stage("sum", 2, 1, [read(0, 32)], [write(1, 34)], {1: 1})
        self.draft_head = (norm, len(self.stages), 34, 64, 13)
        self.linear("head", 34, 64, self.vocab, 2, 13)
        self.select(64)


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class HeadTest(unittest.TestCase):
    def test_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")
            code = checked_kernels()
            p = Assembler(code, 256)
            p.ram(1, 0)
            p.ram(1, 0)
            p.ram(0, 128)
            choices = [(f"d{n}", p.label()) for n in (1, 7, 8, 16)]
            select_model(p, choices)
            # Output 'a' except for 'b' at slot 10. Scores vary by position.
            rom = array("i", [-12 if i == 10 else i for i in range(39)])
            rom.extend([128] * 131072)
            rom[40], rom[41] = 132, 124
            weights = array("H", [0] * (262 * 2))
            weights[194], weights[196] = 1, 2
            (root / "source-0").write_bytes(weights.tobytes())
            classes = bytearray([split.LOW]) * 0x110000
            with patch.object(split, "_classes", return_value=classes):
                for name, label in choices:
                    p.mark(label)
                    g = HeadGraph({("high", 13): 39, ("low", 13): 65575}, code)
                    g.build(1, 64)
                    ports = [p.ram(0, g.words), p.table(rom), p.bank(2, len(weights))]
                    before = len(p.blocks)
                    size = int(name[1:])
                    boot(
                        p,
                        g,
                        262,
                        ports,
                        rom.tobytes(),
                        tiny_bpe(),
                        text_stop=98,
                        batch_size=16,
                        draft_batch=size,
                    )
                    streams = sum(b[0] == "scalar_pair" for b in p.blocks[before:])
                    self.assertEqual(streams, 17 if size >= 8 else 1)
            p.save(root / "program.xsi", range(1), xsqt=True)

            def run(name, mode, count, raw):
                return subprocess.check_output(
                    [cpu, root, mode, str(count), "64", name],
                    input=raw,
                    timeout=10,
                    env=dict(
                        os.environ, OMP_NUM_THREADS="4", OMP_WAIT_POLICY="PASSIVE"
                    ),
                )

            for prompt, count in (
                (1, 12),
                (1, 13),
                (1, 20),
                (1, 21),
                (6, 30),
                (12, 21),
                (12, 40),
                (27, 22),
                (40, 19),
            ):
                raw = b",".join([b"97"] * prompt)
                expected = run("d1", "ids", count, raw)
                self.assertEqual(len(expected.split()), count + 1)
                for name, _ in choices[1:]:
                    with self.subTest(name=name, prompt=prompt, count=count):
                        self.assertEqual(run(name, "ids", count, raw), expected)
            for name, _ in choices:
                self.assertEqual(run(name, "text", 32, b"a"), b"a" * 10)
