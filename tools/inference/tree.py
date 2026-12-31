"""Verify a parent-before-child proposal tree with the target model.

The input supplies IDs and parents only. SUBLEQ derives depths, ancestors
and the committed path. The first row is always the real input token.
"""

from .core import POS
from .draft import Draft
from .group import Vector
from .history import MAX_HISTORY


class Tree(Draft):
    def __init__(self, batch, graph, last, size, vocab, tok):
        super().__init__(batch, graph, last, size, vocab, tok)
        if (
            len(batch.ends) != 53
            or batch.width != 6656
            or size != 16
            or batch.count not in (16, 32)
        ):
            raise ValueError("unexpected Muse proposal layout")
        p = batch.p
        self.node, self.origin = p.var(), p.var()
        self.inbox = p.ram(0, 32)
        p.tree = p.ram(0, 304)
        p.active = self.active
        self.taps = {
            batch.ends[k]: p.ram(0, (MAX_HISTORY + batch.count) * batch.width)
            for k in (2, 14, 26, 38, 50)
        }

    def save(self, i, source, group):
        # Store only the layer inputs needed by the local proposer.
        # No padded or rejected position is sent to the proposer.
        b, p = self.batch, self.batch.p
        pos, addr = p.var(), p.var()
        done = p.label()
        if group:
            p.set(pos, b.first)
        else:
            p.read(pos, b.ram, POS)
        p.le(MAX_HISTORY, pos, done)
        p.scaled(addr, 0, pos, b.width)
        Vector.copy(
            self.head,
            b.width * (b.count if group else 1),
            source,
            0 if group else b.base,
            self.taps[i],
            addr,
        )
        p.mark(done)

    def propose(self, begin, end):
        b, p = self.batch, self.batch.p
        hints = p.tree
        done, loop = p.label(), p.label()
        p.sub(self.node, b.last, b.first)
        empty = p.label()
        p.le(self.node, 2, empty)
        p.le(MAX_HISTORY, b.last, empty)
        entry = Vector.copy(self.head, 32, self.inbox, 0, hints, 0)
        p.hint = (
            entry,
            self.inbox,
            b.first.i,
            b.last.i,
            self.tokens,
            b.ram,
            self.active.i,
            hints,
            MAX_HISTORY,
            *self.taps.values(),
        )
        count, token, ptr, at, stop = (p.var() for _ in range(5))
        p.read(count, hints, 0)
        p.require(0, count)
        p.require(count, 15)
        p.le(count, 2, empty)
        p.add(stop, b.first, count)
        p.le(b.last, stop, done)
        p.set(b.last, stop)
        p.mark(done)
        p.le(b.last, b.first, end)
        p.set(self.node, 0)
        p.set(self.origin, b.first)
        p.write(hints, 32, 0)
        p.write(hints, 48, 0)

        p.set(at, 1)
        p.mark(loop)
        p.read(token, hints, at)
        p.require(0, token)
        p.require(token, self.vocab - 1)
        p.add(ptr, b.first, at)
        p.add(ptr, ptr, self.tokens)
        p.write(b.ram, ptr, token)
        parent, depth, x, y, slot, tmp = [p.var() for _ in range(6)]
        p.add(ptr, 16, at)
        p.read(parent, hints, ptr)
        p.require(0, parent)
        p.sub(ptr, at, 1)
        p.require(parent, ptr)
        p.add(ptr, 32, parent)
        p.read(depth, hints, ptr)
        p.add(depth, depth, 1)
        p.add(ptr, 32, at)
        p.write(hints, ptr, depth)
        p.scaled(x, 48, parent, 16)
        p.scaled(y, 48, at, 16)
        p.set(slot, 0)
        repeat = p.label()
        p.mark(repeat)
        p.read(tmp, hints, x)
        p.write(hints, y, tmp)
        p.add(slot, slot, 1)
        p.add(x, x, 1)
        p.add(y, y, 1)
        p.sub(ptr, depth, 1)
        p.le(slot, ptr, repeat)
        p.write(hints, y, at)
        p.add(at, at, 1)
        p.add(ptr, b.first, at)
        p.le(ptr, b.last, loop)

        ready = p.label()
        p.jump(ready)
        p.mark(empty)
        p.set(b.last, b.first)
        p.mark(ready)

    def verify(self, advance):
        b = self.batch
        p = b.p
        p.le(self.active, 0, advance)
        p.le(b.last, b.first, advance)
        addr, actual, diff = p.var(), p.var(), p.var()
        p.add(addr, self.tokens + 1, b.first)
        p.read(actual, b.ram, addr)

        link = self.head.link
        scan, skip, ok, keep = [p.label() for _ in range(4)]
        i, parent, pos, src, dst, tok = [p.var() for _ in range(6)]
        p.add(i, self.node, 1)
        p.mark(scan)
        p.add(pos, self.origin, i)
        p.add(addr, b.last, 1)
        p.le(addr, pos, advance)
        p.add(addr, 16, i)
        p.read(parent, p.tree, addr)
        p.sub(diff, parent, self.node)
        p.le(diff, -1, skip)
        p.le(1, diff, skip)
        p.read(tok, p.tree, i)
        p.sub(diff, actual, tok)
        p.le(diff, -1, skip)
        p.le(1, diff, skip)
        p.jump(ok)
        p.mark(skip)
        p.add(i, i, 1)
        p.jump(scan)
        p.mark(ok)
        p.set(self.node, i)
        p.add(b.first, b.first, 1)
        p.add(b.slot, b.slot, 1)
        p.le(pos, b.first, keep)
        p.scaled(src, 0, pos, 512)
        p.scaled(dst, 0, b.first, 512)
        for layer in range(52):
            bank = link.graph.bank(layer)
            kv, off, stride = link.memory(0, bank.base, bank.count, bank.stride)
            assert off == 0 and stride == 512
            here = p.cursor
            Vector.copy(self.head, 512, kv, src, kv, dst)
            p.cursor = here
        # A topological row number is never below its depth, so moving
        # toward the front cannot overwrite a future accepted child.
        p.scaled(src, 0, pos, b.width)
        p.scaled(dst, 0, b.first, b.width)
        for tap in self.taps.values():
            here = p.cursor
            Vector.copy(self.head, b.width, tap, src, tap, dst)
            p.cursor = here
        p.mark(keep)
        p.scaled(b.offset, 0, i, b.width)
        normal = p.label()
        p.le(self.head.at, -1, normal)
        p.scaled(self.head.at, 0, i, self.head.rows)
        p.mark(normal)
        p.jump(self.restore)
