"""Carry the squared norm across SUBLEQ cells until the lookup index is known."""

from .core import Graph, read, write
from .fusion import INIT, shape
from .kernels import Code
from .ports import REG, Reg, src

PARAMS = {3 + i: -(4096 << (4 * i)) for i in range(5)}
PARAMS.update({11 + i: 4096 * i for i in range(6)})


def match(graph, i):
    if not hasattr(graph, "post_extension") or "post" not in graph.rom:
        return
    a = shape(graph, graph.stages[i])
    if not a or len(a[3]) != 1 or len(a[4]) != 1:
        return
    width, x, f = a[2], a[3][0][2], a[4][0][1]
    if width != graph.hidden or width % 128 or not 1024 <= width <= 8192:
        return
    if not (0 <= x <= graph.scratch - width and 0 <= f < graph.scratch):
        return
    test = Graph(graph.rom, graph.names)
    test.stage("squares21", 1, width, [read(0, x, 0, 1)], [write(9, f)])
    test.unary("index", f, f, 1, 9, PARAMS)
    test.stage(
        "move",
        1,
        1,
        [read(1, f), read(0, graph.rom["post"], 0, port=1, index=1, count=24576)],
        [write(0, f)],
    )
    if test.stages == graph.stages[i : i + 3]:
        return x, f


def square():
    """Accumulate x² in cells 11:9:10, in base C = 2**29."""
    s = Code()
    # The multiplier consumes 29 magnitude bits. Reject invalid operands
    # with a checked overflow before the first bit can be discarded.
    s.clear(2)
    s.absolute(0, 3, 2)
    s.copy(20, 4)
    s.sub(3, 4, bad := s.label())
    s.jump(ok := s.label())
    s.mark(bad)
    s.copy(20, 4)
    s.add(4, 4)
    s.add(4, 4)
    s.mark(ok)
    s.multiply(29, square=True)
    s.reduce(9, 11)
    return s


def partials():
    step = Code()
    for j in range(4):
        step.add(j + 8, 15)
        step.add(j, 16)
        step.add(j + 4, 17)
        step.reduce(17, 16)
        step.reduce(16, 15)
    return step


def mantissa(coarse):
    # For S = high*C² + middle*C + low the table expects S >> 21.
    # Starting at 2**29 the table discards at least 20 more bits.
    # S < 8192*C², so S >> 41 fits in 30 bits.
    step = Code()
    if coarse:
        step.split(16, 9, 12)
        for _ in range(17):
            step.add(15, 15)
        step.add(15, 9)
    else:
        step.split(17, 9, 21)
        for _ in range(8):
            step.add(16, 16)
        step.add(16, 9)
    return step


def coefficient(link, hi, mid, lo, value, index):
    p = link.p
    small, large, ready, extended, done = (p.label() for _ in range(5))
    p.le(1, hi, large)
    p.le(mid, (1 << 21) - 1, small)
    for label, coarse in [(large, True), (small, False)]:
        p.mark(label)
        pins = [src(i, v) for i, v in enumerate([hi, mid, lo, *INIT[18:]], 15)]
        p.emit(
            p.code("wide_coarse" if coarse else "wide_fine", mantissa(coarse)),
            pins,
            [(value.i, REG, 9)],
            base=0,
        )
        pins = [src(k, PARAMS.get(k, v)) for k, v in enumerate(INIT)]
        pins[0] = src(0, value)
        p.emit("index", pins, [(index.i, REG, 9)], base=0)
        if coarse:
            p.add(index, index, 5 * 4096)
            p.jump(ready)
    p.mark(ready)
    p.le(24576, index, extended)
    p.read(value, link.ports[1], link.index(link.graph.rom["post"], index, 24576, 1))
    p.jump(done)
    p.mark(extended)
    p.sub(index, index, 24576)
    p.read(value, link.post_extra, link.index(0, index, 5 * 4096, 1))
    p.mark(done)


def fold(link, bank, count, dst):
    p = link.p
    if not hasattr(link, "post_extra"):
        link.post_extra = p.table(link.graph.post_extension())
    key = p.code("wide_parts", partials())
    for j in range(0, count, 4):
        inputs = [
            (4 * m + k, bank, ~(j + k + m * count)) for m in range(3) for k in range(4)
        ]
        if j == 0:
            inputs += [src(k, INIT[k]) for k in range(15, 24)]
        p.emit(key, inputs, base=0)
    value, index = p.var(), p.var()
    coefficient(link, Reg(15), Reg(16), Reg(17), value, index)
    p.write(link.ports[0], dst, value)
