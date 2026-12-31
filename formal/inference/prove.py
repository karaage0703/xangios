"""Check transitions of stored SUBLEQ kernels over mathematical integers."""

from math import prod
from struct import iter_unpack, unpack_from

import z3 as z

from tools.host.inference.unroll import carry_run
from tools.inference.boot import boot
from tools.inference.core import HIST, PC, POS, SCORE_OUT, START, C, checked_kernels
from tools.inference.lower import Linker
from tools.inference.models import rnn
from tools.inference.models.muse import (
    WINDOW,
    WORDS,
    MuseGraph,
    compile_graph,
    constants,
    ram_words,
)
from tools.inference.ports import Assembler


def decode(blob):
    (n,) = unpack_from("<I", blob)
    ops = list(iter_unpack("<HHH", blob[4:]))
    if (
        not n
        or n != len(ops)
        or any(
            a >= 24 or b >= 24 or not pc < j <= n for pc, (a, b, j) in enumerate(ops)
        )
    ):
        raise ValueError("bad instruction stream")
    return ops


def verify(name, ops, initial, assumptions, post, *, negative=False, fault=False):
    # Explore both sides of each nontrivial forward branch. Any possible
    # overflow must agree with the fault predicate, including intermediate
    # subtractions for which the eventual result would have fit.
    regs = [z.IntVal(0) for _ in range(24)]
    for k, v in {18: -C, 20: C, 21: -1, 22: 1, **initial}.items():
        regs[k] = v
    pending = [(0, regs, z.BoolVal(True))]
    bad, overflow = [], []
    while pending:
        pc, r, guard = pending.pop()
        while pc < len(ops):
            a, b, j = ops[pc]
            v = r[b] - r[a]
            r[b] = v
            overflow.append(z.And(guard, z.Or(v < -(1 << 31), v >= (1 << 31))))
            pc += 1
            if j != pc:
                pending.append((j, r.copy(), z.And(guard, v <= 0)))
                guard = z.And(guard, v > 0)
        bad.append(z.And(guard, z.Not(fault), z.Not(post(r))))
    bad.append(z.Or(*overflow) != fault)
    solver = z.Solver()
    solver.add(*assumptions)
    if solver.check() != z.sat:
        raise AssertionError(f"{name}: empty domain")
    solver.add(z.Or(*bad))
    result = solver.check()
    if result != (z.sat if negative else z.unsat):
        raise AssertionError(
            (name, result, solver.model() if result == z.sat else None)
        )
    print(name, "mutation rejected" if negative else "ok")


def check_carry(ops):
    # The decoder tests one 35-op sequence and repeats it. On success the
    # next sequence has the same domain. Failure suppresses all writeback.
    start, end, count = carry_run(ops)
    if count != 29 or end - start != 35 * count:
        raise ValueError("unexpected carry sequence")
    step = [(a, b, t - start) for a, b, t in ops[start : start + 35]]
    a, b, h, r, q = z.Ints("a b h r q")
    first = 2 * q + z.If(2 * r >= C, 1, 0)
    bit = 2 * b >= C
    low = (2 * r) % C + z.If(bit, a, 0)
    final = first + z.If(bit, h, 0) + z.If(low >= C, 1, 0)
    limit = 2**31
    expected = z.Or(first >= limit, final >= limit)
    verify(
        "carry sequence",
        step,
        {3: a, 4: b, 5: h, 6: r, 7: q},
        [
            a >= 0,
            a < C,
            b >= 0,
            b < C,
            r >= 0,
            r < C,
            h >= 0,
            h < 2**31,
            q >= 0,
            q < 2**31,
        ],
        lambda s: z.And(
            s[3] == a,
            s[4] == (2 * b) % C,
            s[5] == h,
            s[6] == low % C,
            s[7] == final,
            s[8] == z.If(bit, 1, 0),
            s[19] == z.If(bit, C - low, C - 2 * b),
            s[23] == 0,
            first < 2**32,
            final < 2**32,
            low >= 0,
            low < 2 * C,
        ),
        fault=expected,
    )
    # Unsigned intermediates are checked twice in the generated C.
    # Overflow in the first group prevents the second group from running.
    solver = z.Solver()
    solver.add(
        a >= 0,
        a < C,
        b >= 0,
        b < C,
        r >= 0,
        r < C,
        h >= 0,
        h < limit,
        q >= 0,
        q < limit,
        z.Or(first >= 2**32, z.And(first < limit, final >= 2**32)),
    )
    if solver.check() != z.unsat:
        raise AssertionError("carry intermediate")
    word = z.BitVec("word", 32)
    solver = z.Solver()
    solver.add(z.ULT(word, 2 * C), word - (word & C) != z.URem(word, C))
    if solver.check() != z.unsat:
        raise AssertionError("carry mask")


def check(programs):
    check_carry(programs["mul16"])
    x, y, t, u, n = z.Ints("x y t u n")

    def safe(v):
        return z.And(v >= -(1 << 31), v < 1 << 31)

    verify(
        "digits",
        programs["digits"],
        {0: x, 2: t, 4: -t},
        [safe(x), safe(-x), safe(t), safe(-t), safe(t + x), safe(-t - x)],
        lambda r: z.And(r[2] == t + x, r[3] == -t, r[4] == -t - x),
    )
    for name in ("fold", "argmax"):
        if name == "fold":
            init = {3: x, 4: y, 5: t, 6: u}
            cond = [safe(v) for v in (x, y, t, u, t - x, u - y)]

            def result(r):
                return z.And(r[5] == t - x, r[6] == u - y)
        else:
            init = {0: x, 2: y, 3: n, 4: t}
            cond = [
                x > -C,
                x < C,
                y >= -C,
                y < C,
                n >= 0,
                n < 1000000,
                t >= 0,
                t < 1000000,
            ]

            def result(r):
                return z.And(
                    r[2] == z.If(x > y, x, y), r[3] == n + 1, r[4] == z.If(x > y, n, t)
                )

        ops = programs[name]
        verify(name, ops, init, cond, result)
        mutant = ops.copy()
        a, b, j = mutant[-1]
        mutant[-1] = (a, a, j)
        verify(name, mutant, init, cond, result, negative=True)
    slots = [x >= 0, x < WINDOW, y >= 0, y < WINDOW]

    def wrapped(r):
        return r[0] == (x - y) % WINDOW

    def next_slot(r):
        return r[0] == (x + 1) % WINDOW

    for name, initial, predicate in [
        ("history_slot", {0: x, 1: y, 3: 1 - WINDOW}, wrapped),
        ("next_slot", {0: x, 1: WINDOW}, next_slot),
    ]:
        verify(name, programs[name], initial, slots, predicate)
        mutant = programs[name].copy()
        a, b, j = mutant[-1]
        mutant[-1] = (23, b, j)
        verify(name, mutant, initial, slots, predicate, negative=True)
    limits = [
        x >= 0,
        x < 1 << 30,
        y >= -1,
        y < 1 << 30,
        t >= 0,
        t <= 1000000,
        u >= 0,
        u <= 1000000,
    ]
    init = {0: x, 1: y, 2: t, 3: u}

    def branch(r):
        return r[2] == z.If(x <= y, t, u)

    def advance(r):
        return z.And(r[0] == x + 1, r[2] == z.If(x >= y, t, u))

    verify("branch", programs["branch"], init, limits, branch)
    verify("advance", programs["advance"], init, limits, advance)
    for name, post in (("branch", branch), ("advance", advance)):
        mutant = programs[name].copy()
        a, b, _ = mutant[0]
        mutant[0] = (a, b, 1)
        verify(name, mutant, init, limits, post, negative=True)
    verify(
        "next",
        programs["next"],
        {0: x, 1: y},
        [x >= 0, x < 65536, y > 0, y <= 65536],
        lambda r: z.And(r[0] == x + 1, r[1] == y - 1),
    )
    verify("move", programs["move"], {0: x}, [safe(x)], lambda r: r[0] == x)
    verify(
        "sum",
        programs["sum"],
        {0: x, 1: y},
        [safe(x), safe(-x), safe(y), safe(x + y)],
        lambda r: r[1] == x + y,
    )
    verify(
        "difference",
        programs["difference"],
        {0: x, 1: y},
        [safe(x), safe(y), safe(y - x)],
        lambda r: r[1] == y - x,
    )
    verify(
        "maximum",
        programs["maximum"],
        {0: x, 1: y},
        [safe(x), safe(-x), safe(y), safe(x - y)],
        lambda r: r[1] == z.If(x > y, x, y),
    )

    # Check every carry site against the same template modulo registers and PC.
    # A carry subtracts C once, including when the initial low limb is >=2*C.
    sites = 0
    for ops in programs.values():
        for i, (a, b, _) in enumerate(ops):
            if (a, b) != (18, 19):
                continue
            pc = i - 2
            block = [(src, dst, j - pc) for src, dst, j in ops[pc : pc + 6]]
            rem, quot = block[1][0], block[-1][1]
            if len({rem, quot, 18, 19, 20, 21, 22, 23}) != 8 or block != [
                (19, 19, 1),
                (rem, 19, 2),
                (18, 19, 4),
                (23, 23, 6),
                (20, rem, 5),
                (21, quot, 6),
            ]:
                raise AssertionError(block)
            if not sites:
                verify(
                    "carry",
                    block,
                    {rem: x, quot: y},
                    [x >= 0, safe(x), y >= 0, safe(y + 1)],
                    lambda r, rem=rem, quot=quot: z.And(
                        r[rem] == z.If(x >= C, x - C, x),
                        r[quot] == z.If(x >= C, y + 1, y),
                    ),
                )
            sites += 1
    if not sites:
        raise AssertionError("no carry blocks")
    print(sites, "carry blocks checked")


def linked_programs(code):
    """Check the extra SUBLEQ blocks emitted by the actual Muse linker."""
    offsets, rom = constants()
    graph = MuseGraph(offsets, code).build(1, 1048576)
    p = Assembler(code, graph.length)
    for _ in range(3):
        p.ram(1, 0)
    ports = [p.ram(0, graph.tokens + graph.length + 1), p.bank(1, len(rom) // 4, rom)]
    for _, shape in graph.tensors:
        ports.append(p.bank(2, prod(shape)))
    boot(p, graph, graph.vocab, ports, rom)
    for pc, (name, base, target, fork, _, _) in enumerate(p.blocks):
        if target >= 0:
            if target != pc + 1 or target >= len(p.blocks):
                raise AssertionError((name, pc, target))
        elif not base <= -3 - target < base + 24:
            raise AssertionError("branch bypassed a SUBLEQ cell")
        if fork and not base <= fork < base + 24:
            raise AssertionError("dispatch bypassed a SUBLEQ cell")
    print(len(p.blocks), "linked successors checked")

    x, y, t, u, n, i = z.Ints("x y t u n i")
    from tools.inference import wide

    for key, template in (
        ("wide_fine", wide.mantissa(False)),
        ("wide_coarse", wide.mantissa(True)),
        ("wide_parts", wide.partials()),
        ("wide_square", wide.square()),
    ):
        assert p.programs[key] == template.encode(), key
    for key, blob in p.programs.items():
        if isinstance(key, tuple):
            kind, scale = key
            if kind != "stride" or scale <= 0:
                raise AssertionError(key)
            verify(
                f"address stride {scale}",
                decode(blob),
                {0: i, 1: t},
                [i >= 0, t >= 0, t + scale * i < 2**31],
                lambda r, scale=scale: r[1] == t + scale * i,
            )

    # The upper digit uses 256 for unrepresentable weights. On that path
    # the first table port must trap before the loop can accumulate a value.
    digits = decode(p.programs["address_digits"])
    initial = {0: i, 1: -t - 255, 2: -t, 4: x, 5: y, 6: 255, 7: 256, 8: 1, 9: -1}
    domain = [
        i >= 0,
        i < 2**31 - 1,
        t >= 0,
        t <= 2**31 - 512,
        x >= 0,
        x <= 256,
        y >= 0,
        y <= 255,
    ]

    def addresses(r):
        return z.If(
            x == 256,
            r[4] == -1,
            z.And(
                r[4] == t + x,
                r[5] == t + y,
                r[0] == i + 1,
                r[1] == -t - 511,
                r[2] == -t - 256,
            ),
        )

    verify("address_digits", digits, initial, domain, addresses)
    mutant = digits.copy()
    mutant[0] = (6, 4, 1)
    verify("address_digits", mutant, initial, domain, addresses, negative=True)
    fold = decode(p.programs["fold_loop"])
    for j, (name, *_) in enumerate(p.blocks):
        if name == "fold_loop" and (
            p.blocks[j - 1][0] != "address_digits" or p.blocks[j][2] != -3 - 8
        ):
            raise AssertionError("invalid fold feedback")
    values = [x, y, t, u, t - x, u - y]
    verify(
        "fold_loop",
        fold,
        {3: x, 4: y, 5: t, 6: u, 7: n, 8: i, 9: i + 2},
        [
            n > 0,
            n < 2**31,
            i >= 0,
            i < 1000000,
            *[z.And(v >= -(2**31), v < 2**31) for v in values],
        ],
        lambda r: z.And(
            r[5] == t - x, r[6] == u - y, r[7] == n - 1, r[8] == z.If(n == 1, i + 2, i)
        ),
    )


def schedule(name, blob, scratch, words_for, expected_jumps):
    # Check real frame boundaries, written cells and all jump destinations.
    magic, inputs, tokens, ns, nf, nb, _, outputs, result, score, words, fuel = (
        unpack_from("<10IQQ", blob)
    )
    length = inputs + outputs - 1
    if not (
        magic == 0x33514253
        and nb >= 1
        and inputs >= 1
        and outputs >= 1
        and tokens == scratch
        and result == tokens + inputs
        and result + outputs == tokens + length + 1
        and score == SCORE_OUT < tokens
        and words == words_for(length)
        and fuel == nf * length * (length + 1) // 2
    ):
        raise ValueError(name)
    names = [blob[56 + i * 16 : 72 + i * 16].rstrip(b"\0").decode() for i in range(ns)]
    offset = 56 + ns * 16
    jumps = 0
    for i in range(nf):
        slot, rows, steps, reads, writes, every, jump, *values = unpack_from(
            "<31i", blob, offset
        )
        offset += 124
        ins = [unpack_from("<8i", blob, offset + 32 * k) for k in range(reads)]
        offset += 32 * reads
        outs = [unpack_from("<7i", blob, offset + 28 * k) for k in range(writes)]
        offset += 28 * writes
        if names[slot] not in ("branch", "advance"):
            if jump != -1 or any(out[1] == PC for out in outs):
                raise ValueError("unexpected branch")
            continue
        jumps += 1
        left, right = values[2:4]
        if not (
            rows == steps == 1
            and not every
            and jump == PC
            and outs[0] == (2, PC, 1, 0, -1, 0, 1)
            and 0 <= left <= nf
            and 0 <= right < nf
            and ins[0][0:2] == (0, 0)
            and ins[0][2] in (HIST, POS)
        ):
            raise ValueError((name, i))
        if names[slot] == "advance":
            if right >= i or outs[1] != (0, ins[0][2], 1, 0, -1, 0, 1):
                raise ValueError("invalid cursor")
            if ins[0][2] == POS:
                if (values[1], left, right) != (length - 1, nf, 0):
                    raise ValueError("invalid position edge")
            elif ins[1][:3] != (1, 0, POS) or left != i + 1:
                raise ValueError("invalid history edge")
        elif ins[0][2] == HIST and len(ins) > 1 and ins[1][:3] != (1, 0, START):
            raise ValueError("invalid window start")
    if offset != len(blob) or jumps != expected_jumps:
        raise ValueError((name, offset, jumps))
    print(name, jumps, "control transfers checked")


def check_workers():
    # The linker emits five conditional subtractions for 32 rows.
    for m in (64, 128):
        k = z.Int("worker_cell")
        row, col = z.IntVal(0), k
        for step in (16, 8, 4, 2, 1):
            take = col > step * m - 1
            row += z.If(take, step, 0)
            col -= z.If(take, step * m, 0)
        s = z.Solver()
        s.add(k >= 0, k < 32 * m)
        s.add(z.Or(row != k / m, col != k % m, row * 128 + col >= 4096))
        if s.check() != z.unsat:
            raise AssertionError("column worker address")
    print("column worker coordinates ok")


def check_transpose():
    # Each CTA covers exactly one 32x32 tile. Four warps traverse
    # eight rows each. Relate the two local coordinates used to write
    # the packed bytes to the coordinates used by the row interpreter.
    row, col, stride = z.Ints("tile_row tile_col stride")
    high, low = z.BitVecs("high low", 16)
    packed = (high << 8) | low
    s = z.Solver()
    s.add(row >= 0, col >= 0, col < stride, stride % 32 == 0)
    s.add(z.ULE(high, 255), z.ULE(low, 255))
    x = row % 32
    y = col % 4
    k = (col % 32) / 4 * 4
    stored_row = row / 32 * 32 + y + k
    stored_col = col / 32 * 32 + x
    s.add(
        z.Or(
            k < 0,
            k > 28,
            y + k != col % 32,
            stored_row != row - row % 32 + col % 32,
            stored_col != col - col % 32 + row % 32,
            stored_col >= stride,
            stored_row / 32 * 32 + stored_col % 32 != row,
            stored_col / 32 * 32 + stored_row % 32 != col,
            z.LShR(packed, 8) != high,
            packed & 255 != low,
        )
    )
    if s.check() != z.unsat:
        raise AssertionError("row tile coordinates or ROM indices")
    print("row tile transpose and ROM index recovery ok")


def check_digit_scan():
    # Compare the sequential +/- x recurrences with the two simultaneous
    # warp scans. Cover the last -128*x update even though it isn't stored.
    x = z.Int("digit_input")

    def fits(value):
        return z.And(value >= -(1 << 31), value < 1 << 31)

    def reject(reason, counterexample):
        solver = z.Solver()
        solver.add(fits(x), counterexample)
        if solver.check() != z.unsat:
            raise AssertionError(reason)

    pos = neg = 0
    valid = [fits(-x)]
    expected = {}
    for j in range(128):
        pos = z.simplify(pos - (-x))
        valid.extend([fits(pos), fits(-neg)])
        expected[127 - j], expected[128 + j] = pos, neg
        neg = z.simplify(neg - x)
        valid.append(fits(neg))
    bound = z.And(x >= -16777215, x <= 16777215)
    reject("sequential overflow", z.And(bound, z.Not(z.And(*valid))))
    reject("missed accepted input", z.And(fits(pos), fits(neg), z.Not(bound)))
    a, b = [x] * 32, [-x] * 32
    terms = []
    for k in (1, 2, 4, 8, 16):
        a, b = (
            [z.simplify(v - b[j - k]) if j >= k else v for j, v in enumerate(a)],
            [z.simplify(v - a[j - k]) if j >= k else v for j, v in enumerate(b)],
        )
        terms.extend(a + b)
    out = {}
    for lane in range(32):
        u, v = a[lane], b[lane]
        for k in (0, 32, 64, 96):
            out[127 - k - lane] = u
            out[128 + k + lane] = z.simplify(v - (-x))
            if k != 96:
                u, v = z.simplify(u - b[31]), z.simplify(v - a[31])
                terms.extend([u, v])
    if set(out) != set(range(256)):
        raise AssertionError("incomplete digit table")
    safe = z.And([fits(t) for t in terms + list(out.values())])
    reject("scan overflow", z.And(bound, z.Not(safe)))
    reject("scan values", z.Or([v != expected[i] for i, v in out.items()]))
    print("digit scan, overflow guards and 256 outputs ok")


def check_sections():
    """An incoming sum shifts all extrema, including transient overflows."""

    def prove(name, *conditions):
        s = z.Solver()
        s.add(*conditions)
        if s.check() != z.unsat:
            raise AssertionError(name)
        print(name, "ok")

    lo, hi = -(1 << 31), (1 << 31) - 1

    def fits(v):
        return z.And(lo <= v, v <= hi)

    offset, value, start, last, step = z.Ints("offset value start last step")
    low = z.If(value < start, value, start)
    high = z.If(value > last, value, last)
    prove(
        "one more prefix",
        start <= last,
        z.And(fits(offset + low), fits(offset + high))
        != z.And(fits(offset + start), fits(offset + last), fits(offset + value)),
    )
    a, b, c, d, x = z.Ints("a b c d x")
    prove(
        "consecutive intervals",
        a <= b,
        c <= d,
        z.And(
            fits(offset + z.If(a < c + x, a, c + x)),
            fits(offset + z.If(b > d + x, b, d + x)),
        )
        != z.And(
            fits(offset + a),
            fits(offset + b),
            fits(offset + x + c),
            fits(offset + x + d),
        ),
    )
    total = z.Int("total")
    prove(
        "64-bit accumulator",
        total >= 0,
        total <= (1 << 23) - 1,
        value >= -total * (1 << 31),
        value <= total * (1 << 31),
        fits(step),
        z.Or(
            value - step < -(total + 1) * (1 << 31),
            value - step > (total + 1) * (1 << 31),
            value - step < -(1 << 63),
            value - step >= (1 << 63),
        ),
    )
    cols, group, block, j, lane = z.Ints("cols group block j lane")
    prove(
        "segment and transpose bounds",
        cols >= 512,
        cols % 512 == 0,
        cols < ((1 << 31) - 1) // 256,
        group >= 0,
        group < 8,
        block >= 0,
        block < cols / 8,
        block % 16 == 0,
        j >= 0,
        j < 16,
        lane >= 0,
        lane < 32,
        z.Or(
            cols / 8 % 16 != 0,
            cols / 8 * group + block + j >= cols,
            (cols / 8 * group + block + j) / 32 * 32 + lane >= cols,
            (cols / 8 * group + block + j) % 32 < 0,
        ),
    )


def check_partials(code):
    """Verify each emitted two-limb carry and the invariant for its successor."""
    p = Assembler(code)
    memory = p.ram(0, 1024)
    g = MuseGraph({}, code)
    link = Linker(p, g, [memory], b"")
    link.squares("squares16", 1024, 0, 0, [0] * 18 + [-C, 0, C, -1, 1, 0])
    ops = decode(p.programs["partials", 8])
    n = len(ops) // 8
    if n * 8 != len(ops):
        raise AssertionError("incomplete carry sequence")
    a, b, c, d = z.Ints("high1 low1 high2 low2")
    total = (a + c) * C + b + d
    for j in range(8):
        one = [(x, y, k - j * n) for x, y, k in ops[j * n : j * n + n]]
        if any(not i < k <= n for i, (_, _, k) in enumerate(one)):
            raise AssertionError("crossing carry steps")
        verify(
            f"two-limb sum {j}",
            one,
            {16: a, 17: b, j: c, j + 8: d},
            [a >= 0, c >= 0, a < 2**31, c < 2**31, b >= 0, d >= 0, b < C, d < C],
            lambda r: z.And(
                r[16] * C + r[17] == total, r[16] >= 0, r[17] >= 0, r[17] < C
            ),
            fault=total >= C * (1 << 31),
        )


def check_wide_post():
    """Each join preserves the exact sum, including the fractional carry."""
    from tools.inference import wide

    ops = decode(wide.partials().encode())
    n, remainder = divmod(len(ops), 4)
    if remainder:
        raise AssertionError("incomplete wide carry sequence")
    h, m, f, a, b = z.Ints("hi mid fraction whole part")
    top = z.Int("top")
    total = (((h + top) * C + m) + a) * C + f + b
    for j in range(4):
        one = [(x, y, k - j * n) for x, y, k in ops[j * n : j * n + n]]
        if any(not i < k <= n for i, (_, _, k) in enumerate(one)):
            raise AssertionError("crossing wide carry steps")
        verify(
            f"wide carry {j}",
            one,
            {15: h, 16: m, 17: f, j: a, j + 4: b, j + 8: top},
            [
                0 <= h,
                h < 8192,
                0 <= top,
                top < 16,
                0 <= m,
                m < C,
                0 <= f,
                f < C,
                0 <= a,
                a < C,
                0 <= b,
                b < C,
            ],
            lambda r: z.And(
                (r[15] * C + r[16]) * C + r[17] == total,
                h <= r[15],
                r[15] <= h + 16,
                0 <= r[16],
                r[16] < C,
                0 <= r[17],
                r[17] < C,
            ),
        )

    # Each 16-element section contributes less than 16*C**2.
    # The 8192-element bound gives a high limb below 8192.
    def prove_mantissa(coarse):
        ops = decode(wide.mantissa(coarse).encode())
        high, low, bits = (15, 16, 17) if coarse else (16, 17, 8)

        def part(start, end):
            sub = [(x, y, k - start) for x, y, k in ops[start:end]]
            if any(not i < k <= len(sub) for i, (_, _, k) in enumerate(sub)):
                raise AssertionError("crossing quotient steps")
            return sub

        domain = [0 <= h, h < (8192 if coarse else 1 << 21), 0 <= m, m < C]
        start = 1 + 3 * 6
        verify(
            f"wide start {bits}",
            part(0, start),
            {high: h, low: m, 9: a},
            [*domain, -4 * C <= a, a < 4 * C],
            lambda r: z.And(r[high] == h, r[low] == m, r[9] == 0),
        )
        for j in range(bits):
            end = start + 2 * 3 + 6
            verify(
                f"wide bit {bits}/{j}",
                part(start, end),
                {high: h, low: m, 9: a},
                [*domain, 0 <= a, a < 1 << j],
                lambda r, j=j: z.And(
                    r[high] == h,
                    0 <= r[low],
                    r[low] < C,
                    r[9] * C + r[low] == 2 * (a * C + m),
                    0 <= r[9],
                    r[9] < 2 << j,
                ),
            )
            start = end
        verify(
            f"wide quotient {bits}",
            part(start, len(ops)),
            {high: h, 9: a},
            [*domain, 0 <= b, b < C, a * C + b == (1 << bits) * m],
            lambda r: z.And(
                r[9] == (h * C + m) / (1 << (29 - bits)),
                r[9] < (1 << (30 if coarse else 29)),
            ),
        )

    prove_mantissa(False)
    prove_mantissa(True)


def check_history_tiles():
    """Check tile coverage and the two dependent chains of the history loop."""
    first, start, pos, limit, tick, j = z.Ints("first start pos limit tick j")
    count = z.If(pos - start >= limit, limit, pos - start + 1)
    end = start + count

    def prove(label, domain, claim):
        s = z.Solver()
        s.add(0 <= first, first <= start, start <= pos, pos < 2**31 - 1, limit > 0)
        s.add(domain)
        assert s.check() == z.sat
        s.add(z.Not(claim))
        assert s.check() == z.unsat, (label, s)
        print(label, "ok")

    prove(
        "history advances to the next tile or drains exactly at the end",
        True,
        z.And(
            start < end,
            end <= pos + 1,
            count <= limit,
            z.Or(end == pos + 1, count == limit),
        ),
    )
    # At entry to tick t, the normalizer has consumed t scores and the
    # values have consumed max(t-1, 0). Tick count is the drain iteration.
    prove(
        "each visible position is scored and applied one tick apart",
        z.And(start <= j, j < end),
        z.And(
            0 <= j - start,
            j - start < count,
            1 <= j - start + 1,
            j - start + 1 <= count,
        ),
    )
    read = start + tick - 1
    prove(
        "only the first update skips the preceding coefficient",
        z.And(1 <= tick, tick <= count),
        z.And(
            (read == first) == z.And(start == first, tick == 1),
            start <= read,
            read < end,
            (tick - 1) % 2 != tick % 2,
            z.Implies(tick == count, read == end - 1),
        ),
    )

    # A non-initial block must include its own first Q. Only absolute
    # position zero is seeded without evaluating the history worker.
    origin = z.If(first == 0, 1, first)
    local = origin + tick - first
    prove(
        "causal batch never reads a future key or crosses its scratch bank",
        z.And(
            first < pos,
            pos < 512,
            pos - first < 64,
            0 <= tick,
            tick <= pos - origin,
            0 <= j,
            j <= origin + tick,
        ),
        z.And(
            0 <= local,
            local < 64,
            j <= first + local,
            first + local <= pos,
            j < 512,
            z.Implies(tick == 0, local == z.If(first == 0, 1, 0)),
        ),
    )


def check_packed_rows():
    """Compressed digit table lookups, signed margins and last-group overlap."""

    def prove(name, *cases):
        s = z.Solver()
        s.set(timeout=6000)
        s.add(*cases[:-1])
        assert s.check() == z.sat
        s.add(z.Not(cases[-1]))
        assert s.check() == z.unsat, (name, s)
        print(name, "ok", flush=True)

    L, H = -(1 << 31), (1 << 31) - 1
    lim = H // 128
    x, d, total, prefix, j, b, n, c, w, lane = z.Ints("x d total prefix j b n c w lane")

    def abs(x):
        return z.If(x < 0, -x, x)

    def fits(x):
        return z.And(L <= x, x <= H)

    prove("exact lookup", abs(x) <= lim, d >= 0, d < 256, fits((128 - d) * x))
    prove(
        "positive bound fits and partial addition is safe",
        j >= 0,
        j < 128,
        abs(x) <= lim,
        total >= 0,
        total <= j * lim,
        fits(total + abs(x)),
    )
    prove(
        "bound by induction",
        j >= 0,
        j < 128,
        abs(x) <= lim,
        d >= 0,
        d <= 255,
        total >= 0,
        total <= j * lim,
        abs(prefix) <= 128 * total,
        abs(prefix - (128 - d) * x) <= 128 * (total + abs(x)),
    )
    prove(
        "margin",
        fits(x),
        total >= 0,
        total <= lim,
        128 * total <= x - L,
        128 * total <= H - x,
        abs(prefix) <= 128 * total,
        fits(x + prefix),
    )
    # A resident tile stores three words for eight 12-bit lookups.
    q = [z.BitVec(f"q{i}", 32) for i in range(8)]
    word0 = q[0] | (q[1] << 12) | (q[2] << 24)
    word1 = z.LShR(q[2], 8) | (q[3] << 4) | (q[4] << 16) | (q[5] << 28)
    word2 = z.LShR(q[5], 4) | (q[6] << 8) | (q[7] << 20)
    decoded = [
        word0 & 4095,
        z.LShR(word0, 12) & 4095,
        z.LShR(word0, 24) | ((word1 & 15) << 8),
        z.LShR(word1, 4) & 4095,
        z.LShR(word1, 16) & 4095,
        z.LShR(word1, 28) | ((word2 & 255) << 4),
        z.LShR(word2, 8) & 4095,
        z.LShR(word2, 20),
    ]
    prove(
        "resident indices",
        *[z.ULE(i, 4095) for i in q],
        z.And(*[before == after for before, after in zip(q, decoded, strict=True)]),
    )
    before, low, high, base = z.Ints("before low high base")
    prove(
        "resident section envelope",
        total >= 0,
        total <= lim,
        fits(before - 128 * total),
        fits(before + 128 * total),
        low <= before - 128 * total,
        high >= before + 128 * total,
        abs(prefix) <= 128 * total,
        fits(base + low),
        fits(base + high),
        z.And(fits(before + prefix), fits(base + before + prefix)),
    )
    start, end = c * b / 8, c * (b + 1) / 8
    prove(
        "resident section and tile bounds",
        c >= 4,
        c <= 160,
        b >= 0,
        b < 8,
        z.And(
            start >= 0,
            start <= end,
            end <= c,
            z.Implies(b == 0, start == 0),
            z.Implies(b == 7, end == c),
        ),
    )
    prove(
        "resident word index",
        c >= 512,
        c % 512 == 0,
        c <= 20480,
        lane >= 0,
        lane < 32,
        j >= 0,
        j % 8 == 0,
        j < c,
        j * 12 + lane + 64 < c * 12,
    )
    # A split into three signed bytes may decline perfectly legal
    # steps. Check precisely the accepted case and the intermediate
    # bounds even when the last carry is nonzero.
    carry = x
    parts = []
    for k in range(3):
        part = (carry + 128) % 256 - 128
        prove(
            f"compact signed digit {k}",
            abs(x) <= lim,
            z.And(-128 <= part, part < 128, fits(carry - part)),
        )
        parts.append(part * (256**k))
        carry = (carry - part) / 256
    prove(
        "three compact digits reconstruct the certified step",
        abs(x) <= lim,
        carry == 0,
        x == sum(parts),
    )
    prove(
        "128 signed byte products cannot overflow one MMA partial",
        0 <= j,
        j < 128,
        abs(prefix) <= j * 128 * 128,
        abs(d) <= 128 * 128,
        z.And(fits(prefix + d), abs(prefix + d) <= (j + 1) * 128 * 128),
    )
    prove(
        "compact envelope fits unsigned arithmetic and covers the original prefix",
        fits(x),
        0 <= total,
        total <= lim,
        abs(prefix) <= total * 128,
        z.And(
            abs(x) + total * 128 < 1 << 32,
            z.Implies(abs(x) + total * 128 <= H, fits(x + prefix)),
        ),
    )
    v = z.BitVec("v", 32)
    # The fused reader translates the entire word, then flips each
    # byte's sign bit. Include signed inputs outside the table domain.
    biased = v + 0x808080
    accepted = z.ULE(biased, 0xFFFFFF)
    prove(
        "direct compact guard includes exactly three signed digits",
        accepted == z.And(v >= -0x808080, v <= 0x7F7F7F),
    )
    packed = biased ^ 0x808080
    unpacked = sum(
        z.SignExt(24, z.Extract(8 * i + 7, 8 * i, packed)) << (8 * i) for i in range(3)
    )
    prove("direct compact reconstruction", accepted, v == unpacked)
    prove(
        "direct magnitude reduction has room for 128 terms",
        -0x808080 <= x,
        x <= 0x7F7F7F,
        fits(128 * abs(x)),
    )
    # Verify the warp partition independently of the digit arithmetic.
    seen = set()
    for thread in range(128):
        warp, loc = divmod(thread, 32)
        for item in range(4):
            row = loc // 4 + 8 * (item % 2)
            col = 64 * (warp // 2) + 16 * (loc % 4) + 8 * (warp % 2) + 4 * (item // 2)
            seen.update((row, col + step) for step in range(4))
    assert seen == {(pos, term) for pos in range(16) for term in range(128)}
    prove("signed order rotation", (v ^ 0x80000000) == v - z.BitVecVal(L, 32))
    prove("ordered high margin", ~(v ^ 0x80000000) == z.BitVecVal(H, 32) - v)
    prove(
        "program per group",
        n >= 8,
        n <= 1024,
        w > 0,
        n * w <= H,
        b >= 0,
        b <= n - 8,
        b + 8 < n,
        j >= 0,
        j < 8,
        (z.If(b + 8 <= n - 8, b + 8, n - 8) + j + 1) * w <= n * w,
    )
    prove(
        "no gaps and progress",
        n >= 8,
        n <= 1024,
        b >= 0,
        b < n - 8,
        z.And(
            z.If(b + 8 <= n - 8, b + 8, n - 8) > b,
            z.If(b + 8 <= n - 8, b + 8, n - 8) <= b + 8,
        ),
    )
    prove(
        "groups cover all rows",
        n >= 32,
        n % 32 == 0,
        n <= 32 * 65535,
        lane >= 0,
        lane < n,
        c >= 512,
        c <= 20480,
        c % 512 == 0,
        n * c <= H,
        lane * c <= H,
    )


if __name__ == "__main__":
    check_history_tiles()
    check_packed_rows()
    check_sections()
    check_digit_scan()
    check_workers()
    check_transpose()
    code = checked_kernels()
    print(len(code), "programs verified against assembly")
    check({name: decode(data) for name, data in code.items()})
    check_partials(code)
    check_wide_post()
    linked_programs(code)
    for length in (1, 2, 3, WINDOW, WINDOW + 1, 33209, 1048576):
        _, custom = compile_graph({"long": (max(1, length - 2), min(3, length))})
        schedule(
            f"Muse length {length}",
            custom["long"],
            WORDS,
            ram_words,
            210 if length > 1 else 2,
        )
    offsets, _ = rnn.constants()
    for a, b in ((1, 1), (3, 9), (5, 10000)):
        g = rnn.RecurrentGraph(offsets, code, hidden=2, vocab=3).build(a, b)
        schedule(
            f"RNN {a}+{b}",
            g.wire(),
            g.scratch,
            lambda n, base=g.scratch: base + n + 1,
            2,
        )
