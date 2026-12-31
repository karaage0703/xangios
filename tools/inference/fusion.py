"""Pack independent pointwise regions into one SUBLEQ fork."""

from struct import unpack_from

from .core import C, read, write
from .ports import HALT, LANE, LANES, Reg, src

INIT = [0] * 18 + [-C, 0, C, -1, 1, 0]


def shape(graph, raw):
    slot, n, m, ni, no, every, jump, *init = unpack_from("<31i", raw)
    if jump != -1 or init != INIT:
        return None
    r = [unpack_from("<8i", raw, 124 + 32 * k) for k in range(ni)]
    w = [unpack_from("<7i", raw, 124 + 32 * ni + 28 * k) for k in range(no)]
    return graph.names[slot], n, m, r, w, every


def apart(limit, *regions):
    end = 0
    for base, length in sorted(regions):
        if base < end:
            return False
        end = base + length
    return end <= limit


def match(graph, i):
    first = shape(graph, graph.stages[i])
    if not first:
        return
    name, n, m, r, w, every = first
    if (name, n, m, len(r), len(w), every) == ("difference", 4096, 1, 2, 1, 0):
        frames = [shape(graph, b) for b in graph.stages[i : i + 3]]
        if len(frames) != 3 or not frames[1] or len(frames[1][3]) != 2:
            return
        a, b, d, s = r[0][2], r[1][2], w[0][1], frames[1][3][1][2]
        if not apart(graph.scratch, (a, 4096), (b, 4096), (d, 4096), (s, 32)):
            return
        if frames == [
            ("difference", 4096, 1, [read(0, a), read(1, b)], [write(1, d)], 0),
            (
                "mul16",
                32,
                128,
                [read(0, d, 128, 1), read(1, s, 1, 0)],
                [write(9, b, 128, 1)],
                1,
            ),
            ("sum", 4096, 1, [read(0, b), read(1, a)], [write(1, a)], 0),
        ]:
            return 3, (a, b, d, s)
    if (name, n, m, len(r), len(w), every) == ("mul16", 32, 128, 3, 1, 1):
        frames = [shape(graph, b) for b in graph.stages[i : i + 5]]
        if (
            len(frames) != 5
            or any(not f or not f[4] or len(f[3]) < 2 for f in frames)
            or len(frames[1][3]) != 3
        ):
            return
        selector, q, c, count, rot = r[0][2], r[1][2], r[2][2], r[2][6], w[0][1]
        s, tmp, k, d = (
            frames[1][3][2][2],
            frames[1][4][0][1],
            frames[4][3][1][2],
            frames[4][4][0][1],
        )
        if not apart(
            graph.scratch, (selector, 1), *((b, 4096) for b in (q, rot, tmp, k, d))
        ):
            return
        # The opposite-half cursor starts at q + 64 + i before subtracting 128.
        if not (
            0 < count <= 2048
            and min(c, s) >= 0
            and q + 64 + 4095 <= 0x7FFFFFFF
            and max(c, s) + 128 * count <= 0x7FFFFFFF
        ):
            return

        def mul(cols, base, coeff, dst):
            return (
                "mul16",
                32,
                cols,
                [
                    read(17, selector, 0),
                    read(0, base, 128, 1),
                    read(1, coeff, 0, 1, port=1, index=17, count=count, scale=128),
                ],
                [write(9, dst, 128, 1)],
                1,
            )

        if frames == [
            mul(128, q, c, rot),
            mul(64, q + 64, s, tmp),
            mul(64, q, s + 64, tmp + 64),
            ("sum", 4096, 1, [read(0, tmp), read(1, rot)], [write(1, rot)], 0),
            ("mul10", 4096, 1, [read(0, rot), read(1, k)], [write(9, d)], 0),
        ]:
            return 5, (selector, q, c, count, rot, s, tmp, k, d)


def emit(link, values):
    p = link.p
    ram, rom = link.ports[:2]
    i, row, col = p.var(), p.var(), p.var()
    loop, done = p.label(), p.label()
    p.set(i, Reg(LANE))
    p.mark(loop)
    p.le(4096, i, done)
    p.set(col, i)
    p.set(row, 0)
    for b in reversed(range(5)):
        skip = p.label()
        step = 1 << b
        p.le(col, 128 * step - 1, skip)
        p.sub(col, col, 128 * step)
        p.add(row, row, step)
        p.mark(skip)

    def address(base, k=i):
        v = p.var()
        p.add(v, base, k)
        return v

    def operand(base, k=i):
        v = p.var()
        p.read(v, ram, address(base, k))
        return v

    def evaluate(name, x, y, dst):
        initial = [x, y] + INIT[2:]
        z = p.var()
        p.emit(name, [src(j, v) for j, v in enumerate(initial)], base=0)
        p.set(z, Reg(1 if name in ("sum", "difference") else 9))
        p.write(ram, address(dst), z)
        return z

    if len(values) == 4:
        a, b, d, s = values
        left = operand(a)
        delta = evaluate("difference", left, operand(b), d)
        scaled = evaluate("mul16", delta, operand(s, row), b)
        evaluate("sum", scaled, left, a)
    else:
        selector, q, c, count, rot, s, tmp, k, d = values
        offset = p.var()
        p.read(offset, ram, selector)
        base = link.index(0, offset, count, 128)
        idx = address(base, col)

        def coeff(start):
            v = p.var()
            p.read(v, rom, address(start, idx))
            return v

        x = evaluate("mul16", operand(q), coeff(c), rot)
        pos = address(q + 64)
        first = p.label()
        p.le(col, 63, first)
        p.sub(pos, pos, 128)
        p.mark(first)
        v = p.var()
        p.read(v, ram, pos)
        y = evaluate("mul16", v, coeff(s), tmp)
        z = evaluate("sum", y, x, rot)
        evaluate("mul10", z, operand(k), d)
    p.add(i, i, Reg(LANES))
    p.jump(loop)
    p.mark(done)
    p.jump(HALT)
