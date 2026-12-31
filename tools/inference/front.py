"""Compile four independent transfers from a common activation vector."""

from .core import POS
from .fusion import shape
from .group import B, Vector


class Front(Vector):
    def __init__(self, v):
        self.__dict__.update(v.__dict__)
        self.outputs = [self.p.ram(0, self.batch.count * self.width) for _ in range(4)]
        self.flag = self.p.var()
        self.after = {}

    def checkpoint(self, region):
        i, routes, layout = region
        self.region = (layout[0], -1, i, layout)
        self.indices = [i]
        self.rows = []
        graph = self.link.graph
        for at in routes:
            n = shape(graph, graph.stages[at])[1]
            assert 0 < n <= self.width
            self.indices.extend((at, at + 1))
            self.rows.append(n)
            self.after[at] = at + 2
        super().checkpoint(self.region)

    def prepare(self):
        p = self.p
        start, last, offset = p.var(), p.var(), p.var()
        ready, loop, end, go = (p.label() for _ in range(4))
        # Position zero has no query in the original graph. Peel it off
        # entirely so a bad query weight can't fault a skipped position.
        p.sub(last, self.batch.last, self.batch.first)
        p.sub(last, last, B - 1)
        p.set(start, 0)
        p.le(1, self.batch.first, ready)
        p.le(last, 0, ready)
        p.set(start, 1)
        p.mark(ready)
        p.le(last, self.threshold - B - 1, end)
        full = p.label()
        p.le(0, last, full)
        p.set(last, 0)
        p.mark(full)
        p.mark(loop)
        p.le(start, last, go)
        p.set(start, last)
        p.mark(go)
        p.scaled(offset, 0, start, self.width)
        self.copy(self.width * B, self.src, offset, self.ram, 0)
        self.pad([(self.src, 0)])
        # A short initial group has no room to peel off the first row.
        # Use row 1 twice in scratch and run row 0 individually on resume.
        keep = p.label()
        p.le(1, self.batch.first, keep)
        p.le(1, start, keep)
        self.copy(self.width, self.src, self.width, self.ram, 0)
        p.mark(keep)
        self.compile(self.indices)
        for k, n in enumerate(self.rows):
            p.scaled(offset, 0, start, n)
            self.copy(
                n * B, self.ram, (k + 1) * self.hidden * B, self.outputs[k], offset
            )
        p.le(last, start, end)
        p.add(start, start, B)
        p.jump(loop)
        p.mark(end)

    def resume(self):
        p = self.p
        normal, individual, done = (p.label() for _ in range(3))
        delta, pos, offset = p.var(), p.var(), p.var()
        p.set(self.flag, 0)
        p.le(self.batch.last, self.batch.first, normal)
        p.sub(delta, self.batch.last, self.batch.first)
        p.le(delta, self.threshold - 2, individual)
        p.read(pos, self.link.ports[0], POS)
        p.le(pos, 0, individual)
        p.sub(delta, pos, self.batch.first)
        p.set(self.flag, 1)
        for k, n in enumerate(self.rows):
            p.scaled(offset, 0, delta, n)
            self.copy(
                n, self.outputs[k], offset, self.link.ports[0], self.region[3][k + 1]
            )
        p.jump(done)
        p.mark(individual)
        self.copy(
            self.width, self.src, self.batch.offset, self.link.ports[0], self.region[0]
        )
        p.mark(normal)
        p.mark(done)
