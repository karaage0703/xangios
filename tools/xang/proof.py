"""Prove the control image implements its specified port requests, one step at a time."""

from struct import iter_unpack, unpack_from
from threading import RLock

import z3

from tools.xang.ir import expr

# Parallel builds share Z3's default context. Enter it one proof at a time.
_PROOFS = RLock()


def check(xang, raw):
    with _PROOFS:
        return _check(xang, raw)


def _check(xang, raw):
    n = unpack_from("<I", raw)[0]
    ins = list(iter_unpack("<HHH", raw[4:]))
    if n != len(ins) or not 0 < n <= 65535:
        raise ValueError("length")
    for pc, (a, b, t) in enumerate(ins):
        if a >= 24 or b >= 24 or not pc < t <= n:
            raise ValueError("instruction")
    regs = z3.Ints(" ".join(f"r{i}" for i in range(12)))

    def value(x):
        e = expr(x)
        return e.const + sum(regs[i] * k for i, k in e.terms)

    solver = z3.Solver()
    for i, op in enumerate(xang.ops):
        kind, *args = op
        result = [i + 1, 0, 0, 0, 0, 0]
        new = regs[:]
        if kind == "load":
            result[1:5] = [-3, value(args[1]), args[0], 1]
        elif kind == "store":
            result[1:] = [-4, 0, value(args[0]), 1, value(args[1])]
        elif kind == "copy":
            result[2:5] = list(map(value, args))
        elif kind == "reset":
            result[1:5] = [-5, 0, 0, 24]
        elif kind == "set":
            new[args[0]] = value(args[1])
        elif kind == "goto":
            result[0] = xang.labels[args[0]]
        elif kind in ("eq", "le"):
            a, b, target = args
            test = value(a) == value(b) if kind == "eq" else value(a) <= value(b)
            result[0] = z3.If(test, xang.labels[target], i + 1)
        elif kind == "call":
            result[1] = args[0]
        elif kind in ("ok", "fail"):
            result[0:2] = [0, -1 if kind == "ok" else -2]
        else:
            raise ValueError(kind)
        # SUBLEQ overflow traps before any request. Prove over mathematical
        # integers, which cover all executions with no intermediate trap.
        paths = [(0, [0, -1, 1, i] + [0] * 8 + regs, [])]
        while paths:
            pc, c, guards = paths.pop()
            while pc < n:
                a, b, target = ins[pc]
                x = c[b] = c[b] - c[a]
                pc += 1
                if target == pc:
                    continue
                if isinstance(x, int):
                    if x <= 0:
                        pc = target
                else:
                    paths.append((target, c[:], guards + [x <= 0]))
                    guards = guards + [x > 0]
            diff = [x != y for x, y in zip(c[3:9] + c[12:], result + new, strict=True)]
            solver.push()
            solver.add(*guards, z3.Or(*diff))
            if solver.check() != z3.unsat:
                raise ValueError(("control transition", i, op))
            solver.pop()
    return True
