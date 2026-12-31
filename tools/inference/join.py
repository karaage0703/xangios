"""Join disjoint normalization columns under a single fork."""

from .core import C, read, write
from .fusion import INIT, apart, shape
from .ports import HALT, LANE, LANES, REG, Reg, src


def match(graph, i):
    frames = [shape(graph, s) for s in graph.stages[i : i + 4]]
    if len(frames) < 3 or any(
        not f or len(f[3]) != 2 or len(f[4]) != 1 for f in frames[:3]
    ):
        return
    name, n, _, r, w, _ = frames[0]
    a, f, d = r[0][2], r[1][2], w[0][1]
    _, _, _, g, o, _ = frames[1]
    port, lut, tmp = g[0][1], g[1][2], o[0][1]
    if (
        name not in ("mul15", "mul20")
        or n < 128
        or port < 2
        or not (0 <= lut <= (1 << 31) - 65536)
    ):
        return
    regions = [(a, n), (d, n), (tmp, n), (f, 1)]
    if not apart(graph.scratch, *regions):
        return
    if frames[:3] != [
        (name, n, 1, [read(0, a), read(1, f, 0)], [write(9, d)], 0),
        (
            "move",
            n,
            1,
            [read(1, 0, port=port), read(0, lut, 0, port=1, index=1, count=65536)],
            [write(0, tmp)],
            0,
        ),
        ("mul16", n, 1, [read(0, d), read(1, tmp)], [write(9, d)], 0),
    ]:
        return
    args = (name, n, a, f, d, port, lut, tmp)
    if len(frames) > 3 and frames[3] and len(frames[3][4]) == 1:
        state = frames[3][4][0][1]
        if apart(graph.scratch, *regions, (state, n)) and frames[3] == (
            "sum",
            n,
            1,
            [read(0, d), read(1, state)],
            [write(1, state)],
            0,
        ):
            return 4, (*args, state)
    return 3, (*args, None)


def emit(link, args):
    name, n, a, f, d, port, lut, tmp, state = args
    p = link.p
    ram, rom = link.ports[:2]
    begin = len(p.blocks)
    i = p.var()
    loop, done = p.label(), p.label()
    p.set(i, Reg(LANE))
    p.mark(loop)
    p.le(n, i, done)

    def at(base):
        v = p.var()
        p.add(v, base, i)
        return v

    def get(b, addr):
        v = p.var()
        p.read(v, b, addr)
        return v

    def calc(op, x, y):
        v = p.var()
        cells = [x, y, *INIT[2:]]
        p.emit(
            op,
            [src(j, v) for j, v in enumerate(cells)],
            [(v.i, REG, 1 if op == "sum" else 9)],
            base=0,
        )
        return v

    dst = at(d)
    t = calc(name, get(ram, at(a)), get(ram, f))
    word = get(link.ports[port], i)
    gain = get(rom, link.index(lut, word, 65536, 1))
    if lut in link.gains:
        p.require(gain, C - 1)
    p.write(ram, at(tmp), gain)
    final = calc("mul16", t, gain)
    p.write(ram, dst, final)
    if state is not None:
        pos = at(state)
        p.write(ram, pos, calc("sum", final, get(ram, pos)))
    p.add(i, i, Reg(LANES))
    p.jump(loop)
    p.mark(done)
    p.jump(HALT)
    if not hasattr(p, "joins"):
        p.joins = {}
    p.joins[begin] = (
        len(p.blocks),
        ram,
        rom,
        link.ports[port],
        n,
        a,
        f,
        d,
        lut,
        tmp,
        -1 if state is None else state,
        int(name[-2:]),
        int(lut in link.gains),
    )
