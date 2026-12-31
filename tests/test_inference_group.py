"""Compare one-position and multi-position execution across a ring wrap."""

import os
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path

from tools.host.inference.pack import compile_cpu, install
from tools.inference.boot import boot
from tools.inference.cache import CacheLayout
from tools.inference.core import POS, SLOT, Graph, checked_kernels, read, write
from tools.inference.ports import Assembler

H, F = 8, 16
STATE, X, Y, G, U, W, S = range(64, 64 + 7 * 32, 32)


class GraphTest(Graph):
    cache = CacheLayout((True,), 5, 1)
    scratch = 6000
    table = 512
    high = 352
    low = 384
    prefill_state = (STATE, H)
    vector_width = F

    def position(self):
        self.vector_regions = {}
        self.stage(
            "move",
            H,
            1,
            [read(17, POS, 0), read(0, self.tokens, 0, index=17, count=self.length)],
            [write(0, STATE)],
        )
        self.prefill_ends = [len(self.stages)]
        self.stage("sum", H, 1, [read(0, STATE), read(1, SLOT, 0)], [write(1, X)])
        i = len(self.stages)
        self.vector_regions[i] = (X, Y, i, [X, G, U, W, S, None, self.high, self.low])
        self.linear("test1", X, G, F, H)
        self.linear_from_digits("test2", U, F, H)
        self.unary("logistic", G, S, F, 2, {3: 32768, 4: 65536})
        self.stage(
            "move",
            F,
            1,
            [read(1, S), read(0, self.rom["sigmoid"], 0, port=1, index=1, count=65537)],
            [write(0, S)],
        )
        self.mul(G, S, W, F, 21)
        self.mul(W, U, W, F, 18)
        self.linear("test3", W, Y, H, F)
        self.stage("sum", H, 1, [read(0, Y), read(1, STATE)], [write(1, STATE)])
        self.finish()
        self.prefill_ends.append(len(self.stages))

    def finish(self):
        self.stage("sum", 1, H, [read(0, STATE, 0, 1)], [write(1, 32)])
        self.stage("sum", 1, 1, [read(0, 32), read(1, 33)], [write(1, 33)])

    def project(self):
        self.stage(
            "move",
            1,
            1,
            [read(0, 33)],
            [
                write(0, self.tokens + 1, selector=POS, count=self.length),
                write(0, self.score),
            ],
        )


class DraftGraph(GraphTest):
    cache = CacheLayout((True,), 34, 1)
    supports_draft = True
    vocab = 2

    def finish(self):
        # Preserve only STATE across the last boundary.
        pass

    def project(self):
        self.stage("sum", 1, H, [read(0, STATE, 0, 1)], [write(1, 32)])
        self.select(32)


def main(graph_type=GraphTest, requested=1):
    code = checked_kernels()
    size = 65536
    offsets = {("high", 15): 0, ("low", 15): size, "sigmoid": size * 2}
    rom = array("i", (130 + j % 4 for j in range(size)))
    rom.extend((j * 13) % 256 for j in range(size))
    rom.extend(j for j in range(size + 1))
    image = rom.tobytes()
    refs = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cpu = root / "cpu"
        compile_cpu(cpu, "portable")
        for count, scalar in (
            (1, False),
            (8, False),
            (9, False),
            (16, False),
            (16, True),
            (32, True),
        ):
            p = Assembler(code, 128)
            p.ram(1, 0)
            p.ram(1, 0)
            p.ram(0, 128)
            if requested > 1 and (count, scalar) not in ((1, False), (16, True)):
                continue
            g = graph_type(offsets, code).build(1, 96)
            g.scalar_digits = scalar
            ports = [p.ram(0, g.words), p.bank(1, len(rom), image)]
            for j, (_, s) in enumerate(g.tensors):
                ports.append(p.bank(2, s[0] * s[1], file=j))
                (root / f"source-{j}").write_bytes(
                    array(
                        "H", ((i * 19 + j * 67) % 65536 for i in range(s[0] * s[1]))
                    ).tobytes()
                )
            boot(
                p,
                g,
                100000000,
                ports,
                image,
                batch_size=count,
                draft_batch=count if requested > 1 else 1,
            )
            assert ("scalar_pair" in p.programs) == scalar
            assert ("fold_loop" in p.programs) != scalar
            if count > 1:
                assert count < 8 or len(p.banks) > 10
            p.save(root / "program.xsi", range(3), xsqt=True)
            prompts = (
                1,
                2,
                3,
                4,
                5,
                6,
                7,
                8,
                9,
                15,
                16,
                17,
                24,
                29,
                31,
                32,
                33,
                35,
                36,
                40,
                65,
            )
            for n in prompts if requested == 1 else (1, 17, 33):
                for lanes in (1, 7):
                    res = subprocess.run(
                        [cpu, root, "ids", str(requested), "96"],
                        input=",".join(str(8100 + i * 13) for i in range(n)),
                        text=True,
                        capture_output=True,
                        check=False,
                        timeout=10,
                        env=dict(
                            os.environ,
                            OMP_NUM_THREADS=str(lanes),
                            OMP_DYNAMIC="FALSE",
                            OMP_WAIT_POLICY="PASSIVE",
                        ),
                    )
                    assert res.returncode == 0, (count, n, lanes, res.stderr)
                    assert res.stdout == refs.setdefault(n, res.stdout), (
                        count,
                        n,
                        lanes,
                        res.stdout,
                        refs[n],
                    )
                    if requested == 1:
                        assert int(res.stdout.split()[0]) > H * 8100 * n
                    else:
                        assert len(res.stdout.split()) == requested + 1


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Groups(unittest.TestCase):
    def test_compact_requires_spark_cuda_text(self):
        for override in (
            {"spark": False},
            {"cuda": False},
            {"text": False},
            {"predecode": False},
            {"batch_size": 15},
        ):
            opts = {
                "spark": True,
                "cuda": True,
                "batch_size": 16,
                "compact_prefill": True,
            }
            with (
                self.subTest(override=override),
                self.assertRaisesRegex(ValueError, "compact-prefill"),
            ):
                install([Path("missing")], Path("unused"), **(opts | override))

    def test_draft_compact(self):
        main(DraftGraph, 17)
        main(DraftGraph, 36)

    def test_draft_bounds(self):
        for size in (0, 17, True, 1.5):
            with self.assertRaisesRegex(ValueError, "draft-batch"):
                install(
                    [Path("missing")], Path("unused"), batch_size=32, draft_batch=size
                )
        with self.assertRaisesRegex(ValueError, "draft-batch"):
            install([Path("missing")], Path("unused"), batch_size=8, draft_batch=16)

    def test_order(self):
        main()
