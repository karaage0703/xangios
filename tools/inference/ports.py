"""Link 24-cell forward programs and physical port bindings into a static image.

Each block runs one checked SUBLEQ program. Straight wires select fixed successors.
Only a SUBLEQ result can select a different block or supply an indirect address.
Register numbers are local to a hardware lane. RAM and read-only banks are shared.
"""

from array import array
from dataclasses import dataclass
from struct import pack

from .kernels import Code

# Board I/O. The first 24 cells hold a kernel's state, 24..47 are the controller.
LANE, LANES, MODE, REQUEST, LIMIT, SIZE, RESULT, SCORE, MODEL_SIZE = range(48, 57)
HALT, REJECT = -1, -2
IMM, REG = -1, -2


@dataclass(frozen=True)
class Reg:
    i: int


class Label:
    target = None


def address(x):
    # Negative = immediate word address, nonnegative = register number.
    return x.i if isinstance(x, Reg) else ~x


def src(dst, value):
    return (dst, REG, value.i) if isinstance(value, Reg) else (dst, IMM, value)


def resolved(x):
    if isinstance(x, Label):
        if x.target is None:
            raise ValueError("unbound label")
        return x.target
    return x


class Assembler:
    def __init__(self, programs, max_input=0):
        self.blocks = []
        self.programs = dict(programs)
        self.max_input = max_input
        self.banks = []
        self.cursor = self.registers = 57

    def var(self):
        x = Reg(self.cursor)
        self.cursor += 1
        self.registers = max(self.registers, self.cursor)
        return x

    def label(self):
        return Label()

    def mark(self, label):
        if label.target is not None:
            raise ValueError("label already used")
        label.target = len(self.blocks)

    def bank(self, kind, size, payload=b"", file=0, offset=0):
        if not 0 < size <= 0x7FFFFFFF:
            raise ValueError(f"unsupported bank size {size}")
        self.banks.append((kind, size, file, offset, payload))
        return len(self.banks) - 1

    def table(self, seq):
        data = array("i", seq)
        return self.bank(1, len(data), data.tobytes())

    def ram(self, factor, extra):
        return self.bank(0, factor * self.max_input + extra)

    def code(self, key, program):
        if key not in self.programs:
            self.programs[key] = program.encode()
        return key

    def emit(self, name, before=(), after=(), target=None, *, base=24, fork=0):
        if target is None:
            target = len(self.blocks) + 1
        if isinstance(target, Reg):
            target = -3 - target.i
        self.blocks.append((name, base, target, fork, before, after))

    def set(self, dst, a):
        self.emit("move", [src(24, a), src(47, 0)], [(dst.i, REG, 24)])

    def add(self, dst, a, b):
        self.emit("sum", [src(24, a), src(25, b)], [(dst.i, REG, 25)])

    def sub(self, dst, a, b):
        self.emit("difference", [src(25, a), src(24, b)], [(dst.i, REG, 25)])

    def le(self, a, b, label):
        self.emit(
            "branch",
            [src(24, a), src(25, b), src(26, label), src(27, len(self.blocks) + 1)],
            target=Reg(26),
        )

    def jump(self, label):
        self.emit("move", [src(24, label), src(47, 0)], target=Reg(24))

    def trap(self):
        self.jump(REJECT)

    def read(self, dst, bank, index):
        self.emit("move", [(24, bank, address(index)), src(47, 0)], [(dst.i, REG, 24)])

    def write(self, bank, index, val):
        self.emit("move", [src(24, val), src(47, 0)], [(24, bank, address(index))])

    def require(self, a, b):
        ok = self.label()
        self.le(a, b, ok)
        self.trap()
        self.mark(ok)

    def scaled(self, dst, start, index, scale):
        if not scale:
            self.set(dst, start)
        elif scale == 1:
            self.add(dst, start, index)
        elif scale == -1:
            self.sub(dst, start, index)
        else:
            # Multiply by a compile-time stride via a sequence of doublings.
            key = ("stride", scale)
            if key not in self.programs:
                f = Code()
                f.copy(0, 2)
                for bit in bin(abs(scale))[3:]:
                    f.add(2, 2)
                    if bit == "1":
                        f.add(0, 2)
                if scale < 0:
                    f.sub(2, 1)
                else:
                    f.add(2, 1)
                self.code(key, f)
            self.emit(key, [src(24, index), src(25, start)], [(dst.i, REG, 25)])

    def launch(self, label):
        # The mailbox carries an entry PC, never a row count or a stride.
        self.emit("move", [src(24, label), src(47, 0)], fork=24)

    def save(self, path, files=(), *, xsqt=False):
        programs = {name: i for i, name in enumerate(self.programs)}
        with path.open("wb") as f:
            f.write(
                pack(
                    "<4s5I",
                    b"XSI2" if xsqt else b"XSI1",
                    len(self.blocks),
                    len(programs),
                    self.registers,
                    len(self.banks),
                    len(files),
                )
            )
            if xsqt:
                from tools.program_table import build

                table = build(list(self.programs.values()))
                f.write(pack("<I", len(table)))
                f.write(table)
            else:
                for data in self.programs.values():
                    f.write(data)
                    f.write(bytes(-len(data) % 4))
            for name, base, target, fork, ins, outs in self.blocks:
                f.write(
                    pack(
                        "<6i",
                        programs[name],
                        base,
                        resolved(target),
                        fork,
                        len(ins),
                        len(outs),
                    )
                )
                for a, b, c in [*ins, *outs]:
                    f.write(pack("<3i", a, b, resolved(c)))
            for kind, size, file, offset, data in self.banks:
                f.write(pack("<4IQ", kind, size, file, 0, offset))
                f.write(data)
