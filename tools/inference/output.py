"""Schedule independent output rows after the causal attention scan."""

from .core import POS, Graph, read, write
from .fusion import apart, shape
from .group import B, Vector
from .history import MAX_HISTORY, emit


def matches(graph, i, region):
    u, g, s, y, n, h = region
    if len(graph.stages) < i + 6 or not apart(
        graph.scratch,
        (u, n),
        (g, n),
        (s, n),
        (y, h),
        (graph.high, h),
        (graph.low, h),
        (graph.table, n * 256),
    ):
        return False
    fold = shape(graph, graph.stages[i + 4])
    if not fold or not fold[3]:
        return False
    port = fold[3][0][1]
    if not 2 <= port < len(graph.tensors) + 2:
        return False
    test = Graph(graph.rom, graph.names)
    test.table, test.high, test.low = graph.table, graph.high, graph.low
    test.tensors = [None] * (port - 2)
    test.unary("logistic", g, s, n, 2, {3: 32768, 4: 65536})
    test.stage(
        "move",
        n,
        1,
        [read(1, s), read(0, graph.rom["sigmoid"], 0, port=1, index=1, count=65537)],
        [write(0, s)],
    )
    test.mul(u, s, u, n, 21)
    test.linear("output", u, y, h, n)
    return test.stages == graph.stages[i : i + 6]


class Output(Vector):
    def __init__(self, v):
        self.link, self.p, self.batch = v.link, v.p, v.batch
        self.ram, self.table, self.hidden = v.ram, v.table, v.hidden
        self.gate = self.p.ram(0, self.batch.count * self.batch.width)
        self.context = self.p.ram(0, self.batch.count * self.batch.width)
        self.positions = v.positions
        self.dst = v.dst
        self.query = self.p.ram(0, 4096 * min(64, self.batch.count))
        self.pending = None

    def separate(self, normal):
        p = self.p
        delta = p.var()
        p.le(self.batch.first, -1, normal)
        p.le(self.history_limit, self.batch.last, normal)
        p.sub(delta, self.batch.last, self.batch.first)
        p.le(delta, self.threshold - 2, normal)
        p.le(self.capacity, delta, normal)
        if self.ring:
            # A displaced ring cannot be addressed by absolute position.
            p.sub(delta, self.batch.slot, self.batch.first)
            p.le(delta, -1, normal)
            p.le(1, delta, normal)

    def capture(self, args, done):
        p = self.p
        self.pending = args
        self.capacity = min(args[1].count, self.batch.count, 64)
        graph = self.link.graph
        self.history_limit = min(MAX_HISTORY, graph.length, args[1].count)
        self.ring = graph.cache.local[args[0]] and graph.length > graph.cache.window
        normal = p.label()
        self.separate(normal)
        at, pos = p.var(), p.var()
        p.read(pos, self.link.ports[0], POS)
        p.sub(pos, pos, self.batch.first)
        p.scaled(at, 0, pos, 4096)
        self.copy(4096, self.link.ports[0], args[2], self.query, at)
        p.jump(done)
        p.mark(normal)

    def checkpoint(self, region):
        i, (u, g, s, y, n, h) = region
        assert 0 < n <= h == self.batch.width <= self.hidden
        self.width = n
        graph = self.link.graph
        self.region = (u, y, i, [u, g, s, None, None, None, graph.high, graph.low])
        offset = self.offset()
        if self.pending:
            save, skip = self.p.label(), self.p.label()
            self.separate(save)
            self.p.le(1, self.batch.first, skip)
            self.p.le(1, offset, skip)
            self.p.mark(save)
        self.copy(n, self.link.ports[0], u, self.context, offset)
        if self.pending:
            self.p.mark(skip)
        self.copy(n, self.link.ports[0], g, self.gate, offset)

    def offset(self):
        p = self.p
        delta, at = p.var(), p.var()
        p.read(delta, self.link.ports[0], POS)
        p.sub(delta, delta, self.batch.first)
        p.scaled(at, 0, delta, self.width)
        return at

    def resume(self, done):
        p = self.p
        normal, individual = p.label(), p.label()
        delta = p.var()
        p.le(self.batch.last, self.batch.first, normal)
        p.sub(delta, self.batch.last, self.batch.first)
        p.le(delta, self.threshold - 2, individual)
        self.copy(
            self.batch.width,
            self.dst,
            self.batch.offset,
            self.link.ports[0],
            self.region[1],
        )
        p.jump(done)
        p.mark(individual)
        offset = self.offset()
        self.copy(
            self.width, self.context, offset, self.link.ports[0], self.region[3][0]
        )
        self.copy(self.width, self.gate, offset, self.link.ports[0], self.region[3][1])
        p.mark(normal)

    def prepare(self):
        p = self.p
        start, last, offset = p.var(), p.var(), p.var()
        loop, go, end = [p.label() for _ in range(3)]
        p.sub(last, self.batch.last, self.batch.first)
        p.sub(last, last, B - 1)
        p.le(last, self.threshold - B - 1, end)
        full = p.label()
        p.le(0, last, full)
        p.set(last, 0)
        p.mark(full)
        if self.pending:
            worker, next_step = p.label(), p.label()
            self.separate(next_step)
            p.launch(worker)
            p.jump(next_step)
            p.mark(worker)
            cursor = p.cursor
            emit(
                self.link,
                *self.pending,
                sequence=(self.query, self.context, self.capacity, self.batch.first),
            )
            p.cursor = cursor
            p.mark(next_step)
            self.pending = None
        p.set(start, 0)
        p.mark(loop)
        p.le(start, last, go)
        p.set(start, last)
        p.mark(go)
        p.scaled(offset, 0, start, self.width)
        self.copy(self.width * B, self.context, offset, self.ram, 0)
        self.copy(self.width * B, self.gate, offset, self.ram, self.hidden * B)
        self.pad([(self.context, 0), (self.gate, self.hidden * B)])
        index = self.region[2]
        self.compile(range(index, index + 6))
        p.scaled(offset, 0, start, self.batch.width)
        self.copy(self.batch.width * B, self.ram, 0, self.dst, offset)
        p.le(last, start, end)
        p.add(start, start, B)
        p.jump(loop)
        p.mark(end)
