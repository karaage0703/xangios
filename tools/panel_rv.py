"""Encode the few RV32I instruction forms used to transfer words on the P4."""

from struct import pack, unpack


class Words:
    def __init__(self):
        self.words = []
        self.labels = {}
        self.refs = []

    def label(self, name):
        if name in self.labels:
            raise ValueError(name)
        self.labels[name] = len(self.words)

    def emit(self, word):
        self.words.append(word)

    def data(self, blob):
        self.words.extend(unpack(f"<{len(blob) // 4}I", blob))

    def imm(self, d, a, n, f=0, opcode=0x13):
        if not -2048 <= n < 2048:
            raise ValueError(n)
        self.emit((n & 4095) << 20 | a << 15 | f << 12 | d << 7 | opcode)

    def li(self, d, value):
        lo = ((value + 2048) & 4095) - 2048
        hi = (value - lo) & 0xFFFFF000
        if hi:
            self.emit(hi | d << 7 | 0x37)
        if not hi or lo:
            self.imm(d, d if hi else 0, lo)

    def alu(self, d, a, b, f=0, sub=False):
        self.emit(int(sub) << 30 | b << 20 | a << 15 | f << 12 | d << 7 | 0x33)

    def load(self, d, base, offset=0, f=2):
        self.imm(d, base, offset, f, 3)

    def store(self, src, base, offset=0, f=2):
        if not -2048 <= offset < 2048:
            raise ValueError(offset)
        self.emit(
            (offset & 0xFE0) << 20
            | src << 20
            | base << 15
            | f << 12
            | (offset & 31) << 7
            | 0x23
        )

    def branch(self, a, b, label, f=0):
        self.refs.append((len(self.words), label, False))
        self.emit(b << 20 | a << 15 | f << 12 | 0x63)

    def jump(self, label, link=0):
        self.refs.append((len(self.words), label, True))
        self.emit(link << 7 | 0x6F)

    def ret(self, reg=1):
        self.imm(0, reg, 0, 0, 0x67)

    def fence(self):
        self.emit(0x0FF0000F)

    def binary(self):
        code = self.words.copy()
        for i, label, wide in self.refs:
            delta = (self.labels[label] - i) * 4
            limit = 1 << (20 if wide else 12)
            if not -limit <= delta < limit:
                raise ValueError(label)
            if wide:
                code[i] |= (
                    (delta & 0x100000) << 11
                    | (delta & 0x7FE) << 20
                    | (delta & 2048) << 9
                    | (delta & 0xFF000)
                )
            else:
                code[i] |= (
                    (delta & 4096) << 19
                    | (delta & 0x7E0) << 20
                    | (delta & 30) << 7
                    | (delta & 2048) >> 4
                )
        return pack(f"<{len(code)}I", *code)
