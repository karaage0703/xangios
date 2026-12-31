"""Execute each inference program as-is on both CPU instruction loops."""

from math import prod
from struct import iter_unpack, pack
from unittest import TestCase

from tools.host.emulate import Loop
from tools.host.reference import run
from tools.inference.core import C, checked_kernels
from tools.inference.lower import Linker
from tools.inference.models import muse, rnn
from tools.inference.ports import Assembler


def linked():
    code = checked_kernels()
    p = Assembler(code)
    for adapter in (muse, rnn):
        offsets, rom = adapter.constants()
        graph = (
            muse.MuseGraph(offsets, code)
            if adapter is muse
            else rnn.RecurrentGraph(offsets, code, hidden=2, vocab=3)
        )
        graph.build(1, 4096)
        ports = [
            p.ram(0, graph.tokens + graph.length + 1),
            p.bank(1, len(rom) // 4, rom),
        ]
        ports.extend(p.bank(2, prod(shape)) for _, shape in graph.tensors)
        Linker(p, graph, ports, rom).stages(-1, graph.length - 1)
    return p.programs


class InferenceCPU(TestCase):
    def test_all_kernels(self):
        programs = linked()
        self.assertIn("fold_loop", programs)
        self.assertIn("address_digits", programs)
        for name, data in programs.items():
            code = list(iter_unpack("<HHH", data[4:]))
            for x, y in [(0, 0), (3, 7), (27, -31), (-121, 19)]:
                cells = [0] * 24
                cells[0:2] = [x, y]
                cells[18:23] = [-C, 0, C, -1, 1]
                if name == "address_digits":
                    cells[:10] = [
                        9,
                        -1255,
                        -1000,
                        0,
                        256 if x < 0 else x,
                        y % 256,
                        255,
                        256,
                        1,
                        -1,
                    ]
                if name == "fold_loop":
                    cells[3:10] = [x, y, 42, -7, 1 if x < 0 else 2, 10, 12]
                if name == "next_slot":
                    cells[:2] = [x % 7, 7]
                if name == "history_slot":
                    cells[:4] = [x % 7, y % 7, 0, 1 - 7]
                if name == "index":
                    cells[0] = abs(x)
                    cells[3:8] = [-(4096 << (4 * i)) for i in range(5)]
                    cells[11:17] = [4096 * i for i in range(6)]
                if name == "logistic":
                    cells[3:5] = [32768, 65536]
                expected = pack("<24i", *run(code, cells))
                for cpu in ("arm64", "rv32i"):
                    with self.subTest(name=name, cpu=cpu, x=x, y=y):
                        self.assertEqual(
                            Loop(cpu, data).execute(pack("<24i", *cells)), expected
                        )
