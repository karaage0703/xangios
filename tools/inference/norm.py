"""Group independent 128-component row normalizations in one checked worker."""

from .core import Graph, read, write
from .fusion import INIT, apart, shape
from .ports import HALT, LANE, LANES, REG, Reg, src

PARAMS = {3 + i: -(4096 << (4 * i)) for i in range(5)}
PARAMS.update({11 + i: 4096 * i for i in range(6)})


def match(graph, i):
    a = shape(graph, graph.stages[i])
    if not a or len(a[3]) != 1 or len(a[4]) != 1 or i + 4 > len(graph.stages):
        return
    n, x, f = a[1], a[3][0][2], a[4][0][1]
    b = shape(graph, graph.stages[i + 2])
    if not b or len(b[3]) != 2:
        return
    lut = b[3][1][2]
    if (
        not 1 < n <= 128
        or not apart(graph.scratch, (x, 128 * n), (f, n))
        or not 0 <= lut <= 0x7FFFFFFF - 24576
        or lut in (graph.rom.get(("gain", True)), graph.rom.get(("gain", False)))
    ):
        return
    test = Graph(graph.rom, graph.names)
    test.stage("squares21", n, 128, [read(0, x, 128, 1)], [write(9, f)])
    test.unary("index", f, f, n, 9, PARAMS)
    test.stage(
        "move",
        n,
        1,
        [read(1, f), read(0, lut, 0, port=1, index=1, count=24576)],
        [write(0, f)],
    )
    test.stage(
        "mul20",
        n,
        128,
        [read(0, x, 128, 1), read(1, f, 1, 0)],
        [write(9, x, 128, 1)],
        every=True,
    )
    if test.stages == graph.stages[i : i + 4]:
        return n, x, f, lut


def emit(link, n, x, f, lut):
    p = link.p
    ram, rom = link.ports[:2]
    begin = len(p.blocks)
    row, base, ptr, end, factor, idx = [p.var() for _ in range(6)]
    loop, done, square, scale = [p.label() for _ in range(4)]
    p.set(row, Reg(LANE))
    p.mark(loop)
    p.le(n, row, done)
    p.scaled(base, x, row, 128)
    p.add(end, base, 127)
    p.set(ptr, base)
    p.emit("move", [src(i, val) for i, val in enumerate(INIT)], base=0)
    p.mark(square)
    p.emit("squares21", [(0, ram, ptr.i)], base=0)
    p.add(ptr, ptr, 1)
    p.le(ptr, end, square)
    inputs = [src(i, PARAMS.get(i, val)) for i, val in enumerate(INIT)]
    inputs[0] = src(0, Reg(9))
    p.emit("index", inputs, [(idx.i, REG, 9)], base=0)
    p.read(factor, rom, link.index(lut, idx, 24576, 1))
    p.add(ptr, f, row)
    p.write(ram, ptr, factor)
    p.set(ptr, base)
    p.mark(scale)
    inputs = [src(i, val) for i, val in enumerate(INIT)]
    inputs[:2] = [(0, ram, ptr.i), src(1, factor)]
    p.emit("mul20", inputs, [(9, ram, ptr.i)], base=0)
    p.add(ptr, ptr, 1)
    p.le(ptr, end, scale)
    p.add(row, row, Reg(LANES))
    p.jump(loop)
    p.mark(done)
    p.jump(HALT)
    if not hasattr(p, "norms"):
        p.norms = {}
    p.norms[begin] = (len(p.blocks), ram, rom, n, x, f, lut)
