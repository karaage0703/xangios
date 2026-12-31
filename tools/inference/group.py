"""Pack independent vector regions into parallel row programs."""

import copy
from struct import unpack_from

from .core import Graph, read, write
from .ports import HALT, LANE, LANES, Reg

B = 16
STAGES = 12


def matches(graph, region, width, hidden):
    """Only these independent 12 stages may be packed into a wider vector."""
    src, dst, i, layout = region
    x, g, u, w, s, unused, high, low = layout
    if (
        src != x
        or unused is not None
        or width > hidden
        or len({x, dst, g, u, w, s, high, low}) != 8
        or len(graph.stages) < i + STAGES
        or len(graph.stages[i + 1]) < 132
    ):
        return False
    first = unpack_from("<i", graph.stages[i + 1], 128)[0]
    if first < 2 or first > len(graph.tensors) - 1:
        return False
    test = Graph(graph.rom, graph.names)
    test.tensors = [None] * (first - 2)
    test.table, test.high, test.low = graph.table, high, low
    test.linear("left", x, g, hidden, width)
    test.linear_from_digits("right", u, hidden, width)
    test.unary("logistic", g, s, hidden, 2, {3: 32768, 4: 65536})
    test.stage(
        "move",
        hidden,
        1,
        [read(1, s), read(0, graph.rom["sigmoid"], 0, port=1, index=1, count=65537)],
        [write(0, s)],
    )
    test.mul(g, s, w, hidden, 21)
    test.mul(w, u, w, hidden, 18)
    test.linear("out", w, dst, width, hidden)
    return graph.stages[i : i + STAGES] == test.stages


class Vector:
    def __init__(self, link, batch, width, hidden):
        self.link = link
        self.positions = B if link.scalar_digits else 8
        self.p = p = link.p
        self.batch = batch
        self.width = width
        self.hidden = hidden
        self.src = p.ram(0, batch.count * width)
        self.dst = p.ram(0, batch.count * width)
        self.table = 8 * self.positions * hidden
        self.ram = p.ram(0, self.table + self.positions * hidden * 256)

    def copy(self, n, src, base, dst, at):
        p = self.p
        begin, done, loop, end = (p.label() for _ in range(4))
        i, a, b, x = (p.var() for _ in range(4))
        p.launch(begin)
        p.jump(done)
        p.mark(begin)
        p.set(i, Reg(LANE))
        p.mark(loop)
        p.le(n, i, end)
        p.add(a, i, base)
        p.add(b, i, at)
        p.read(x, src, a)
        p.write(dst, b, x)
        p.add(i, i, Reg(LANES))
        p.jump(loop)
        p.mark(end)
        p.jump(HALT)
        p.mark(done)
        return begin.target

    @property
    def threshold(self):
        return 4 if self.link.scalar_digits else self.positions

    def pad(self, banks):
        """Fill unused positions in private scratch from a real input.

        Only independent projections run here. No dummy position enters
        the attention history, the live residual or the output stream.
        The second position also has a query when the first has none.
        """
        if self.threshold == self.positions:
            return
        p = self.p
        cursor = p.cursor
        last, at = p.var(), p.var()
        loop, done = p.label(), p.label()
        p.sub(last, self.batch.last, self.batch.first)
        p.le(self.positions - 1, last, done)
        p.scaled(at, 0, last, self.width)
        p.mark(loop)
        p.add(at, at, self.width)
        for bank, base in banks:
            pos = p.var()
            p.add(pos, at, base)
            self.copy(self.width, bank, self.width, self.ram, pos)
        p.le((self.positions - 1) * self.width, at, done)
        p.jump(loop)
        p.mark(done)
        p.cursor = cursor

    def checkpoint(self, region):
        self.region = region
        self.copy(
            self.width, self.link.ports[0], region[0], self.src, self.batch.offset
        )

    def resume(self, region, done):
        p = self.p
        individual, normal = p.label(), p.label()
        delta = p.var()
        p.le(self.batch.last, self.batch.first, normal)
        p.sub(delta, self.batch.last, self.batch.first)
        p.le(delta, self.threshold - 2, individual)
        self.copy(
            self.width, self.dst, self.batch.offset, self.link.ports[0], region[1]
        )
        p.jump(done)
        p.mark(individual)
        self.copy(
            self.width, self.src, self.batch.offset, self.link.ports[0], region[0]
        )
        p.mark(normal)

    def prepare(self):
        p = self.p
        width = self.width
        end, loop, ready = p.label(), p.label(), p.label()
        start, last = p.var(), p.var()
        # Clamp the final group to the final real position. Overlap
        # is safe: these operations have no side effects outside the output.
        p.sub(last, self.batch.offset, (self.positions - 1) * width)
        p.le(last, (self.threshold - self.positions) * width - 1, end)
        full = p.label()
        p.le(0, last, full)
        p.set(last, 0)
        p.mark(full)
        p.set(start, 0)
        p.mark(loop)
        p.le(start, last, ready)
        p.set(start, last)
        p.mark(ready)
        self.copy(width * self.positions, self.src, start, self.ram, 0)
        self.pad([(self.src, 0)])
        self.compile()
        self.copy(width * self.positions, self.ram, 0, self.dst, start)
        p.le(last, start, end)
        p.add(start, start, self.positions * width)
        p.jump(loop)
        p.mark(end)

    def compile(self, indices=None):
        p = self.p
        _, _, index, layout = self.region
        stages = self.link.graph.stages
        link = copy.copy(self.link)
        link.ports = [self.ram, *link.ports[1:]]
        link.cache = {}
        scratch = p.cursor
        for i in indices or range(index, index + STAGES):
            raw = stages[i]
            slot, n, m, ni, no, every, jump, *init = unpack_from("<31i", raw)
            name = self.link.graph.names[slot]
            r = [unpack_from("<8i", raw, 124 + k * 32) for k in range(ni)]
            w = [unpack_from("<7i", raw, 124 + ni * 32 + k * 28) for k in range(no)]
            assert jump == -1
            worker, done = p.label(), p.label()
            p.launch(worker)
            p.jump(done)
            p.mark(worker)

            def addr(base):
                return (
                    0
                    if base == self.region[1]
                    else layout.index(base) * self.hidden * self.positions
                )

            if name == "fold":
                assert 0 < n <= self.hidden and m in (self.width, self.hidden)
                for j in range(self.positions):
                    p.cursor = scratch
                    at = self.table + m * j * (1 if link.scalar_digits else 256)
                    reads = r[:3] + [
                        read(3, at, 0, 256, index=1, count=256),
                        read(4, at, 0, 256, index=2, count=256),
                    ]
                    writes = [
                        write(5, 6 * self.positions * self.hidden + n * j),
                        write(6, 7 * self.positions * self.hidden + n * j),
                    ]
                    link.rows(name, n, m, reads, writes, init, False, -1)
                    # Link complete workers with straight jumps;
                    # the portable interpreter runs these same blocks.
                    if j < self.positions - 1:
                        p.jump(len(p.blocks) + 1)
            elif name == "digits":
                p.cursor = scratch
                link.rows(
                    name,
                    n * self.positions,
                    m,
                    [read(0, addr(r[0][2]))],
                    [
                        write(2, self.table + 127, 256, -1),
                        write(3, self.table + 128, 256, 1),
                    ],
                    init,
                    True,
                    -1,
                )
            else:
                p.cursor = scratch
                assert m == 1 and not every
                inputs = [
                    read(row[0], addr(row[2])) if row[1] == 0 else row for row in r
                ]
                outputs = [write(row[0], addr(row[1])) for row in w]
                link.rows(name, n * self.positions, 1, inputs, outputs, init, False, -1)
            p.jump(HALT)
            p.mark(done)
        p.cursor = scratch
