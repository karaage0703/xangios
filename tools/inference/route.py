"""Keep aligned groups in their private banks through Q/K normalization."""

from copy import copy

from . import norm, output
from .history import MAX_HISTORY


def connect(front, i):
    link = front.link
    batch = front.batch
    p = link.p
    graph = link.graph
    if not getattr(graph, "group_residuals", False) or front.rows != [
        256,
        256,
        4096,
        4096,
    ]:
        return
    _, routes, layout = graph.front_regions[i]
    _, k, q, g = routes
    kargs = norm.match(graph, k + 2)
    qargs = norm.match(graph, q + 2)
    args = graph.reductions.get(q + 6)
    if (
        not args
        or not kargs
        or not qargs
        or kargs[:2] != (2, layout[2])
        or qargs[:2] != (32, layout[3])
    ):
        return
    layer, bank, x, y, _ = args
    stop = g + 2
    if (
        stop not in graph.out_regions
        or graph.labels["end", layer] != g
        or x != layout[3]
        or graph.out_regions[stop][0] != y
        or not output.matches(graph, stop, graph.out_regions[stop])
        or any(stop <= j < stop + 6 for j in (*batch.ends, *graph.labels.values()))
    ):
        return
    kv, off, stride = link.memory(0, bank.base, bank.count, bank.stride)
    if off or stride != 512 or batch.count not in (16, 32):
        return
    # Normalization needs a private coefficient word after each head.
    if batch.width < 32 * 129 or graph.cache.span != 512:
        return
    saved = p.cursor
    target = link.bridge_out
    skip = p.label()
    delta, slot = p.var(), p.var()
    p.le(batch.first, 0, skip)
    p.le(min(MAX_HISTORY, graph.length, bank.count), batch.last, skip)
    if graph.cache.local[layer] and graph.length > graph.cache.window:
        p.sub(slot, batch.slot, batch.first)
        p.le(1, slot, skip)
        p.le(slot, -1, skip)
    p.sub(delta, batch.last, batch.first)
    value, key, query, gate = front.outputs
    for size in range(16, batch.count + 1, 16):
        other = p.label()
        # Front.prepare repeats a live input in private scratch up to
        # 16 rows. Normalize those copies but only commit real KV pairs.
        p.le(delta, front.threshold - 2 if size == 16 else size - 2, other)
        p.le(size, delta, other)
        scratch = p.cursor
        for data, heads, lut in [(key, 2, kargs[3]), (query, 32, qargs[3])]:
            worker, done = p.label(), p.label()
            p.launch(worker)
            p.jump(done)
            p.mark(worker)
            work = copy(link)
            work.ports = [data, *link.ports[1:]]
            norm.emit(work, size * heads, 0, size * heads * 128, lut)
            p.mark(done)
            p.cursor = scratch
        front.copy(size * 4096, query, 0, target.query, 0)
        front.copy(size * 4096, gate, 0, target.gate, 0)
        j, addr, src = p.var(), p.var(), p.var()
        loop = p.label()
        p.set(j, 0)
        p.scaled(addr, 0, batch.first, 512)
        p.mark(loop)
        p.scaled(src, 0, j, 256)
        for bankid in (key, value):
            front.copy(256, bankid, src, kv, addr)
            p.add(addr, addr, 256)
        p.add(j, j, 1)
        p.le(j, delta, loop)
        p.jump(batch.prepared.setdefault(stop, p.label()))
        p.mark(other)
        p.cursor = scratch
    p.mark(skip)
    p.cursor = saved
