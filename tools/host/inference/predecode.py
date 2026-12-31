"""Emit guarded straight-line C for short, read-only SUBLEQ block pairs.

Only the decoder moves to build time. The XSI, bank addresses, loaded values,
branch outcomes and watchdog remain runtime inputs. No model names or kernel
identifiers participate in selection or execution.
"""

from collections import Counter
from itertools import pairwise
from struct import iter_unpack

from tools.inference.ports import resolved
from tools.program_table import _validate

from .loops import FIRST_LOOP, generate_loops
from .unroll import generate_slots


def patterns(assembler):
    """Bound code size, sharing a decoder across different bank numbers."""

    def block(item):
        name, base, _, fork, before, after = item
        code = assembler.programs[name]
        if fork or after or not 1 <= len(before) <= 8 or len(code) > 4 + 32 * 6:
            return None
        pins = []
        for reg, port, address in before:
            if port < 0 or not isinstance(address, int) or address < 0:
                return None
            pins.append((reg, assembler.banks[port][0] == 2, address))
        _validate(code)
        return base, tuple(pins), tuple(iter_unpack("<3H", code[4:]))

    seen = Counter()
    blocks = assembler.blocks
    for pc, (a, b) in enumerate(pairwise(blocks)):
        target = resolved(b[2])
        if resolved(a[2]) != pc + 1 or target > -3:
            continue
        first, second = block(a), block(b)
        if first and second:
            seen[first, second, -3 - target] += 1
    return [key for key, _ in seen.most_common(FIRST_LOOP - 1)]


# Full key of the two short programs supported by the pipelined decoder.
# Port numbers and memory contents remain runtime inputs. Each shape is
# checked again against the loaded image before execution.
PIPELINE = (
    (
        24,
        ((27, True, 24), (28, False, 27), (29, False, 27)),
        (
            (6, 4, 4),
            (4, 4, 2),
            (8, 4, 3),
            (23, 23, 9),
            (1, 4, 5),
            (2, 5, 6),
            (9, 0, 7),
            (7, 1, 8),
            (7, 2, 9),
        ),
    ),
    (
        0,
        ((3, False, 28), (4, False, 29)),
        (
            (3, 5, 1),
            (4, 6, 2),
            (22, 7, 4),
            (23, 23, 8),
            (8, 8, 5),
            (19, 19, 6),
            (9, 19, 7),
            (19, 8, 8),
        ),
    ),
    8,
)


def emit_pair(index, pair):
    """Run the two blocks in order until the guest changes PC or fuel runs low.

    The matcher checks the code before we use constant cell indices. Each
    input reads the cells left by earlier pins. RAM is read-only for this
    pair, so on rejection the entire invocation can drop its private cells.
    """
    first, second, target = pair
    tests = []
    ports = []
    body = []
    touched = {target}
    changed = set()
    declarations = []
    for j, (base, pins, ops) in enumerate((first, second)):
        table = ", ".join(f"{{{a},{b},{t}}}" for a, b, t in ops)
        declarations.append(f"static const Op ops{j}[] = {{{table}}};")
        wires = ", ".join(f"{{{r},{int(medium)},{addr}}}" for r, medium, addr in pins)
        declarations.append(f"static const Pin pins{j}[] = {{{wires}}};")
        tests.append(
            f"matches(m, b+{j}, {base}, ops{j}, {len(ops)}, pins{j}, {len(pins)})"
        )
        for k, (reg, medium, addr) in enumerate(pins):
            port = f"p{j}_{k}"
            ports.append(f"const Port *{port} = &m->bank[b[{j}].in[{k}].port];")
            touched.update((reg, addr))
            changed.add(reg)
            src = "medium" if medium else "rom"
            body.append(f"if ((unsigned)x{addr} >= {port}->size) return 3;")
            body.append(f"x{reg} = {port}->{src}[x{addr}];")
        labels = {t for i, (_, _, t) in enumerate(ops) if t != i + 1}
        for i, (a, dest, jump) in enumerate(ops):
            if i in labels:
                body.append(f"L{j}_{i}:")
            a += base
            dest += base
            touched.update((a, dest))
            changed.add(dest)
            body.append(f"if (XOS_SUB(x{dest}, x{a}, &tmp)) return 3;")
            body.append(f"x{dest} = tmp;")
            if jump != i + 1:
                body.append(f"if (tmp <= 0) goto L{j}_{jump};")
        if len(ops) in labels:
            body.append(f"L{j}_{len(ops)}: ;")

    loads = [f"I x{i} = r[{i}];" for i in sorted(touched)]
    stores = [f"r[{i}] = x{i};" for i in sorted(changed)]
    return "\n".join(
        [
            "#ifndef __CUDACC__",
            f"static int accepts_{index}(const Machine *m, const Block *b) {{",
            *declarations,
            f"return b[1].next == {-3 - target} && " + " && ".join(tests) + ";",
            "}",
            "#endif",
            f"static XOS_LANE int run_{index}(const Machine *m, I *r, I *pc, uint64_t *left) {{",
            "const Block *b = &m->blocks[*pc];",
            *ports,
            *loads,
            "I tmp;",
            "uint64_t budget = *left;",
            *(
                ["#ifdef __CUDACC__", '#include "pipeline.cuh"', "#endif"]
                if pair == PIPELINE
                else []
            ),
            "do {",
            *body,
            "budget -= 2;",
            "#ifdef XOS_INTERRUPTED",
            "if (XOS_INTERRUPTED(budget)) return 4;",
            "#endif",
            f"}} while (x{target} == *pc && budget >= 2);",
            f"*pc = x{target};",
            "*left = budget;",
            *stores,
            "return 0;",
            "}",
        ]
    )


def generate(assembler):
    pairs = patterns(assembler)
    if not pairs and "scalar_pair" in assembler.programs:
        pairs = [PIPELINE]
    if not pairs:
        return ""
    pieces = generate_slots(assembler)
    if hasattr(assembler, "hint"):
        pieces.append(
            "#ifdef __CUDACC__\n#define XOS_PROPOSALS "
            + ",".join(map(str, assembler.hint))
            + "\n#endif"
        )
    if getattr(assembler, "histories", None):
        from .history import decode

        pieces.extend(decode(assembler))
    if getattr(assembler, "bridges", None):
        from .joined import decode

        pieces.extend(decode(assembler, "bridges"))
    if getattr(assembler, "cells", None):
        from .joined import decode

        pieces.extend(decode(assembler, "cells"))
    if getattr(assembler, "joins", None):
        from .joined import decode

        pieces.extend(decode(assembler))
    if getattr(assembler, "norms", None):
        from .norm import decode

        pieces.extend(decode(assembler))
    if "scalar_pair" in assembler.programs:
        from tools.inference.direct import programs

        pieces.append("#ifdef __CUDACC__\n#define XOS_COMPACT 1")
        for i, c in enumerate(programs()):
            items = ",".join(
                f"{{{a},{b},{t}}}" for a, b, t in iter_unpack("<3H", c.encode()[4:])
            )
            pieces.append(f"static const Op sc{i}[] = {{{items}}};")
        pieces.append("#endif")
    pieces.extend(generate_loops(assembler))
    pieces.extend(emit_pair(i, pair) for i, pair in enumerate(pairs))
    pieces.append("#ifndef __CUDACC__")
    pieces.append("static Pair select_pair(const Machine *m, const Block *b) {")
    for i in range(len(pairs)):
        pieces.append(f"if (accepts_{i}(m, b)) return {i + 1};")
    pieces.append("return 0;\n}\n#endif")
    pieces.append(
        "static XOS_LANE inline int run_pair(Pair id, const Machine *m, I *r, I *pc, uint64_t *left) {"
    )
    for i in range(len(pairs)):
        pieces.append(f"if (id == {i + 1}) return run_{i}(m,r,pc,left);")
    pieces.append("return 3;\n}")
    return "\n".join(pieces) + "\n"
