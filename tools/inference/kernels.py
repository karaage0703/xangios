"""Pure SUBLEQ. All coefficients, including powers of two, arrive as cells."""

from struct import pack

# 20 = 2^29, 21 = -1, 22 = 1. Cells 19 and 23 are volatile.
C, NEG, ONE, TMP, Z = 20, 21, 22, 19, 23


class Code:
    def __init__(self):
        self.ops = []
        self.labels = {}

    def label(self):
        return object()

    def mark(self, name):
        self.labels[name] = len(self.ops)

    def sub(self, a, b, dest=None):
        self.ops.append((a, b, dest))

    def clear(self, r):
        self.sub(r, r)

    def jump(self, dest):
        self.sub(Z, Z, dest)

    def neg(self, src, dst):
        self.clear(dst)
        self.sub(src, dst)

    def add(self, src, dst):
        self.neg(src, TMP)
        self.sub(TMP, dst)

    def copy(self, src, dst):
        self.clear(dst)
        self.add(src, dst)

    def absolute(self, src, dst, sign):
        positive = self.label()
        self.neg(src, dst)
        self.sub(Z, dst, positive)
        self.sub(NEG, sign)
        end = self.label()
        self.jump(end)
        self.mark(positive)
        self.copy(src, dst)
        self.mark(end)

    def apply_sign(self, q, sign, out):
        positive, end = self.label(), self.label()
        self.sub(ONE, sign, positive)
        self.copy(q, out)
        self.jump(end)
        self.mark(positive)
        self.sub(NEG, sign, end_zero := self.label())
        self.neg(q, out)
        self.jump(end)
        self.mark(end_zero)
        self.copy(q, out)
        self.mark(end)

    def reduce(self, r, q):
        # 0 <= r < 2*C. Emit the carry and retain r mod C.
        take, done = self.label(), self.label()
        self.neg(r, TMP)
        self.sub(18, TMP, take)  # C - r
        self.jump(done)
        self.mark(take)
        self.sub(C, r)
        self.sub(NEG, q)
        self.mark(done)

    def split(self, r, q, shift):
        # r becomes the remainder left-justified to 29 bits.
        self.clear(q)
        # Pull off the high two bits before the first doubling. A partial
        # sum of signed low digits can exceed 2^29 even for a small dot.
        for _ in range(3):
            self.reduce(r, q)
        for _ in range(29 - shift):
            self.add(q, q)
            self.add(r, r)
            self.reduce(r, q)

    def rounded(self, r, q):
        self.add(r, r)
        self.reduce(r, q)

    def shift(self, src, out, bits):
        self.clear(14)
        self.absolute(src, 15, 14)
        self.split(15, 16, bits)
        self.rounded(15, 16)
        self.apply_sign(16, 14, out)

    def multiply(self, shift, square=False):
        # x,y in cells 0,1. Accumulate the magnitude as two base-2^29 limbs.
        self.clear(2)
        self.absolute(0, 3, 2)
        self.absolute(0 if square else 1, 4, 2)
        self.split(3, 5, shift)
        self.clear(6)
        self.clear(7)
        for _ in range(29):
            self.add(7, 7)
            self.add(6, 6)
            self.reduce(6, 7)
            self.add(4, 4)
            self.clear(8)
            self.reduce(4, 8)
            skip = self.label()
            self.sub(Z, 8, skip)
            self.add(5, 7)
            self.add(3, 6)
            self.reduce(6, 7)
            self.mark(skip)
        if square:
            # Persistent 9:10 is the sum, including every discarded fraction.
            self.add(7, 9)
            self.add(6, 10)
            self.reduce(10, 9)
        else:
            self.rounded(6, 7)
            self.apply_sign(7, 2, 9)

    def encode(self):
        n = len(self.ops)
        assert 0 < n <= 65535
        out = bytearray(pack("<I", n))
        for pc, (a, b, label) in enumerate(self.ops):
            t = pc + 1 if label is None else self.labels[label]
            assert 0 <= a < 24 and 0 <= b < 24 and pc < t <= n
            out.extend(pack("<3H", a, b, t))
        return bytes(out)


def kernels():
    items = {}

    def new(name):
        p = Code()
        items[name] = p
        return p

    # One shared scalar x per row, emitted in opposite directions.
    p = new("digits")
    p.neg(0, 1)
    p.sub(1, 2)
    p.copy(4, 3)
    p.sub(0, 4)
    p = new("fold")
    p.sub(3, 5)
    p.sub(4, 6)
    # Q13 * Q15 -> Q18, Q13 * Q13 -> Q16 in the readout.
    p = new("combine")
    p.shift(1, 2, 8)
    p.add(2, 0)
    p.shift(0, 3, 2)
    p = new("sum")
    p.add(0, 1)
    new("move").sub(Z, 0)
    for k in (15, 16, 18, 20, 21):
        new(f"mul{k}").multiply(k)
    for k in (16, 20, 21):
        new(f"squares{k}").multiply(k, square=True)

    p = new("index")
    # Sum normalization, logarithmic segments. 11:17 contain 4096*i.
    end = p.label()
    for i in range(6):
        nxt = p.label()
        if i < 5:
            p.neg(0, 2)
            p.sub(3 + i, 2, nxt)  # -sum + threshold <= 0
        p.copy(0, 2)
        p.split(2, 9, 4 * i)
        p.add(11 + i, 9)
        p.jump(end)
        p.mark(nxt)
    p.mark(end)
    p = new("logistic")
    p.shift(0, 2, 7)  # Q18 -> Q11
    p.add(3, 2)
    p.sub(Z, 2, low := p.label())
    p.sub(4, 2, inside := p.label())
    p.copy(4, 2)
    p.jump(end := p.label())
    p.mark(low)
    p.clear(2)
    p.jump(end)
    p.mark(inside)
    p.add(4, 2)
    p.mark(end)
    p = new("argmax")
    # Highest value, first index on ties. Increment the index in SUBLEQ.
    p.copy(0, 1)
    p.sub(2, 1, skip := p.label())
    p.copy(0, 2)
    p.copy(3, 4)
    p.mark(skip)
    p.sub(NEG, 3)
    p = new("next")
    p.sub(NEG, 0)
    p.sub(ONE, 1)
    new("mul10").multiply(10)
    new("difference").sub(0, 1)
    p = new("maximum")
    p.copy(0, 2)
    p.sub(1, 2, skip := p.label())
    p.copy(0, 1)
    p.mark(skip)
    # Return the next frame in cell 2. Branch picks LE vs GT.
    p = new("branch")
    p.sub(1, 0, done := p.label())
    p.copy(3, 2)
    p.mark(done)
    # Increment a cursor and repeat while its old value is below the limit.
    p = new("advance")
    p.sub(0, 1, done := p.label())
    p.copy(3, 2)
    p.mark(done)
    p.sub(NEG, 0)
    # Recover (current slot - distance) mod W from their bounded difference.
    # The negative arm is entered if and only if the difference is < 0.
    p = new("history_slot")
    p.sub(1, 0)
    p.sub(NEG, 0, negative := p.label())
    p.sub(ONE, 0)
    p.jump(done := p.label())
    p.mark(negative)
    p.sub(3, 0)  # cell 3 = 1-W
    p.mark(done)
    p = new("next_slot")
    p.sub(NEG, 0)
    p.sub(0, 1, wrap := p.label())  # cell 1 = W
    p.jump(done := p.label())
    p.mark(wrap)
    p.clear(0)
    p.mark(done)
    return {k: v.encode() for k, v in items.items()}
