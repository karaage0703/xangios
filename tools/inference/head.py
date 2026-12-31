"""Batch the independent final projection, leaving selection in token order."""

from copy import copy

from .core import Graph, read, write
from .fusion import INIT, shape
from .group import B, Vector
from .ports import HALT

MIN_GROUP = 8


def projection(link, draft, vector):
    g = link.graph
    region = getattr(g, "draft_head", None)
    if not region or not link.scalar_digits or draft.size < MIN_GROUP:
        return None
    # The adapter guarantees a position-independent norm from prefill_state.
    # Check the complete linear and select before bypassing any stages.
    norm, start, src, dst, scale = region
    end = g.labels["advance"]
    if not (g.prefill_ends[-1] < norm < start == end - 4):
        return None
    if any(norm < i < end for i in g.labels.values()):
        return None
    fold = shape(g, g.stages[start + 1])
    if not fold or not fold[3]:
        return None
    port = fold[3][0][1]
    if not 2 <= port < len(g.tensors) + 2:
        return None
    test = Graph(g.rom, g.names)
    test.tensors = [None] * (port - 2)
    test.table, test.high, test.low = g.table, g.high, g.low
    test.tokens, test.length, test.score = g.tokens, g.length, g.score
    test.vocab = g.vocab
    test.linear("head", src, dst, g.vocab, draft.batch.width, scale)
    test.select(dst)
    if g.stages[start:end] != test.stages:
        return None
    return Head(link, draft, vector, fold[3][:3])


class Head:
    def __init__(self, link, draft, vector, weights):
        self.link, self.p, self.batch = link, link.p, draft.batch
        self.active, self.weights = draft.active, weights
        self.norm, self.start, self.src, self.dst, _ = link.graph.draft_head
        self.width, self.rows = self.batch.width, link.graph.vocab
        self.table = 2 * B * self.rows
        # rows.h checks a full digit table even for the last scalar stream.
        # The MLP scratch is dead by the final norm and until verification ends.
        words = self.table + (B - 1 + 256) * self.width
        if vector and self.p.banks[vector.ram][1] >= words:
            self.ram = vector.ram
        else:
            self.ram = self.p.ram(0, words)
        self.at, self.load = self.p.var(), self.p.label()

    def collect(self, labels):
        p, b = self.p, self.batch
        normal, store, project = p.label(), p.label(), p.label()
        last, at = p.var(), p.var()
        p.le(self.active, 0, normal)
        p.sub(last, b.last, b.first)
        p.le(last, MIN_GROUP - 2, normal)
        p.scaled(last, 0, last, self.width)
        p.mark(store)
        p.add(at, b.offset, self.table)
        Vector.copy(self, self.width, b.ram, self.src, self.ram, at)
        p.le((B - 1) * self.width, b.offset, project)
        p.add(b.offset, b.offset, self.width)
        # Repeat the last valid norm for padding, without touching live state.
        real = p.label()
        p.le(b.offset, last, real)
        p.jump(store)
        p.mark(real)
        b.transfer(False)
        p.jump(labels[self.norm])
        p.mark(project)
        self.compile()
        p.set(b.offset, 0)
        p.set(self.at, 0)
        p.mark(self.load)
        Vector.copy(self, self.rows, self.ram, self.at, b.ram, self.dst)
        p.add(self.at, self.at, self.rows)
        p.jump(labels[self.start + 3])
        p.mark(normal)

    def compile(self):
        # Scalar digits are already in the table. Emit the same contiguous
        # fold workers as Vector.compile, then combine in place over high.
        p, n = self.p, self.rows
        link = copy(self.link)
        link.ports = [self.ram, *link.ports[1:]]
        link.cache = {}
        worker, done = p.label(), p.label()
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        scratch = p.cursor
        for j in range(B):
            p.cursor = scratch
            at = self.table + j * self.width
            reads = self.weights + [
                read(3, at, 0, 256, index=1, count=256),
                read(4, at, 0, 256, index=2, count=256),
            ]
            writes = [write(5, j * n), write(6, (B + j) * n)]
            link.rows("fold", n, self.width, reads, writes, INIT, False, -1)
            if j < B - 1:
                p.jump(len(p.blocks) + 1)
        p.jump(HALT)
        p.mark(done)
        worker, done = p.label(), p.label()
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        p.cursor = scratch
        link.rows(
            "combine",
            B * n,
            1,
            [read(0, 0), read(1, B * n)],
            [write(3, 0)],
            INIT,
            False,
            -1,
        )
        p.jump(HALT)
        p.mark(done)
        p.cursor = scratch
