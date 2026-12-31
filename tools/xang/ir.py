"""Assemble a forward-only SUBLEQ control slot. No Python callback during execution."""

from dataclasses import dataclass
from struct import pack


@dataclass(frozen=True)
class Expr:
    const: int = 0
    terms: tuple = ()

    def __add__(self, other):
        b = expr(other)
        return Expr(self.const + b.const, self.terms + b.terms)

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __sub__(self, other):
        return self + -expr(other)

    def __rsub__(self, other):
        return expr(other) + -self

    def __mul__(self, k):
        if type(k) is not int:
            raise TypeError(k)
        return Expr(self.const * k, tuple((i, n * k) for i, n in self.terms))

    __rmul__ = __mul__


def expr(value):
    if isinstance(value, Expr):
        return value
    if type(value) is not int:
        raise TypeError(value)
    return Expr(value)


R = tuple(Expr(0, ((i, 1),)) for i in range(12))


class Xang:
    def __init__(self):
        self.ops = []
        self.labels = {}

    def label(self, name):
        if name in self.labels:
            raise ValueError(name)
        self.labels[name] = len(self.ops)

    def goto(self, name):
        self.ops.append(("goto", name))

    def le(self, a, b, name):
        self.ops.append(("le", a, b, name))

    def eq(self, a, b, name):
        self.ops.append(("eq", a, b, name))

    def set(self, i, value):
        if type(i) is not int or not 0 <= i < 12:
            raise ValueError(i)
        self.ops.append(("set", i, value))

    def load(self, i, addr):
        if type(i) is not int or not 0 <= i < 12:
            raise ValueError(i)
        self.ops.append(("load", i, addr))

    def store(self, addr, value):
        self.ops.append(("store", addr, value))

    def copy(self, src, dst, count):
        self.ops.append(("copy", src, dst, count))

    def reset(self):
        self.ops.append(("reset",))

    def call(self, number):
        if type(number) is not int or not 0 < number < 2**31:
            raise ValueError(number)
        self.ops.append(("call", number))

    def ok(self):
        self.ops.append(("ok",))

    def fail(self):
        self.ops.append(("fail",))

    def binary(self):
        code = []
        labels = {}

        def sub(a, b, target=None):
            code.append((a, b, target))

        def put(dst, val):
            v = expr(val)
            sub(dst, dst)

            def accumulate(x, n):
                if not n:
                    return
                if n < 0:
                    sub(x, dst)
                else:
                    sub(11, 11)
                    sub(x, 11)
                    sub(11, dst)

            if abs(v.const) > 2147483647:
                raise ValueError(v)
            for j, bit in enumerate(bin(abs(v.const))[2:]):
                if j:
                    sub(11, 11)
                    sub(dst, 11)
                    sub(11, dst)
                if bit == "1":
                    sub(1 if v.const > 0 else 2, dst)
            for reg, factor in v.terms:
                if not factor:
                    continue
                if abs(factor) == 1:
                    accumulate(12 + reg, factor)
                    continue
                sub(10, 10)
                for j, bit in enumerate(bin(abs(factor))[2:]):
                    if j:
                        sub(11, 11)
                        sub(10, 11)
                        sub(11, 10)
                    if bit == "1":
                        sub(12 + reg, 10)
                accumulate(10, -factor)

        if not self.ops or self.ops[-1][0] not in ("ok", "fail", "goto"):
            raise ValueError("unterminated")
        # Selector 0 is the entry. The port clears scratch and preserves only
        # the continuation and twelve registers across successive calls.
        sub(0, 3, 0)
        for i in range(1, len(self.ops)):
            sub(2, 3, i)
        sub(2, 4)
        sub(2, 4)
        sub(0, 0, "exit")
        for i, op in enumerate(self.ops):
            labels[i] = len(code)
            k, *a = op
            if k in ("le", "eq"):
                put(9, expr(a[0]) - a[1])
                sub(0, 9, ("maybe", i))
                sub(0, 0, ("no", i))
                labels["maybe", i] = len(code)
                if k == "eq":
                    sub(1, 9, ("no", i))
                put(3, self.labels[a[2]])
                sub(0, 0, "exit")
                labels["no", i] = len(code)
            elif k == "set":
                put(9, a[1])
                sub(11, 11)
                sub(9, 11)
                sub(12 + a[0], 12 + a[0])
                sub(11, 12 + a[0])
            elif k == "load":
                put(5, a[1])
                put(4, -3)
                put(6, a[0])
                put(7, 1)
            elif k == "store":
                put(8, a[1])
                put(4, -4)
                put(6, a[0])
                put(7, 1)
            elif k == "copy":
                for j, value in enumerate(a):
                    put(5 + j, value)
            elif k == "reset":
                put(4, -5)
                put(7, 24)
            elif k == "call":
                put(4, a[0])
            elif k in ("ok", "fail"):
                put(4, -1 if k == "ok" else -2)
            elif k != "goto":
                raise ValueError(k)
            if k not in ("ok", "fail"):
                put(3, self.labels[a[0]] if k == "goto" else i + 1)
            sub(0, 0, "exit")
        labels["exit"] = len(code)
        if len(code) > 65535 or any(n >= len(self.ops) for n in self.labels.values()):
            raise ValueError(("unrepresentable", len(code)))
        return pack("<I", len(code)) + b"".join(
            pack("<HHH", a, b, i + 1 if dest is None else labels[dest])
            for i, (a, b, dest) in enumerate(code)
        )


def verify(f, raw):
    from tools.xang.proof import check

    if f.binary() != raw:
        raise ValueError("binary mismatch")
    return check(f, raw)
