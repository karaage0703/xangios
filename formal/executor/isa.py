"""Small-step semantics for just the instruction encodings in the two loop.bin files.

CPU PCs are byte offsets in the executable image. The caller checks the complete
sequence of data accesses against a separate specification, including widths and
addresses. Unsupported instructions and unexpected control flow fail closed.
"""

from copy import copy
from struct import unpack_from

import z3 as z


def bv(n, width=32):
    return z.BitVecVal(n, width)


def unsigned(x, width):
    return z.ZeroExt(width - x.size(), x)


def signed(n, width):
    sign = 1 << (width - 1)
    return (n ^ sign) - sign


class CPU:
    def __init__(self, width, inputs):
        self.reg = [z.BitVec(f"r{i}", width) for i in range(32)]
        self.inputs = inputs
        self.trace = ()
        self.path = z.BoolVal(True)

    def load(self, addr, size):
        # The nth read gets the nth symbolic input. A wrong read address,
        # extra read or wrong size is a violation even if its value is dead.
        i = len(self.trace)
        self.trace += ((addr, size, None),)
        if i >= len(self.inputs) or self.inputs[i].size() != 8 * size:
            raise ValueError("unexpected read order or width")
        return self.inputs[i]

    def store(self, addr, word):
        self.trace += ((addr, 4, word),)

    def fork(self, test):
        other = copy(self)
        other.reg = self.reg.copy()
        other.path = z.And(self.path, test)
        return other


class Arm64(CPU):
    head, done, reject = 4, 0x70, 0x90

    def __init__(self, inputs):
        super().__init__(64, inputs)
        self.reg[31] = bv(0, 64)  # XZR; SP forms excluded
        self.flags = z.Bools("neg zero carry overflow")

    def condition(self, cond):
        n, zero, carry, overflow = self.flags
        pred = (
            zero,
            carry,
            n,
            overflow,
            z.And(carry, z.Not(zero)),
            n == overflow,
            z.And(n == overflow, z.Not(zero)),
        )
        if cond >= 14:
            raise ValueError("unsupported ARM condition")
        return z.Not(pred[cond >> 1]) if cond & 1 else pred[cond >> 1]

    def instr(self, pc, w):
        rd, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
        x, y = self.reg[rn], self.reg[rm]
        a, b = z.Extract(31, 0, x), z.Extract(31, 0, y)
        imm = (w >> 10) & 4095
        if w & 0xFF000010 == 0x54000000:  # B.cond
            return self.condition(w & 15), pc + 4 * signed((w >> 5) & 0x7FFFF, 19)
        if w >> 26 == 0b000101:  # B
            return z.BoolVal(True), pc + 4 * signed(w & 0x3FFFFFF, 26)
        if w & 0xFFE0FC00 == 0x2A000000:  # ORR Wd, Wn, Wm
            val = a | b
        elif w & 0xFFE00000 == 0x8B000000:  # ADD Xd, Xn, Xm, LSL #k
            val = x + (y << ((w >> 10) & 63))
        elif w & 0xFFC00000 == 0x79400000 and rn != 31:  # LDRH
            val = self.load(x + 2 * imm, 2)
        elif w & 0xFFE0FC00 == 0x6B000000 or (
            w & 0xFFC00000 == 0x71000000 and rn != 31
        ):  # SUBS Wd (CMP when rd = WZR), register or unshifted immediate
            rhs = b if w & 0xFFE0FC00 == 0x6B000000 else bv(imm)
            val = a - rhs
            overflow = z.And((a < 0) != (rhs < 0), (a < 0) != (val < 0))
            self.flags = val < 0, val == 0, z.UGE(a, rhs), overflow
        elif w & 0xFFE0FC00 == 0xB8607800 and rn != 31:  # LDR Wt, [Xn, Xm, LSL #2]
            val = self.load(x + (y << 2), 4)
        elif w & 0xFFE0FC00 == 0xB8207800 and rn != 31:  # STR Wt
            self.store(x + (y << 2), z.Extract(31, 0, self.reg[rd]))
            return
        elif w & 0xFFC00000 == 0x11000000 and 31 not in (rn, rd):
            val = a + imm  # ADD Wd (does not overwrite NZCV)
        elif w & 0xFFE00C00 == 0x1A800000:  # CSEL
            val = z.If(self.condition((w >> 12) & 15), a, b)
        else:
            raise ValueError(f"unknown Arm64 word {w:08x} at {pc:#x}")
        if rd != 31:
            self.reg[rd] = unsigned(val, 64)


class RV32I(CPU):
    head, done, reject = 0x18, 0x8C, 0x88

    def __init__(self, inputs):
        super().__init__(32, inputs)
        self.reg[0] = bv(0)

    def instr(self, pc, w):
        opcode, f3, rd = w & 127, (w >> 12) & 7, (w >> 7) & 31
        a, b = self.reg[(w >> 15) & 31], self.reg[(w >> 20) & 31]
        imm = signed(w >> 20, 12)
        if opcode == 0x63:  # B immediate, in bytes
            disp = (w >> 31) << 12 | (rd & 1) << 11 | ((w >> 25) & 63) << 5 | (rd & 30)
            test = {0: a == b, 4: a < b, 6: z.ULT(a, b), 7: z.UGE(a, b)}
            return test[f3], pc + signed(disp, 13)
        if opcode == 3 and f3 in (2, 5):  # LW / LHU
            val = unsigned(self.load(a + imm, 4 if f3 == 2 else 2), 32)
        elif opcode == 0x23 and f3 == 2:  # SW
            self.store(a + signed((w >> 25) << 5 | rd, 12), b)
            return
        elif opcode == 0x13 and f3 == 0:  # ADDI
            val = a + imm
        elif opcode == 0x13 and f3 == 1 and w >> 25 == 0:  # SLLI
            val = a << imm
        elif opcode == 0x33 and w >> 25 == 0:  # ADD / XOR / AND
            val = {0: a + b, 4: a ^ b, 7: a & b}[f3]
        elif opcode == 0x33 and w >> 25 == 32 and f3 == 0:  # SUB
            val = a - b
        else:
            raise ValueError(f"unknown RV32I word {w:08x} at {pc:#x}")
        if rd:
            self.reg[rd] = val


def paths(image, cpu, start, stops):
    """Run every path until its first return to a cut point. No unrolling limit."""
    pending = [(cpu, start, frozenset())]
    while pending:
        state, pc, visited = pending.pop()
        if visited and pc in stops:
            yield pc, state
            continue
        if pc in visited or pc < 0 or pc % 4 or pc + 4 > len(image):
            raise ValueError(f"unexpected cycle or branch at {pc:#x}")
        seen = visited | {pc}
        branch = state.instr(pc, unpack_from("<I", image, pc)[0])
        if branch is None:
            pending.append((state, pc + 4, seen))
        else:
            test, dest = branch
            if not z.is_false(z.simplify(test)):
                pending.append((state.fork(test), dest, seen))
            if not z.is_true(z.simplify(test)):
                pending.append((state.fork(z.Not(test)), pc + 4, seen))
