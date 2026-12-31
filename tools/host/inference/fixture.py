"""Compile signed-word test graphs using the production linker and CPU."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.inference.core import checked_kernels
from tools.inference.lower import Linker
from tools.inference.ports import HALT, RESULT, SCORE, SIZE, Assembler, Reg


def invoke(
    cpu, graph, words, *, rom=bytes(4), weights=bytes(2), lanes=1, watchdog=None
):
    p = Assembler(checked_kernels(), max(graph.inputs, graph.outputs))
    p.ram(1, 0)
    p.ram(1, 0)
    p.ram(0, 128)
    size = graph.tokens + graph.length + 1 if graph.tokens else graph.words
    ram = p.ram(0, size)
    ports = [ram, p.bank(1, len(rom) // 4, rom), p.bank(2, len(weights) // 2)]
    p.require(graph.inputs, Reg(SIZE))
    p.require(Reg(SIZE), graph.inputs)

    def transfer(src, start, dst, base, n):
        i, offset, x = p.var(), p.var(), p.var()
        loop = p.label()
        p.set(i, 0)
        p.mark(loop)
        p.add(offset, i, start)
        p.read(x, src, offset)
        p.add(offset, i, base)
        p.write(dst, offset, x)
        p.add(i, i, 1)
        p.le(i, n - 1, loop)

    transfer(0, 0, ram, graph.tokens, graph.inputs)
    Linker(p, graph, ports, rom).stages(graph.inputs - 2, graph.length - 1)
    transfer(ram, graph.result, 1, 0, graph.outputs)
    p.set(Reg(RESULT), graph.outputs)
    p.read(Reg(SCORE), ram, graph.score)
    p.jump(HALT)
    env = {**os.environ, "OMP_NUM_THREADS": str(lanes), "OMP_WAIT_POLICY": "passive"}
    if watchdog is not None:
        env["XOS_WATCHDOG"] = str(watchdog)
    with TemporaryDirectory() as d:
        path = Path(d)
        (path / "source-0").write_bytes(weights)
        p.save(path / "program.xsi", [weights])
        return subprocess.run(
            [cpu.resolve(), path, "ids", str(graph.outputs), "auto"],
            env=env,
            input=words,
            capture_output=True,
            check=False,
            text=True,
        )
