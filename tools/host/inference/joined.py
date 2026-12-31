"""Generate exact program and pin checks for normalized rows."""

from struct import iter_unpack

from tools.inference.ports import resolved


def decode(p, kind="joins"):
    from tools.inference.kernels import kernels

    templates = kernels()
    entries = []
    blocks = []
    wires = []
    programs = {}
    yield "#ifdef __CUDACC__"
    if kind == "bridges":
        yield "#define XOS_BRIDGE 1"
        yield "namespace consecutive {"
        params_list = (
            "values,state,dest,rom,extra,post,pre,plut,qlut,pt,qt,count,limit,cols"
        )
    elif kind == "joins":
        yield "#define XOS_JOIN 1"
        yield "namespace joined {"
        params_list = "ram,rom,medium,rows,x,f,dest,lut,tmp,state,bits,guard"
    else:
        yield "#define XOS_CELLS 1"
        yield "namespace cells {"
        params_list = "ram,rom,rows,kernel,kind,x,y,dest,lut,medium,length,vocab"
    for pc, (end, *params) in getattr(p, kind).items():
        if kind == "cells" and (
            end > len(p.blocks)
            or p.blocks[end - 1][0] != "move"
            or not p.blocks[end - 1][4]
            or p.blocks[end - 1][4][0] != (24, -1, -1)
            or p.blocks[end - 1][2] != -27
        ):
            continue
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

    yield "struct Record {I pc, start, n, " + params_list + ";};"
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
