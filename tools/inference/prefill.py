"""Compile bounded layer-wise prompt processing to XSI SUBLEQ blocks."""

from .core import POS, SLOT
from .ports import HALT, LANE, LANES, Reg


class Batch:
    """An adapter opts in by listing its independent layer boundaries.

    Each section must fall through to its end with only the declared hidden
    vector live. Its other persistent data must be private to that section.
    The outer position loop still advances once after the last input in the
    batch. Draft verification can reuse the same spill for final states.
    """

    def __init__(self, p, graph, ram, prefill, count):
        if not getattr(graph, "prefill_ends", None):
            raise ValueError("no layer-wise prefill for this model")
        self.ends = graph.prefill_ends
        self.base, self.width = graph.prefill_state
        self.p, self.ram = p, ram
        self.window = graph.cache.window
        self.prefill, self.count = prefill, count
        if self.width * count > 0x7FFFFFFF:
            raise ValueError("prefill scratch exceeds a single bank")
        self.spill = p.ram(0, self.width * count)
        self.first, self.last, self.slot, self.offset = (p.var() for _ in range(4))
        self.prepared = {}
        self.loop = None
        self.draft = None

    def transfer(self, store):
        """Copy one activation vector. Each worker owns disjoint indices."""
        p = self.p
        worker, done, loop, end = (p.label() for _ in range(4))
        i, a, b, x = (p.var() for _ in range(4))
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        p.set(i, Reg(LANE))
        p.mark(loop)
        p.le(self.width, i, end)
        p.add(a, i, self.base)
        p.add(b, i, self.offset)
        if store:
            p.read(x, self.ram, a)
            p.write(self.spill, b, x)
        else:
            p.read(x, self.spill, b)
            p.write(self.ram, a, x)
        p.add(i, i, Reg(LANES))
        p.jump(loop)
        p.mark(end)
        p.jump(HALT)
        p.mark(done)

    def boundary(self, i, extra=None, region=None):
        p = self.p
        if i == 0:
            p.read(self.first, self.ram, POS)
            p.read(self.slot, self.ram, SLOT)
            p.add(self.last, self.prefill, 1)
            bound, ready = p.var(), p.label()
            p.add(bound, self.first, self.count - 1)
            p.le(self.last, bound, ready)
            p.set(self.last, bound)
            p.mark(ready)
            if self.draft:
                self.draft.prepare()
        elif i in self.ends or extra:
            single = p.label()
            p.le(self.last, self.first, single)
            final = i == self.ends[-1]
            if extra:
                extra.checkpoint(region)
            if not final:
                self.transfer(True)
            elif self.draft:
                skip = p.label()
                p.le(self.draft.active, 0, skip)
                self.transfer(True)
                p.mark(skip)
            pos, slot = p.var(), p.var()
            done, valid = p.label(), p.label()
            p.read(pos, self.ram, POS)
            p.le(self.last, pos, done)
            p.add(pos, pos, 1)
            p.write(self.ram, POS, pos)
            p.read(slot, self.ram, SLOT)
            p.add(slot, slot, 1)
            p.le(slot, self.window - 1, valid)
            p.set(slot, 0)
            p.mark(valid)
            p.write(self.ram, SLOT, slot)
            p.add(self.offset, self.offset, self.width)
            p.jump(self.loop)
            p.mark(done)
            if extra:
                from .bridge import connect

                if i in self.prepared:
                    p.mark(self.prepared[i])
                extra.prepare()
                connect(self, i, extra)
            if final:
                if self.draft:
                    self.draft.rewind()
                p.mark(single)
                return
            p.write(self.ram, POS, self.first)
            p.write(self.ram, SLOT, self.slot)
            p.mark(single)
        else:
            return
        p.set(self.offset, 0)
        self.loop = p.label()
        p.mark(self.loop)
        if i:
            single = p.label()
            p.le(self.last, self.first, single)
            self.transfer(False)
            p.mark(single)
