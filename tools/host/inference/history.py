"""Generate exact program and pin checks for independent serial reductions."""

from struct import iter_unpack

from tools.inference.ports import resolved

from .unroll import straight_line


def decode(p):
    from tools.inference.history import MAX_HISTORY
    from tools.inference.kernels import kernels

    templates = kernels()
    entries = []
    blocks = []
    wires = []
    programs = {}
    yield "#ifdef __CUDACC__"
    yield "#define XOS_HISTORY 1"
    yield "namespace hist {"
    yield f"constexpr int max_history = {MAX_HISTORY};"
    for name in ("mul10", "mul16", "maximum", "logistic", "sum", "difference"):
        if templates[name] != p.programs[name]:
            raise ValueError("modified reduction program")
        yield straight_line(name, templates[name], device=True, short=True)
    for pc, (end, *params) in p.histories.items():
        entries.append([pc, len(blocks), end - pc, *params])
        for name, base, target, fork, before, after in p.blocks[pc:end]:
            code = p.programs[name]
            if name in templates and code != templates[name]:
                raise ValueError("modified controller program")
            k = programs.setdefault(code, len(programs))
            blocks.append(
                [k, base, resolved(target), fork, len(before), len(after), len(wires)]
            )
            for reg, port, index in (*before, *after):
                wires.append([reg, port, resolved(index)])

    def array(name, kind, data):
        yield f"static const {kind} {name}[] = {{"
        for row in data:
            yield "{" + ",".join(map(str, row)) + "},"
        yield "};"

    yield "struct Record {I pc, start, n, ram, rom, kv, q, output, gain, pos, slot, length, count, local, ring, query, result, limit, origin, cosine, sine, plus, sigmoid;};"
    yield "struct Line {I key, base, next, fork, inputs, outputs, first;};"
    yield "struct Tape {const Op *data; unsigned n;};"
    for code, i in programs.items():
        yield from array(f"op{i}", "Op", iter_unpack("<3H", code[4:]))
    yield from array(
        "tapes",
        "Tape",
        [(f"op{i}", (len(code) - 4) // 6) for code, i in programs.items()],
    )
    yield from array("table", "Record", entries)
    yield from array("lines", "Line", blocks)
    yield from array("wires", "Pin", wires)
    yield "}"
    yield "#endif"
