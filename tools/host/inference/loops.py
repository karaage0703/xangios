"""Decode frequent short loops of forward-only CPU programs.

Specialize the wiring and operations, never values, bank numbers or a target
PC. Each indirect edge is taken from the live destination register. If an
edge leaves the sequence the next block is handled by the regular clock.
"""

from collections import Counter
from struct import iter_unpack

from tools.inference.ports import IMM, REG, resolved
from tools.program_table import _validate

from .unroll import long_slots

MAX_BLOCKS = 20
FIRST_LOOP = 9  # IDs 1..8 are reserved by predecode.patterns.


def wiring(pins):
    return tuple(
        (r, min(port, 0), None if port == IMM else resolved(addr))
        for r, port, addr in pins
    )


def candidates(p, slots):
    # A backward branch from the controller suggests a loop. This is only
    # a build-time heuristic. All opcodes, pins and edges are checked below.
    for end, (_, _, target, _, before, _) in enumerate(p.blocks):
        if target != -29 or len(before) != 4 or before[2][:2] != (26, IMM):
            continue
        start = resolved(before[2][2])
        if start < 0 or not 3 <= end - start < MAX_BLOCKS:
            continue
        shape = []
        for i in range(start, end + 1):
            name, base, nxt, fork, inputs, outputs = p.blocks[i]
            code = p.programs[name]
            if fork or len(inputs) > 4 or len(outputs) > 2:
                break
            if len(code) > 4 + 6 * 48 and code not in slots:
                break
            nxt = resolved(nxt)
            if nxt not in (i + 1, -29, -27):
                break
            # The only intra-sequence jump optimized is a one-block skip.
            if nxt == -29 and (
                len(inputs) != 4
                or inputs[2][:2] != (26, IMM)
                or inputs[3][:2] != (27, IMM)
                or resolved(inputs[2][2]) != (start if i == end else i + 2)
                or resolved(inputs[3][2]) != i + 1
                or i + 1 == end
            ):
                break
            shape.append((base, min(nxt, 0), wiring(inputs), wiring(outputs), code))
        else:
            yield tuple(shape)


def transfer(test, lines, pin, key, output):
    r, port, addr = pin
    test.append(f"{key}.reg=={r}")
    test.append(f"{key}.port" + (f"=={port}" if port < 0 else ">=0"))
    if port == IMM:
        lines.append(f"r[{r}]={key}.address;")
        return
    test.append(f"{key}.address=={addr}")
    if port == REG:
        lines.append(f"r[{r}]=r[{addr}];")
        return
    pos = f"(unsigned)r[{addr}]" if addr >= 0 else str(~addr)
    lines.append(f"{{ Port p=m->bank[{key}.port]; unsigned pos={pos};")
    lines.append("if(pos>=p.size) return 3;")
    if output:
        lines.extend(["if(!p.ram) return 3;", f"p.ram[pos]=r[{r}]; }}"])
    else:
        lines.append(f"r[{r}]=p.medium?p.medium[pos]:p.rom[pos]; }}")


def inline(lines, j, base, code):
    ops = list(iter_unpack("<3H", code[4:]))
    targets = set()
    for k, (a, d, t) in enumerate(ops):
        if k in targets:
            lines.append(f"op{j}_{k}:;")
        lines.append(f"if(XOS_SUB(r[{base + d}],r[{base + a}],&t)) return 3;")
        lines.append(f"r[{base + d}]=t;")
        if t != k + 1:
            targets.add(t)
            lines.append(f"if(t<=0) goto op{j}_{t};")
    if len(ops) in targets:
        lines.append(f"op{j}_{len(ops)}:;")


def emit(index, shape, slots, names):
    test = [f"pc+{len(shape)}<=m->count"]
    lines = [
        f"static int loop_{index}(const Machine *m,I *r,I *pc,uint64_t *left) {{",
        "const Block *b=m->blocks+*pc; uint64_t limit=*left; I t; do {",
    ]
    for j, (base, nxt, reads, writes, code) in enumerate(shape):
        if j >= 2 and shape[j - 2][1] == -29:
            lines.append(f"step{j}:;")
        b = f"b[{j}]"
        test.extend(
            [
                f"!{b}.fork",
                f"{b}.base=={base}",
                f"{b}.next==" + (str(nxt) if nxt else f"(I)pc+{j + 1}"),
                f"{b}.inputs=={len(reads)}",
                f"{b}.outputs=={len(writes)}",
            ]
        )
        for k, pin in enumerate(reads):
            transfer(test, lines, pin, f"{b}.in[{k}]", False)
        if code in slots:
            slot = slots.index(code) + 1
            test.append(f"{b}.unrolled=={slot}")
            lines.append(f"if(straight_{slot}(r+{base})) return 3;")
        else:
            test.append(f"loop_tape({b}.code,{names[code]},{(len(code) - 4) // 6})")
            inline(lines, j, base, code)
        for k, pin in enumerate(writes):
            transfer(test, lines, pin, f"{b}.out[{k}]", True)
        lines.append("--limit;")
        if nxt:
            target = -3 - nxt
            if j == len(shape) - 1:
                expect = "*pc"
            else:
                expect = f"*pc+{j + 1}"
                if nxt == -29:
                    lines.append(f"if(r[26]==*pc+{j + 2}) goto step{j + 2};")
            lines.append(f"if(r[{target}]!={expect}) {{ *pc=r[{target}]; break; }}")
    lines.append("} while(limit>=XOS_LOOP_FUEL); *left=limit; return 0; }")
    return lines, "if(" + " &&\n".join(test) + f") return {index};"


def generate_loops(p):
    slots = long_slots(p)
    if not slots:
        return []
    shapes = [
        s
        for s, n in Counter(candidates(p, slots)).most_common(12)
        if n >= 8 and any(len(b[4]) > 4 + 6 * 8 for b in s)
    ]
    if not shapes:
        return []
    result = [
        "#if defined(XOS_UNROLLED) && !defined(XOS_GPU) && !defined(XOS_INTERRUPTED)",
        f"#define XOS_LOOP_FIRST {FIRST_LOOP}",
        f"#define XOS_LOOP_FUEL {MAX_BLOCKS}",
        """static int loop_tape(const Program *p,const Op *ops,unsigned n) {
    if(p->n!=n) return 0;
    for(unsigned i=0;i<n;++i) {
        Op a=p->ops[i], b=ops[i];
        if(a.a!=b.a || a.b!=b.b || a.jump!=b.jump) return 0;
    }
    return 1;
}""",
    ]
    names = {}
    for shape in shapes:
        for *_, code in shape:
            if code in names or code in slots:
                continue
            _validate(code)
            key = f"loop_tag{len(names)}"
            names[code] = key
            triples = ",".join(
                f"{{{a},{b},{t}}}" for a, b, t in iter_unpack("<3H", code[4:])
            )
            result.append(f"static const Op {key}[]={{" + triples + "};")
    match = [
        "static unsigned loop_kind(const Machine *m,unsigned pc) {const Block *b=m->blocks+pc;"
    ]
    dispatch = [
        "static int run_loop(unsigned id,const Machine *m,I *r,I *pc,uint64_t *left) {switch(id) {"
    ]
    for index, shape in enumerate(shapes, FIRST_LOOP):
        body, condition = emit(index, shape, slots, names)
        result.extend(body)
        match.append(condition)
        dispatch.append(f"case {index}: return loop_{index}(m,r,pc,left);")
    return (
        result + match + ["return 0;}"] + dispatch + ["default:return 3;}}", "#endif"]
    )
