"""Check the entry and one arbitrary loop iteration of each shipped executor."""

import argparse
from pathlib import Path
from struct import pack_into, unpack_from

import z3 as z
from isa import RV32I, Arm64, bv, paths, unsigned

ARCH = Path(__file__).resolve().parents[2] / "adapters/arch"
N, PC = z.BitVecs("N pc", 32)
A, B, C = z.BitVecs("a b target", 16)
MA, MB = z.BitVecs("cell_a cell_b", 32)


def registers(cpu, index):
    """Inductive invariant at the loop test. Other registers are unconstrained."""
    if isinstance(cpu, Arm64):
        slot, data = z.BitVecs("slot ram", 64)
        return {4: unsigned(index, 64), 8: slot + 4, 9: unsigned(N, 64), 10: data}
    slot, data = z.BitVecs("slot ram", 32)
    return {10: slot, 11: data, 12: N, 13: index, 21: bv(24)}


def invariant(cpu, index):
    return z.And(*(cpu.reg[r] == val for r, val in registers(cpu, index).items()))


def trace_is(cpu, expected):
    if len(cpu.trace) != len(expected):
        return False
    checks = []
    for (addr, size, word), (want, width, value) in zip(cpu.trace, expected):
        if size != width or (word is None) != (value is None):
            return False
        checks.append(addr == want)
        if value is not None:
            checks.append(word == value)
    return z.And(*checks)


def entry(kind, image):
    """Arm64 enters with X8/W9/X10 set; RV32I legacy slots carry a count."""
    cpu = kind((N,))
    initial = registers(cpu, bv(0))
    if kind is Arm64:
        for reg in (8, 9, 10):
            cpu.reg[reg] = initial[reg]
        expected, valid = (), z.BoolVal(True)
    else:
        cpu.reg[10], cpu.reg[11] = initial[10], initial[11]
        expected = ((initial[10], 4, None),)
        valid = z.And(z.UGE(N, 1), z.ULE(N, 682))
    for dest, out in paths(image, cpu, 0, (cpu.head, cpu.done, cpu.reject)):
        ok = z.Or(
            z.And(valid, dest == cpu.head, invariant(out, bv(0))),
            z.And(z.Not(valid), dest == cpu.reject),
        )
        yield out.path, z.And(ok, trace_is(out, expected))


def rv_setup(kind, image):
    # run.S also uses just the first three words for prevalidated XSQT slots.
    cpu = kind((N,))
    initial = registers(cpu, bv(0))
    cpu.reg[10], cpu.reg[11] = initial[10], initial[11]
    for dest, out in paths(image, cpu, 0, (12, cpu.done, cpu.reject)):
        yield (
            out.path,
            z.And(
                dest == 12,
                invariant(out, bv(0)),
                trace_is(out, ((initial[10], 4, None),)),
            ),
        )


def iteration(kind, image):
    # The oracle supplies three little-endian fields and two cell values,
    # constrained to agree for aliases. Trace equality verifies their sources.
    cpu = kind((A, B, C, MA, MB))
    for reg, value in registers(cpu, PC).items():
        cpu.reg[reg] = value
    width = cpu.reg[0].size()
    slot, data = z.BitVecs("slot ram", width)
    base = slot + 4 + 6 * unsigned(PC, width)
    addr_a, addr_b = data + 4 * unsigned(A, width), data + 4 * unsigned(B, width)
    fields = tuple((base + i, 2, None) for i in (0, 2, 4))
    reads = fields + ((addr_a, 4, None), (addr_b, 4, None))

    # Reference semantics use a wider signed subtraction, independently of
    # the Arm V flag and of the RV32I software overflow test.
    target = unsigned(C, 32)
    legal = z.And(z.ULT(A, 24), z.ULT(B, 24), z.ULT(PC, target), z.ULE(target, N))
    diff = z.SignExt(1, MB) - z.SignExt(1, MA)
    safe = z.And(diff >= -(2**31), diff < 2**31)
    written = reads + ((addr_b, 4, z.Extract(31, 0, diff)),)
    successor = z.If(diff <= 0, target, PC + 1)
    for dest, out in paths(image, cpu, cpu.head, (cpu.head, cpu.done, cpu.reject)):
        if dest == cpu.done:
            ok = z.And(PC == N, trace_is(out, ()))
        elif dest == cpu.reject:
            ok = z.And(
                PC != N,
                z.Or(
                    z.And(z.Not(legal), trace_is(out, fields)),
                    z.And(legal, z.Not(safe), trace_is(out, reads)),
                ),
            )
        else:
            ok = z.And(
                PC != N, legal, safe, trace_is(out, written), invariant(out, successor)
            )
        yield out.path, ok


def check(kind, image, stage):
    if kind is RV32I and (len(image) != 0x8C or image[0x88:] != b"\x73\0\x10\0"):
        raise ValueError("expected RV32I EBREAK at +0x88")
    if kind is Arm64 and len(image) != 0x64:
        raise ValueError("unexpected Arm64 loop length")
    cases = list(stage(kind, image))
    solver = z.SolverFor("QF_BV")
    solver.set(timeout=30000)
    if stage is iteration:
        solver.add(
            z.UGE(N, 1), z.ULE(N, 65535), z.ULE(PC, N), z.Implies(A == B, MA == MB)
        )
    # Reject a missing path just as we reject an incorrect path.
    covered = z.Or(*(path for path, _ in cases))
    solver.add(z.Or(z.Not(covered), *(z.And(p, z.Not(ok)) for p, ok in cases)))
    result = solver.check()
    if result == z.unknown:
        raise RuntimeError(solver.reason_unknown())
    if result == z.sat:
        model = solver.model()
        return tuple(
            model.eval(x, model_completion=True).as_long()
            for x in (N, PC, A, B, C, MA, MB)
        )
    return None


# Each fault is another supported instruction, not a broken decoder input.
FAULTS = {
    Arm64: [
        (iteration, 0x08, (26 ^ 34) << 5, "reject at end"),
        (iteration, 0x20, 1 << 10, "allow cell 24"),
        (iteration, 0x4C, 0x10 << 5, "skip overflow guard"),
        (iteration, 0x50, 1 << 16, "store to a"),
        (iteration, 0x58, 0xC ^ 0xA, "fall through on zero"),  # B.GT -> B.GE
        (iteration, 0x5C, (2 ^ 4) << 16, "ignore branch target"),
    ],
    RV32I: [
        (entry, 0x0C, 1 << 20, "allow 683 in legacy slot"),
        (iteration, 0x18, 4 << 7, "reject at end"),
        (iteration, 0x40, 1 << 12, "reverse target check"),
        (iteration, 0x70, 23 << 15, "skip overflow guard"),
        (iteration, 0x74, 4 << 7, "shift store by four bytes"),
        (iteration, 0x7C, 20 << 20, "never fall through"),
    ],
}


def main(negative):
    for name, kind in (("arm64", Arm64), ("rv32i", RV32I)):
        image = (ARCH / name / "loop.bin").read_bytes()
        for stage in (
            [entry, iteration, rv_setup] if kind is RV32I else [entry, iteration]
        ):
            witness = check(kind, image, stage)
            if witness is not None:
                raise SystemExit(f"{name} {stage.__name__} mismatch: {witness}")
            print(name, stage.__name__, "unsat")
        if negative:
            from replay import observe

            end = (65535, 65535, 0, 0, 0, 0, 0)
            if observe(name, image, False, end) != (kind.done, None, []):
                raise SystemExit(f"{name} failed maximum end check")
            for stage, offset, mask, label in FAULTS[kind]:
                copy = bytearray(image)
                (word,) = unpack_from("<I", copy, offset)
                pack_into("<I", copy, offset, word ^ mask)
                witness = check(kind, copy, stage)
                if witness is None:
                    raise SystemExit(f"{name} missed fault: {label}")
                before = observe(name, image, stage is entry, witness)
                after = observe(name, copy, stage is entry, witness)
                if before == after:
                    raise SystemExit(f"{name} witness did not reproduce: {label}")
                print(f"{name} +{offset:#04x} {label}: sat {witness}, replay OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negative", action="store_true")
    main(parser.parse_args().negative)
