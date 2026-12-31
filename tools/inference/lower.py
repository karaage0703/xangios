"""Lower a static transfer plan to forward programs. There are no frames in XSI1.

Loop counters, offsets, indexed addresses and both alternatives of each branch
are operands of SUBLEQ. Independent rows or cells may run in parallel.
"""

from struct import unpack_from

from .core import POS, C, read, write
from .kernels import Code
from .ports import HALT, LANE, LANES, MODE, REQUEST, Assembler, Reg, src

# One contiguous slice of the projection lookup table per pass.
TILE = 512


def independent(name, n, m, reads, writes):
    """Only split a pointwise multiply with no cross-cell dependencies."""
    if (
        name not in ("mul16", "mul20")
        or n != 32
        or m not in (64, 128)
        or len(writes) != 1
        or len(reads) not in (2, 3)
    ):
        return False
    target, dst, stride, step, index, count, scale = writes[0]
    if (target, stride, step, index, count, scale) != (9, 128, 1, -1, 0, 1):
        return False
    size = (n - 1) * stride + m

    def separate(start, extent):
        return start + extent <= dst or dst + size <= start

    # Input 0 is allowed to overlap exactly when each lane reads the
    # location it owns. Output rows are disjoint, including half rows.
    a, b = reads[-2:]
    if a != (0, 0, a[2], stride, 1, -1, 0, 1) or (
        a[2] != dst and not separate(a[2], size)
    ):
        return False
    if len(reads) == 2:
        return b == (1, 0, b[2], 1, 0, -1, 0, 1) and separate(b[2], n)
    # The other input is indexed into constant ROM by a shared RAM cell.
    selector = reads[0]
    return (
        selector == (17, 0, selector[2], 0, 0, -1, 0, 1)
        and separate(selector[2], 1)
        and b == (1, 1, b[2], 0, 1, 17, b[6], 128)
        and 0 < b[6] <= 2048
    )


class Linker:
    def __init__(self, p: Assembler, graph, ports, rom, *, parallel=True):
        self.p = p
        self.graph = graph
        self.ports = ports
        self.parallel = parallel
        # Generic streams can contain arbitrary table entries. Only a model
        # that owns every digit producer and consumer may elide these tables.
        self.scalar_digits = False
        self.rom = rom
        self.tables = {}
        self.partials = {}
        self.gains = {graph.rom.get(("gain", centered)) for centered in (False, True)}
        self.cache = {}
        # A bank per layer keeps every SUBLEQ address in signed 32 bits even
        # when the combined cache spans more than 2^32 words.
        for layer in range(len(graph.cache.local) if graph.tokens else 0):
            bank = graph.bank(layer)
            key = (bank.stride, bank.count)
            port = p.ram(0, bank.count * graph.cache.span)
            self.cache.setdefault(key, []).append((bank.base, port))

    def memory(self, port, base, count, scale):
        if port == 0:
            for start, bank in self.cache.get((scale, count), ()):
                if start <= base < start + self.graph.cache.span:
                    return bank, base - start, self.graph.cache.span
        return self.ports[port], base, scale

    def stages(
        self,
        prefill,
        last,
        *,
        text_stop=None,
        batch_size=1,
        draft_batch=1,
        proposal_tree=False,
        vocab=None,
        tok=None,
    ):
        p = self.p
        self.scalar_digits = (
            self.parallel
            and batch_size >= 16
            and getattr(self.graph, "scalar_digits", False)
        )
        batch = None
        if batch_size > 1:
            from .prefill import Batch

            batch = Batch(p, self.graph, self.ports[0], prefill, batch_size)
        draft = None
        if draft_batch != 1:
            from .draft import Draft

            if not batch or not 2 <= draft_batch <= min(16, batch_size) or not vocab:
                raise ValueError("invalid draft batch or vocabulary")
            kind = Draft
            if proposal_tree:
                from .tree import Tree

                kind = Tree
            draft = batch.draft = kind(batch, self.graph, last, draft_batch, vocab, tok)
        output = None
        front = None
        vector = None
        if (
            batch
            and self.parallel
            and batch_size >= 8
            and getattr(self.graph, "vector_regions", None)
        ):
            from .group import STAGES, Vector, matches

            vector = Vector(self, batch, batch.width, self.graph.vector_width)
            if self.scalar_digits and getattr(self.graph, "front_regions", None):
                from .front import Front

                front = Front(vector)
                self.bridge_source = vector.src
                from .output import Output
                from .output import matches as out_match

                output = Output(vector)
                self.bridge_out = output
        if draft:
            from .head import projection

            draft.head = projection(self, draft, vector)
        broadcasts = {a + 3 for a in self.graph.front_regions} if front else set()
        blob = self.graph.wire()
        offset = 56 + 16 * len(self.graph.names)
        labels = [p.label() for _ in range(len(self.graph.stages) + 1)]
        scratch = p.cursor
        skip = 0
        boundaries = set(self.graph.labels.values())
        if batch is not None:
            from . import fusion

            boundaries.update(batch.ends)
        for i in range(len(labels) - 1):
            p.cursor = scratch
            advancing = i == self.graph.labels.get("advance")
            checked = p.label() if draft and advancing else labels[i]
            if text_stop is not None and advancing:
                # Only the projection falls through here. Prefill jumps to
                # labels[i] and must not inspect ungenerated IDs. Retain the
                # count requested by fixed-length ID clients.
                position, addr, token = p.var(), p.var(), p.var()
                p.le(Reg(MODE), 0, checked)
                p.read(position, self.ports[0], POS)
                p.add(addr, self.graph.tokens + 1, position)
                p.read(token, self.ports[0], addr)
                p.le(token, text_stop - 1, checked)
                p.le(text_stop + 1, token, checked)
                # position - (input_count - 2) includes the terminator.
                p.sub(addr, position, prefill)
                p.sub(Reg(REQUEST), addr, 1)
                p.jump(labels[-1])
                p.cursor = scratch
            if draft and advancing:
                p.mark(checked)
                draft.verify(labels[i])
                p.cursor = scratch
            p.mark(labels[i])
            if batch is not None:
                if front and i in self.graph.front_regions:
                    batch.boundary(i, front, self.graph.front_regions[i])
                    front.resume()
                    p.le(1, front.flag, labels[i + 3])
                elif (
                    output
                    and i in self.graph.out_regions
                    and out_match(self.graph, i, self.graph.out_regions[i])
                    and not any(i <= k < i + 6 for k in boundaries)
                ):
                    batch.boundary(i, output, (i, self.graph.out_regions[i]))
                    output.resume(labels[i + 6])
                elif (
                    vector
                    and i in self.graph.vector_regions
                    and matches(
                        self.graph,
                        self.graph.vector_regions[i],
                        batch.width,
                        vector.hidden,
                    )
                    and not any(i <= k < i + STAGES for k in boundaries)
                ):
                    region = self.graph.vector_regions[i]
                    batch.boundary(i, vector, region)
                    vector.resume(region, labels[i + STAGES])
                else:
                    batch.boundary(i)
                if proposal_tree and i in draft.taps:
                    draft.save(i, batch.ram, False)
                if i in broadcasts:
                    pos = p.var()
                    p.read(pos, self.ports[0], POS)
                    p.le(1, pos, labels[i + 2])
                if front and i in front.after and i - 1 not in self.graph.front_regions:
                    p.le(1, front.flag, labels[front.after[i]])
                p.cursor = scratch
            slot, n, m, ni, no, every, jump, *init = unpack_from("<31i", blob, offset)
            offset += 124
            reads = [unpack_from("<8i", blob, offset + 32 * k) for k in range(ni)]
            offset += 32 * ni
            writes = [unpack_from("<7i", blob, offset + 28 * k) for k in range(no)]
            offset += 28 * no
            name = self.graph.names[slot]
            if i < skip:
                continue
            if draft and draft.head and i == draft.head.start:
                draft.head.collect(labels)
                p.cursor = scratch
            if name == "squares21" and self.parallel and n == 1:
                from .wide import match

                region = match(self.graph, i)
                if region and not any(i < k < i + 3 for k in boundaries):
                    skip = i + 3
                    self.squares(name, m, *region, init, wide_post=True)
                    continue
            if batch and self.parallel and i in getattr(self.graph, "reductions", {}):
                from .history import emit

                args = self.graph.reductions[i]
                skip = self.graph.labels["end", args[0]]
                stop = skip + 2
                if (
                    output
                    and stop in self.graph.out_regions
                    and self.graph.out_regions[stop][0] == args[3]
                    and self.graph.out_regions[stop][4] == 4096
                    and out_match(self.graph, stop, self.graph.out_regions[stop])
                    and not any(stop <= k < stop + 6 for k in boundaries)
                ):
                    output.capture(args, labels[skip])
                worker = p.label()
                p.launch(worker)
                p.jump(labels[skip])
                p.mark(worker)
                emit(self, *args)
                continue
            if batch is not None and self.parallel and name == "squares21":
                from . import norm

                args = norm.match(self.graph, i)
                if args and not any(i < k < i + 4 for k in boundaries):
                    skip = i + 4
                    worker = p.label()
                    p.launch(worker)
                    p.jump(labels[skip])
                    p.mark(worker)
                    norm.emit(self, *args)
                    continue
            if batch is not None and self.parallel and name in ("mul15", "mul20"):
                from . import join

                region = join.match(self.graph, i)
                if region and not any(i < k < i + region[0] for k in boundaries):
                    skip = i + region[0]
                    worker = p.label()
                    p.launch(worker)
                    p.jump(labels[skip])
                    p.mark(worker)
                    join.emit(self, region[1])
                    continue
            if batch is not None and self.parallel and name in ("mul16", "difference"):
                region = fusion.match(self.graph, i)
                if region and not any(i < k < i + region[0] for k in boundaries):
                    skip = i + region[0]
                    worker = p.label()
                    p.launch(worker)
                    p.jump(labels[skip])
                    p.mark(worker)
                    fusion.emit(self, region[1])
                    continue
            if jump >= 0:
                if reads[0][2] == POS:
                    if name == "advance":
                        init[1] = last
                    elif init[2] == self.graph.labels.get("advance"):
                        init[1] = prefill
                init[2], init[3] = labels[init[2]], labels[init[3]]
            if (
                batch is not None
                and jump == -1
                and self.grouped(name, n, m, reads, writes, init, every)
            ):
                continue
            wide = (
                batch is not None
                and every
                and jump == -1
                and independent(name, n, m, reads, writes)
            )
            # A token selects one row of a potentially multi-GB medium.
            # The serial SUBLEQ lane can read that row from the mapped
            # image without staging the entire vocabulary at every fork.
            indexed_row = (
                batch is not None
                and name == "move"
                and m == 1
                and any(
                    port >= 2
                    and stride == 1
                    and index >= 0
                    and scale == n
                    and count > 1
                    for _, port, _, stride, _, index, count, scale in reads
                )
            )
            if indexed_row:
                from .cells import shape

                indexed_row = not shape(
                    self, name, n, m, reads, writes, init, every, jump
                )
            if self.parallel and (wide or n >= 128) and not indexed_row:
                worker = p.label()
                p.launch(worker)
                p.jump(labels[i + 1])
                p.mark(worker)
                if wide:
                    self.columns(name, n, m, reads, writes, init)
                else:
                    self.rows(name, n, m, reads, writes, init, every, jump)
                p.jump(HALT)
            else:
                self.rows(name, n, m, reads, writes, init, every, jump)
        p.mark(labels[-1])
        p.cursor = scratch

    def grouped(self, name, n, m, reads, writes, init, every):
        """Pack disjoint transfers into existing 24-cell SUBLEQ slots."""
        if self.parallel and name == "argmax" and n == 1 and not every and m >= 1024:
            from .fusion import INIT

            check = INIT.copy()
            check[2] = -C
            g = self.graph
            start = reads[0][2]
            if (
                0 <= start <= 0x7FFFFFFF - m
                and 0 <= g.tokens < 0x7FFFFFFF - g.length
                and reads == [read(0, start, 0, 1)]
                and init == check
                and writes
                == [
                    write(4, g.tokens + 1, selector=POS, count=g.length),
                    write(2, g.score),
                ]
            ):
                p = self.p
                begin, skip, done = self.single()
                self.rows(name, n, m, reads, writes, init, every, -1)
                self.retire(
                    begin,
                    skip,
                    done,
                    m,
                    6,
                    start,
                    POS,
                    g.tokens + 1,
                    0,
                    g.score,
                    g.length,
                )
                return True
        if (
            self.parallel
            and name in ("squares16", "squares20", "squares21")
            and not every
            and n == 1
            and m >= 1024
            and m % 128 == 0
            and len(reads) == len(writes) == 1
            and reads == [(0, 0, reads[0][2], 0, 1, -1, 0, 1)]
            and writes == [write(9, writes[0][1])]
            and init == [0] * 18 + [-C, 0, C, -1, 1, 0]
            and 0 <= reads[0][2] <= self.graph.scratch - m
            and 0 <= writes[0][1] < self.graph.scratch
        ):
            self.squares(name, m, reads[0][2], writes[0][1], init)
            return True
        if (
            self.parallel
            and name == "move"
            and m == 1
            and n >= 128
            and not every
            and len(reads) == len(writes) == 1
            and init[23] == 0
        ):
            base = reads[0][2]
            _, dst, _, _, selector, count, stride = writes[0]
            bank, start, span = self.memory(0, dst, count, stride)
            if (
                0 <= selector < self.graph.scratch
                and 0 <= base <= self.graph.scratch - n
                and reads == [(0, 0, base, 1, 0, -1, 0, 1)]
                and writes
                == [write(0, dst, selector=selector, count=count, scale=stride)]
                and bank != self.ports[0]
                and 0 <= start <= span - n
                and 0 < count * span <= 0x7FFFFFFF
            ):
                from .group import Vector

                v = self.p.var()
                self.p.read(v, self.ports[0], selector)
                at = self.index(start, v, count, span)
                Vector.copy(self, n, self.ports[0], base, bank, at)
                return True
        if m != 128 or len(writes) != 1 or not reads:
            return False
        dst = writes[0][1]
        p = self.p
        ram = self.ports[0]
        start = reads[-1][2]
        if (
            name == "sum"
            and not every
            and n == 32
            and reads == [(0, 0, start, 128, 1, -1, 0, 1)]
            and writes == [write(1, dst)]
            and min(start, dst) >= 0
            and max(start + n * m, dst + n) <= self.graph.scratch
        ):
            # Preserve the original order, including negation of INT_MIN
            # and intermediate overflows. Each block adds sixteen cells.
            step = Code()
            for k in range(16):
                step.add(k, 16)
            key = p.code(("sum", 16), step)
            for row in range(n):
                for j in range(0, m, 16):
                    base = start + row * m + j
                    inputs = [(k, ram, ~(base + k)) for k in range(16)]
                    if not j:
                        inputs.append(src(16, init[1]))
                    outputs = [(16, ram, ~(dst + row))] if j + 16 == m else []
                    p.emit(key, inputs, outputs, base=0)
            return True
        if (
            name != "move"
            or not every
            or init[23] != 0
            or n != 16
            or len(reads) != 2
            or writes != [write(0, dst, 128, 1)]
            or dst < 0
            or dst + n * m > self.graph.scratch
        ):
            return False
        selector = reads[0][2]
        count, stride = reads[1][-2:]
        if (
            reads[0] != (17, 0, selector, 0, 0, -1, 0, 1)
            or reads[1] != (0, 0, start, 0, 1, 17, count, stride)
            or selector < 0
            or dst <= selector < dst + n * m
        ):
            return False
        bank, base, scale = self.memory(0, start, count, stride)
        if (
            bank == ram
            or base < 0
            or base + m > scale
            or count <= 0
            or count * scale > 0x7FFFFFFF
        ):
            return False
        # Fetch eight columns once. One output pin per destination
        # replicates the group across all 16 disjoint rows.
        slot = p.var()
        p.read(slot, ram, selector)
        first = self.index(base, slot, count, scale)
        step = Code()
        for k in range(8):
            p.add(Reg(8 + k), first, k)
            step.sub(16, 8 + k)
        key = p.code(("advance", 8), step)
        for j in range(0, m, 8):
            inputs = [(k, bank, 8 + k) for k in range(8)]
            outputs = [
                (k, ram, ~(dst + row * m + j + k)) for row in range(n) for k in range(8)
            ]
            # Don't advance the last group beyond the end of the bank.
            p.emit(key, inputs + [src(16, -8 if j + 8 < m else 0)], outputs, base=0)
        return True

    def single(self):
        p = self.p
        worker, skip, done = (p.label() for _ in range(3))
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        begin = len(p.blocks)
        p.le(1, Reg(LANE), skip)
        return begin, skip, done

    def retire(self, begin, skip, done, n, kind, a, b, c, bank, score, length):
        p = self.p
        p.mark(skip)
        p.jump(HALT)
        p.mark(done)
        if not hasattr(p, "cells"):
            p.cells = {}
        p.cells[begin] = (
            len(p.blocks),
            self.ports[0],
            self.ports[0],
            n,
            begin,
            kind,
            a,
            b,
            c,
            score,
            bank,
            length,
            0,
        )

    def squares(self, name, width, offset, dst, init, *, wide_post=False):
        """Keep each partial sum intact until the last carry."""
        p = self.p
        # The post-projection worker carries into cell 11 after each
        # square. Other reductions retain their two-cell representation.
        count = width // 16
        key = (count, wide_post)
        if key not in self.partials:
            self.partials[key] = p.ram(0, (3 if wide_post else 2) * count)
        bank = self.partials[key]
        if wide_post:
            from . import wide

            high = p.var()
            name = p.code("wide_square", wide.square())
        worker, join = p.label(), p.label()
        p.launch(worker)
        p.jump(join)
        p.mark(worker)
        begin = len(p.blocks)
        i, pos, low = (p.var() for _ in range(3))
        loop, end = p.label(), p.label()
        p.set(i, Reg(LANE))
        p.mark(loop)
        p.le(count, i, end)
        p.scaled(pos, offset, i, 16)
        p.add(low, i, count)
        if wide_post:
            p.add(high, low, count)
        p.emit("move", [src(j, value) for j, value in enumerate(init)], base=0)
        for j in range(16):
            outputs = [(9, bank, i.i), (10, bank, low.i)] if j == 15 else []
            if wide_post and j == 15:
                outputs.append((11, bank, high.i))
            p.emit(name, [(0, self.ports[0], pos.i)], outputs, base=0)
            if j < 15:
                p.add(pos, pos, 1)
        p.add(i, i, Reg(LANES))
        p.jump(loop)
        p.mark(end)
        p.jump(HALT)
        p.mark(join)
        if not hasattr(p, "norms"):
            p.norms = {}
        p.norms[begin] = (
            len(p.blocks),
            self.ports[0],
            bank,
            count,
            offset,
            0,
            -29 if wide_post else -int(name[-2:]),
        )
        if wide_post:
            from .wide import fold

            fold(self, bank, count, dst)
            return
        begin, skip, done = self.single()
        step = Code()
        for j in range(8):
            step.add(j, 16)
            step.add(j + 8, 17)
            step.reduce(17, 16)
        key = p.code(("partials", 8), step)
        for j in range(0, count, 8):
            inputs = [(k, bank, ~(j + k)) for k in range(8)]
            inputs += [(8 + k, bank, ~(j + k + count)) for k in range(8)]
            if j == 0:
                inputs += [src(k, init[k]) for k in range(16, 24)]
            outputs = [(16, self.ports[0], ~dst)] if j + 8 == count else []
            p.emit(key, inputs, outputs, base=0)

        self.retire(begin, skip, done, count, 7, 0, 0, dst, bank, 0, 0)

    def columns(self, name, n, m, reads, writes, init):
        p = self.p
        # k = row * m + col. SUBLEQ extracts the bits of row from
        # largest to smallest. The remainder is the column.
        k, row, col = p.var(), p.var(), p.var()
        loop, done = p.label(), p.label()
        p.set(k, Reg(LANE))
        p.mark(loop)
        p.le(n * m, k, done)
        p.set(col, k)
        p.set(row, 0)
        for b in reversed(range((n - 1).bit_length())):
            skip = p.label()
            step = 1 << b
            p.le(col, m * step - 1, skip)
            p.sub(col, col, m * step)
            p.add(row, row, step)
            p.mark(skip)
        p.emit("move", [src(i, x) for i, x in enumerate(init)], base=0)

        def cursor(base, stride, step):
            if stride == m and step == 1:
                addr = p.var()
                p.add(addr, base, k)
                return addr
            if stride:
                addr = p.var()
                p.scaled(addr, base, row, stride)
                base = addr
            if step:
                addr = p.var()
                p.scaled(addr, base, col, step)
                base = addr
            return base

        for cell, port, base, stride, step, index, count, scale in reads:
            bank, base, scale = self.memory(port, base, count, scale)
            addr = self.index(
                cursor(base, stride, step),
                Reg(index) if index >= 0 else None,
                count,
                scale,
            )
            p.read(Reg(cell), bank, addr)
        p.emit(name, base=0)
        for cell, base, stride, step, *_ in writes:
            p.write(self.ports[0], cursor(base, stride, step), Reg(cell))
        p.add(k, k, Reg(LANES))
        p.jump(loop)
        p.mark(done)

    def index(self, base, index, count, scale):
        if index is None:
            return base
        p = self.p
        p.require(0, index)
        p.require(index, count - 1)
        dest = p.var()
        p.scaled(dest, base, index, scale)
        return dest

    def rows(self, name, n, m, reads, writes, init, every, jump):
        p = self.p
        if name == "digits" and self.scalar_digits:
            base = writes[0][1] - 127
            if (
                m != 128
                or not every
                or jump != -1
                or len(reads) != 1
                or reads[0] != read(0, reads[0][2])
                or writes
                != [write(2, base + 127, 256, -1), write(3, base + 128, 256, 1)]
            ):
                raise ValueError("unrecognized digit table producer")
            return self.rows("move", n, 1, reads, [write(0, base)], init, False, -1)
        from .cells import shape

        region = shape(self, name, n, m, reads, writes, init, every, jump)
        pc = len(p.blocks)
        self.ordinary(name, n, m, reads, writes, init, every, jump)
        if region and len(self.ports) > 1 and self.ports[1] is not None:
            if not hasattr(p, "cells"):
                p.cells = {}
            kernel = next(
                i for i in range(pc, len(p.blocks)) if p.blocks[i][:2] == (name, 0)
            )
            p.cells[pc] = (
                len(p.blocks) + 1,
                self.ports[0],
                self.ports[1],
                n,
                kernel,
                *region,
            )

    def ordinary(self, name, n, m, reads, writes, init, every, jump):
        p = self.p
        # Only split the standard projection with private, disjoint partial
        # sums. Other stages and incomplete slices keep the single-pass path.
        tiled = (
            name == "fold"
            and not every
            and jump == -1
            and n >= 128
            and m > TILE
            and m % TILE == 0
            and len(reads) == 5
            and self.ports[reads[0][1]] != self.ports[0]
            and len(writes) == 2
            and writes == [write(5, writes[0][1]), write(6, writes[1][1])]
            and writes[0][1] + n <= writes[1][1]
            and writes[1][1] + n <= reads[3][2]
        )
        if tiled:
            # Keep the same lane assignment across slices. Each lane owns
            # rows lane + k*lanes and visits each row's columns in order.
            column, high, low = p.var(), p.var(), p.var()
            p.set(column, 0)
            p.set(high, -reads[3][2] - 255)
            p.set(low, -reads[3][2])
            chunk = p.label()
            p.mark(chunk)
        row = 0
        if n > 1:
            row = p.var()
            loop, end = p.label(), p.label()
            p.set(row, Reg(LANE))
            p.mark(loop)
            p.le(n, row, end)
        # Set the 24 input pins from fixed cells or controller registers.
        p.emit("move", [src(i, x) for i, x in enumerate(init)], base=0)

        def cursor(base, stride, step):
            if n == 1 or stride == 0:
                if not step or m == 1:
                    return base
                pos = p.var()
                p.set(pos, base)
            else:
                pos = p.var()
                p.scaled(pos, base, row, stride)
            return pos

        destinations = []
        for cell, base, stride, step, selector, count, scale in writes:
            bank, base, scale = self.memory(0, base, count, scale)
            dest = cursor(base, stride, step)
            if selector != -1:
                reg = p.var()
                p.read(reg, self.ports[0], selector)
                dest = self.index(dest, reg, count, scale)
            destinations.append((cell, bank, dest, step))
        if name == "fold":
            if tiled:
                resume = p.label()
                p.le(column, 0, resume)
                for cell, bank, pos, _ in destinations:
                    p.read(Reg(cell), bank, pos)
                p.mark(resume)
                self.stream(row, m, reads, tile=(column, high, low))
            else:
                self.stream(row, m, reads)
        else:
            sources = []
            for cell, port, base, stride, step, index, count, scale in reads:
                bank, base, scale = self.memory(port, base, count, scale)
                sources.append(
                    (cell, bank, cursor(base, stride, step), step, index, count, scale)
                )
            if m > 1:
                remaining = p.var()
                p.set(remaining, m)
                inner = p.label()
                p.mark(inner)
            for cell, bank, pos, step, index, count, scale in sources:
                addr = self.index(
                    pos, Reg(index) if index != -1 else None, count, scale
                )
                p.read(Reg(cell), bank, addr)
            # The gain ROM marks non-finite or out-of-range BF16 entries
            # with C. Reject them before they can become hidden states.
            if (
                name == "move"
                and reads
                and reads[-1][1] == 1
                and reads[-1][2] in self.gains
            ):
                p.require(Reg(reads[-1][0]), C - 1)
            if name == "argmax":
                # Keep the score above the sentinel and the subtraction
                # within the signed domain used by the first-maximum proof.
                p.require(1 - C, Reg(0))
                p.require(Reg(0), C - 1)
            p.emit(name, base=0)
            if every:
                for cell, bank, pos, step in destinations:
                    p.write(bank, pos, Reg(cell))
            if m > 1:
                for _, _, pos, step, *_ in sources + (destinations if every else []):
                    if step:
                        p.sub(pos, pos, -step)
                p.sub(remaining, remaining, 1)
                p.le(1, remaining, inner)
        if not every:
            for cell, bank, pos, _ in destinations:
                p.write(bank, pos, Reg(cell))
        if jump >= 0:
            nxt = p.var()
            p.read(nxt, self.ports[0], jump)
            p.jump(nxt)
        if n > 1:
            p.add(row, row, Reg(LANES))
            p.jump(loop)
            p.mark(end)

        if tiled:
            p.add(column, column, TILE)
            p.sub(high, high, 256 * TILE)
            p.sub(low, low, TILE if self.scalar_digits else 256 * TILE)
            p.le(column, m - 1, chunk)

    def stream(self, row, width, reads, *, tile=None):
        # Specialize the hot five-load pattern. The first program addresses
        # both digit lookups, the second accumulates and selects the next PC.
        p = self.p
        port = reads[0][1]
        table = reads[3][2]
        if reads != [
            (0, port, 0, width, 1, -1, 0, 1),
            (1, 1, reads[1][2], 0, 0, 0, 65536, 1),
            (2, 1, reads[2][2], 0, 0, 0, 65536, 1),
            (3, 0, table, 0, 256, 1, 256, 1),
            (4, 0, table, 0, 256, 2, 256, 1),
        ]:
            raise ValueError("unrecognized fold inputs")
        for entry in reads[1:3]:
            start = entry[2]
            if start not in self.tables:
                self.tables[start] = p.bank(
                    1, 65536, self.rom[4 * start : 4 * (start + 65536)]
                )
        hi, lo = (self.tables[a[2]] for a in reads[1:3])
        column, high, low = tile if tile else (0, -table - 255, -table)
        p.scaled(Reg(24), column, row, width)
        begin, done = p.label(), p.label()
        # Two address cursors are kept negated for subtraction.
        p.emit(
            "move",
            [
                src(k, v)
                for k, v in {
                    25: high,
                    26: low,
                    30: 255,
                    31: 256,
                    32: 1,
                    33: -1,
                    47: 0,
                    7: TILE if tile else width,
                    8: begin,
                    9: done,
                }.items()
            ],
        )
        p.mark(begin)
        if self.scalar_digits:
            from .direct import emit

            emit(self, port, hi, lo)
            p.mark(done)
            return
        a = Code()
        a.sub(6, 4, valid := a.label())
        # Invalid digit 256 maps to address -1 and traps at the RAM port.
        a.clear(4)
        a.sub(8, 4)
        a.jump(finish := a.label())
        a.mark(valid)
        a.sub(1, 4)
        a.sub(2, 5)
        a.sub(9, 0)
        a.sub(7, 1)
        a.sub(7, 2)
        a.mark(finish)
        p.emit(
            p.code("address_digits", a),
            [(27, self.ports[port], 24), (28, hi, 27), (29, lo, 27)],
        )
        b = Code()
        b.sub(3, 5)
        b.sub(4, 6)
        b.sub(22, 7, exit_loop := b.label())
        b.jump(finish := b.label())
        b.mark(exit_loop)
        b.copy(9, 8)
        b.mark(finish)
        p.emit(
            p.code("fold_loop", b),
            [(3, self.ports[0], 28), (4, self.ports[0], 29)],
            target=Reg(8),
            base=0,
        )
        p.mark(done)
