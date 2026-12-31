"""Batch the residual and the next normalization between two row groups."""

from . import group, join, wide
from .core import C, Graph, read, write
from .fusion import INIT
from .kernels import Code
from .ports import HALT, LANE, LANES, REG, Reg, src


def connect(batch, i, v):
    from .front import Front
    from .output import Output

    if isinstance(v, Front):
        from .route import connect as route

        route(v, i)
        return
    if not v.link.scalar_digits or batch.count > 64:
        return
    graph = v.link.graph
    if not getattr(graph, "group_residuals", False):
        return
    start = i + (6 if isinstance(v, Output) else group.STAGES)
    end = start + 13
    if len(graph.stages) < end or any(start <= k < end for k in graph.labels.values()):
        return
    if isinstance(v, Output):
        region = graph.vector_regions.get(end)
        if not region or not group.matches(graph, region, batch.width, v.hidden):
            return
        if any(
            end <= k < end + group.STAGES for k in (*graph.labels.values(), *batch.ends)
        ):
            return
        target = region[0]
    else:
        if end not in graph.front_regions:
            return
        target = graph.front_regions[end][2][0]
    a = wide.match(graph, start)
    b = join.match(graph, start + 3)
    c = join.match(graph, start + 10)
    if not a or not b or not c or b[0] != 4 or c[0] != 3:
        return
    post, pre = b[1], c[1]
    n = batch.width
    if (
        post[:4] != ("mul20", n, *a)
        or post[-1] != batch.base
        or a[0] != v.region[1]
        or pre[:3] != ("mul15", n, batch.base)
        or pre[4] != target
        or any(t[6] not in v.link.gains for t in (post, pre))
    ):
        return
    check = Graph(graph.rom, graph.names)
    f = pre[3]
    check.stage("squares20", 1, n, [read(0, batch.base, 0, 1)], [write(9, f)])
    check.unary("index", f, f, 1, 9, wide.PARAMS)
    check.stage(
        "move",
        1,
        1,
        [read(1, f), read(0, graph.rom["pre"], 0, port=1, index=1, count=24576)],
        [write(0, f)],
    )
    if graph.stages[start + 7 : start + 10] != check.stages:
        return
    p = batch.p
    saved = p.cursor
    skip, worker = p.label(), p.label()
    count = p.var()
    p.sub(count, batch.last, batch.first)
    p.le(count, v.threshold - 2, skip)
    p.add(count, count, 1)
    p.launch(worker)
    carry = start + 7 in getattr(batch.draft, "taps", {})
    ready = batch.prepared.setdefault(end, p.label())
    after = p.label() if carry else ready
    p.jump(after)
    p.mark(worker)
    emit(
        v.link,
        count,
        batch.count,
        n,
        v.dst,
        batch.spill,
        v.link.bridge_source,
        post[5:7],
        pre[5:7],
    )
    if carry:
        p.mark(after)
        batch.draft.save(start + 7, batch.spill, True)
        p.jump(ready)
    p.mark(skip)
    p.cursor = saved


def emit(link, count, limit, n, values, state, dest, post, pre):
    p = link.p
    if not hasattr(link, "post_extra"):
        link.post_extra = p.table(link.graph.post_extension())
    if not hasattr(p, "bridges"):
        p.bridges = {}
    pc = len(p.blocks)
    rom = link.ports[1]
    pos, base, k, a, value, idx, gain, tmp, x, y = (p.var() for _ in range(10))
    hi, mid, lo = (p.var() for _ in range(3))
    loop, finish = p.label(), p.label()
    p.set(pos, Reg(LANE))
    p.mark(loop)
    p.le(count, pos, finish)
    p.scaled(base, 0, pos, n)
    step = Code()
    step.add(11, 15)
    step.add(9, 16)
    step.add(10, 17)
    step.reduce(17, 16)
    step.reduce(16, 15)
    merge = p.code("merge_one", step)
    for is_post, (port, lut) in [(True, post), (False, pre)]:
        if is_post:
            for d in (hi, mid, lo):
                p.set(d, 0)
        else:
            p.emit("move", [src(j, v) for j, v in enumerate(INIT)], base=0)
        p.set(k, 0)
        scan, stop = p.label(), p.label()
        p.mark(scan)
        p.le(n, k, stop)
        p.add(a, base, k)
        for j in range(16 if is_post else 1):
            pins = [(0, values if is_post else state, a.i)]
            if is_post and not j:
                pins.extend(src(q, INIT[q]) for q in range(1, 24))
            p.emit(
                p.code("wide_square", wide.square()) if is_post else "squares20",
                pins,
                base=0,
            )
            if j < 15 and is_post:
                p.add(a, a, 1)
        if is_post:
            p.emit(
                merge,
                [src(q, r) for q, r in enumerate([hi, mid, lo], 15)],
                [(r.i, REG, q) for q, r in enumerate([hi, mid, lo], 15)],
                base=0,
            )
        p.add(k, k, 16 if is_post else 1)
        p.jump(scan)
        p.mark(stop)

        def index(arg):
            pins = [src(q, wide.PARAMS.get(q, v)) for q, v in enumerate(INIT)]
            pins[0] = src(0, arg)
            p.emit("index", pins, [(idx.i, REG, 9)], base=0)

        if is_post:
            wide.coefficient(link, hi, mid, lo, value, idx)
        else:
            p.set(tmp, Reg(9))
            index(tmp)
            p.read(value, rom, link.index(link.graph.rom["pre"], idx, 24576, 1))

        def arithmetic(op, left, right):
            pins = [src(q, v) for q, v in enumerate([left, right, *INIT[2:]])]
            p.emit(op, pins, [(tmp.i, REG, 1 if op == "sum" else 9)], base=0)

        each, stop = p.label(), p.label()
        p.set(k, 0)
        p.mark(each)
        p.le(n, k, stop)
        p.add(a, base, k)
        p.read(x, values if is_post else state, a)
        arithmetic("mul20" if is_post else "mul15", x, value)
        p.read(y, link.ports[port], k)
        p.read(gain, rom, link.index(lut, y, 65536, 1))
        p.require(gain, C - 1)
        arithmetic("mul16", tmp, gain)
        if is_post:
            p.read(x, state, a)
            arithmetic("sum", tmp, x)
        p.write(state if is_post else dest, a, tmp)
        p.add(k, k, 1)
        p.jump(each)
        p.mark(stop)
    p.add(pos, pos, Reg(LANES))
    p.jump(loop)
    p.mark(finish)
    p.jump(HALT)
    p.bridges[pc] = (
        len(p.blocks),
        values,
        state,
        dest,
        rom,
        link.post_extra,
        link.ports[post[0]],
        link.ports[pre[0]],
        post[1],
        pre[1],
        link.graph.rom["post"],
        link.graph.rom["pre"],
        count.i,
        limit,
        n,
    )
