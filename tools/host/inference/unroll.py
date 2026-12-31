"""Expand long forward-only programs. Use only after matching every opcode."""

from struct import iter_unpack

from tools.program_table import _validate


def carry_run(ops):
    """Find consecutive copies of the same forward-only carry sequence."""
    # Freeze the exact (source, destination, relative target) triples.
    # A future change to the assembler must not silently change this contract.
    pattern = (
        (19, 19, 1),
        (7, 19, 2),
        (19, 7, 3),
        (19, 19, 4),
        (6, 19, 5),
        (19, 6, 6),
        (19, 19, 7),
        (6, 19, 8),
        (18, 19, 10),
        (23, 23, 12),
        (20, 6, 11),
        (21, 7, 12),
        (19, 19, 13),
        (4, 19, 14),
        (19, 4, 15),
        (8, 8, 16),
        (19, 19, 17),
        (4, 19, 18),
        (18, 19, 20),
        (23, 23, 22),
        (20, 4, 21),
        (21, 8, 22),
        (23, 8, 35),
        (19, 19, 24),
        (5, 19, 25),
        (19, 7, 26),
        (19, 19, 27),
        (3, 19, 28),
        (19, 6, 29),
        (19, 19, 30),
        (6, 19, 31),
        (18, 19, 33),
        (23, 23, 35),
        (20, 6, 34),
        (21, 7, 35),
    )

    def matches(start):
        return start + len(pattern) <= len(ops) and all(
            ops[start + j] == (a, b, start + t) for j, (a, b, t) in enumerate(pattern)
        )

    for start in range(len(ops)):
        end = start
        while matches(end):
            end += len(pattern)
        if end > start:
            return start, end, (end - start) // len(pattern)
    return None


# At entry and after each reduction, the low cells are in [0,C).
# Thus negation, doubling, C-r and the selected low addition fit in I.
# Before each reduction 0 <= r < 2*C, so r & C selects C iff C-r <= 0.
# High-cell increments are monotone. Each group is bounded by 2*INT32_MAX+1
# in unsigned arithmetic, so its end check catches every intermediate fault.
# Keep the last C-r in cell 19 even when the conditional addition is skipped.
CARRY = """
if (x18 == -(1<<29) && x20 == (1<<29) && x21 == -1 && x23 == 0 &&
    (unsigned)x3 < (1u<<29) && (unsigned)x4 < (1u<<29) &&
    (unsigned)x6 < (1u<<29) && x5 >= 0 && x7 >= 0) {
    const I c = 1<<29;
    for (unsigned step = 0; step < %d; ++step) {
        unsigned high = (unsigned)x7 - (unsigned)(-x7);
        x6 -= -x6;
        x19 = -x6 - (-c);
        x6 -= x6 & c;
        high -= x19 <= 0 ? -1u : 0u;
        if (high > INT32_MAX) return 1;

        x4 -= -x4;
        x19 = -x4 - (-c);
        x8 = x19 <= 0;
        x4 -= x4 & c;

        high -= x8 ? (unsigned)(-x5) : 0u;
        x6 -= x8 ? -x3 : 0;
        I test = -x6 - (-c);
        x19 = x8 ? test : x19;
        x6 -= x6 & c;
        high -= test <= 0 ? -1u : 0u;
        if (high > INT32_MAX) return 1;
        x7 = (I)high;
    }
    goto l%d;
}
"""


def straight_line(index, code, *, device=False, short=False):
    _validate(code)
    ops = list(iter_unpack("<3H", code[4:]))
    checks = ", ".join(f"{{{a},{b},{t}}}" for a, b, t in ops)
    inputs = sorted({v for a, b, _ in ops for v in (a, b)})
    outputs = sorted({b for _, b, _ in ops})
    targets = {t for i, (_, _, t) in enumerate(ops) if t != i + 1}
    run = carry_run(ops)
    if run:
        targets.add(run[1])
    if device:
        # Keep the GPU function small. A jump into the middle of the
        # omitted sequence or a failed value guard needs the interpreter.
        # No local result is copied out until the entire slot succeeds.
        if (not run and not short) or (
            run
            and any(start < run[0] < t < run[1] for start, (_, _, t) in enumerate(ops))
        ):
            return f"static XOS_LANE int straight_{index}(I *) {{return 2;}}"
        body = [f"static XOS_LANE int straight_{index}(I *r) {{"]
    else:
        body = [
            f"static const Op tape_{index}[] = {{{checks}}};",
            "#ifndef XOS_LOADER_ONLY",
            f"static int straight_{index}(I *r) {{",
        ]
    body.extend(f"I x{i} = r[{i}];" for i in inputs)
    for i, (a, b, t) in enumerate(ops):
        if device and run and run[0] < i < run[1]:
            continue
        if i in targets:
            body.append(f"l{i}:")
        if run and i == run[0]:
            body.append(CARRY % (run[2], run[1]))
            if device:
                body.append("return 2;")
                continue
        body.append(f"if (XOS_SUB(x{b}, x{a}, &x{b})) return 1;")
        if t != i + 1:
            body.append(f"if (x{b} <= 0) goto l{t};")
    if len(ops) in targets:
        body.append(f"l{len(ops)}:")
    body.extend(f"r[{i}] = x{i};" for i in outputs)
    body.append("return 0;\n}")
    if not device:
        body.append("#endif")
    return "\n".join(body)


def long_slots(assembler):
    return [
        code
        for code in assembler.programs.values()
        if 300 <= (len(code) - 4) // 6 <= 2048
    ][:12]


def generate_slots(assembler):
    slots = long_slots(assembler)
    if not slots:
        return []
    parts = [
        "#define XOS_UNROLLED 1",
        "#ifndef __CUDACC__",
    ]
    parts.extend(straight_line(i, code) for i, code in enumerate(slots, 1))
    parts.append("""static unsigned match_slot(const Program *p) {
static const struct {unsigned n; const Op *ops;} tapes[] = {""")
    for i, code in enumerate(slots, 1):
        parts.append(f"{{{(len(code) - 4) // 6},tape_{i}}},")
    parts.append("""};
for(unsigned j=0;j<sizeof tapes/sizeof tapes[0];++j) {
    if (tapes[j].n!=p->n) continue;
    unsigned i=0;
    for(;i<p->n;++i) {
        Op a=tapes[j].ops[i], b=p->ops[i];
        if (a.a!=b.a || a.b!=b.b || a.jump!=b.jump) break;
    }
    if (i==p->n) return j+1;
}
return 0;
}
#else""")
    parts.extend(
        straight_line(i, code, device=True, short=True)
        for i, code in enumerate(slots, 1)
    )
    parts.append("""#endif
#ifndef XOS_LOADER_ONLY
static XOS_LANE int unrolled(unsigned id, I *r) {
switch (id) {""")
    parts.extend(f"case {i}: return straight_{i}(r);" for i in range(1, len(slots) + 1))
    parts.append("default: return 1;\n}\n}\n#endif")
    return parts
