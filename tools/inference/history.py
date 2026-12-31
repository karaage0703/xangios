"""Emit one independent checked SUBLEQ worker for each head of a running reduction."""

from .core import POS, SLOT
from .fusion import INIT, apart
from .ports import HALT, LANE, LANES, REG, Reg, src

MAX_HISTORY = 1024


def emit(link, layer, bank, q, output, gain, sequence=None):
    p, graph = link.p, link.graph
    ram, rom = link.ports[:2]
    kv, offset, stride = link.memory(0, bank.base, bank.count, bank.stride)
    if (
        offset
        or stride != 512
        or bank.count <= 0
        or kv == ram
        or not apart(graph.scratch, (POS, 1), (SLOT, 1), (q, 4096), (output, 4096))
    ):
        raise ValueError("invalid 32-head reduction layout")
    local = graph.cache.local[layer]
    ring = local and graph.length > graph.cache.window
    query_bank = result_bank = ram
    limit = 0
    origin = -1
    if sequence:
        query_bank, result_bank, limit, begin = sequence
        if not 1 <= limit <= min(64, bank.count):
            raise ValueError("invalid sequence capacity")
        origin = begin.i
        ring = False
        q = output = 0
    first_pc = len(p.blocks)
    head, pos, slot, first, hist, dist, past, group, column, total, lse = [
        p.var() for _ in range(11)
    ]
    loop, done, scan, raw, seed, more, step = [p.label() for _ in range(7)]
    if sequence:
        linear, span = p.var(), p.var()
        p.read(pos, ram, POS)
        p.require(0, begin)
        p.require(pos, min(MAX_HISTORY, graph.length, bank.count) - 1)
        p.sub(span, pos, begin)
        p.require(1, span)
        p.require(span, limit - 1)
        # The original graph seeds position zero without reading Q.
        skip, ready = p.var(), p.label()
        p.set(skip, 1)
        p.le(begin, 0, ready)
        p.set(skip, 0)
        p.add(span, span, 1)
        p.mark(ready)
        p.scaled(span, 0, span, 32)
        p.set(linear, Reg(LANE))
        p.mark(loop)
        p.le(span, linear, done)
        p.set(head, linear)
        p.add(pos, begin, skip)
        more_heads, ready = p.label(), p.label()
        p.mark(more_heads)
        p.le(head, 31, ready)
        p.sub(head, head, 32)
        p.add(pos, pos, 1)
        p.jump(more_heads)
        p.mark(ready)
    else:
        p.set(head, Reg(LANE))
        p.mark(loop)
        p.le(32, head, done)
        p.read(pos, ram, POS)
        p.require(0, pos)
        p.require(pos, graph.length - 1)
    p.set(first, 0)
    if ring:
        p.read(slot, ram, SLOT)
        p.require(0, slot)
        p.require(slot, bank.count - 1)
        covered = p.label()
        p.le(pos, bank.count - 1, covered)
        p.sub(first, pos, bank.count - 1)
        p.mark(covered)
    p.set(hist, first)
    p.set(group, 0)
    low = p.label()
    p.le(head, 15, low)
    p.set(group, 128)
    p.mark(low)
    start = p.var()
    if sequence:
        # KV and rotation use absolute positions. Q and results are block-local.
        p.sub(start, pos, begin)
        p.scaled(start, head, start, 32)
        p.scaled(start, 0, start, 128)
    else:
        p.scaled(start, 0, head, 128)

    def add(a, b):
        v = p.var()
        p.add(v, a, b)
        return v

    def get(port, base, index):
        v = p.var()
        p.read(v, port, add(base, index))
        return v

    def arithmetic(op, a, b, result=1, constants=()):
        init = [a, b] + INIT[2:]
        for index, value in constants:
            init[index] = value
        v = p.var()
        p.emit(
            op, [src(j, x) for j, x in enumerate(init)], [(v.i, REG, result)], base=0
        )
        return v

    # Each head owns 128 output cells. The selected bank stores two
    # 128-cell keys followed by two values per position. Visit them in
    # causal order and seed from the first visible value, including wrap.
    if sequence and hasattr(p, "tree"):
        treebase, ix, ridx = p.var(), p.var(), p.var()
        usual = p.label()
        p.le(p.active, 0, usual)
        p.sub(ix, pos, begin)
        p.scaled(treebase, 48, ix, 16)
        p.add(ix, 32, ix)
        p.read(ridx, p.tree, ix)
        p.add(pos, begin, ridx)
        p.mark(usual)
    p.mark(scan)
    if local:
        p.sub(dist, pos, hist)
    if ring:
        p.sub(past, slot, dist)
        positive = p.label()
        p.le(0, past, positive)
        p.add(past, past, bank.count)
        p.mark(positive)
    else:
        p.set(past, hist)
    if sequence and hasattr(p, "tree"):
        usual = p.label()
        p.le(p.active, 0, usual)
        p.sub(ix, hist, begin)
        p.le(ix, -1, usual)
        p.add(ix, treebase, ix)
        p.read(ridx, p.tree, ix)
        p.add(past, begin, ridx)
        p.mark(usual)
    base = add(link.index(0, past, bank.count, 512), group)
    if local:
        trig = link.index(0, dist, bank.count, 128)
    p.set(total, 0)
    p.set(column, 0)
    p.mark(raw)
    index = add(start, column)
    query = get(query_bank, q, index)
    if local:
        c = add(trig, column)
        a = arithmetic("mul16", query, get(rom, graph.rom["cos"], c), 9)
        peer = add(index, 64)
        lower = p.label()
        p.le(column, 63, lower)
        p.sub(peer, peer, 128)
        p.mark(lower)
        b = arithmetic(
            "mul16", get(query_bank, q, peer), get(rom, graph.rom["sin"], c), 9
        )
        query = arithmetic("sum", b, a)
    term = arithmetic("mul10", query, get(kv, base, column), 9)
    p.add(total, term, total)
    p.add(column, column, 1)
    p.le(column, 127, raw)
    score = arithmetic("mul16", total, gain, 9)
    p.le(hist, first, seed)
    delta = arithmetic("difference", lse, score)
    key = arithmetic("logistic", delta, 0, 2, ((3, 32768), (4, 65536)))
    p.require(0, key)
    p.require(key, 65536)
    high = arithmetic("maximum", score, lse)
    p.add(lse, get(rom, graph.rom["softplus"], key), high)
    factor = get(rom, graph.rom["sigmoid"], key)
    values = add(base, 256)
    dest = add(output, start)
    p.set(column, 0)
    p.mark(more)
    old = get(result_bank, dest, column)
    d = arithmetic("difference", old, get(kv, values, column))
    scaled = arithmetic("mul16", d, factor, 9)
    updated = arithmetic("sum", scaled, old)
    p.write(result_bank, add(dest, column), updated)
    p.add(column, column, 1)
    p.le(column, 127, more)
    p.jump(step)
    p.mark(seed)
    p.set(lse, score)
    p.set(column, 0)
    v = add(base, 256)
    out = add(output, start)
    copy = p.label()
    p.mark(copy)
    p.write(result_bank, add(out, column), get(kv, v, column))
    p.add(column, column, 1)
    p.le(column, 127, copy)
    p.mark(step)
    p.add(hist, hist, 1)
    p.le(hist, pos, scan)
    item = linear if sequence else head
    p.add(item, item, Reg(LANES))
    p.jump(loop)
    p.mark(done)
    p.jump(HALT)
    # Only labels inside this closed worker participate in its signature.
    if not hasattr(p, "histories"):
        p.histories = {}
    p.histories[first_pc] = (
        len(p.blocks),
        ram,
        rom,
        kv,
        q,
        output,
        gain,
        POS,
        SLOT,
        graph.length,
        bank.count,
        int(local),
        int(ring),
        query_bank,
        result_bank,
        limit,
        origin,
        *[graph.rom[k] for k in ("cos", "sin", "softplus", "sigmoid")],
    )
