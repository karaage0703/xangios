"""SUBLEQ digit selection from a signed scalar without materializing 256 cells."""

from .kernels import Code
from .ports import Reg, src


def programs():
    a = Code()
    a.sub(6, 4, valid := a.label())
    a.clear(3)
    a.sub(8, 3)
    a.jump(finish := a.label())
    a.mark(valid)
    a.add(6, 4)
    a.neg(2, 3)
    a.sub(8, 2)
    a.sub(9, 0)
    a.mark(finish)
    b = Code()
    # Generate both endpoints, even if neither address was selected.
    b.copy(0, 10)
    for _ in range(7):
        b.add(10, 10)
    b.neg(10, 11)
    for x in (3, 4):
        b.copy(0, x)
    for j in range(8):
        for d in (1, 2):
            if j:
                b.add(d + 2, d + 2)
            b.add(d, d)
            b.copy(20, 10)
            b.sub(d, 10, take := b.label())
            b.jump(skip := b.label())
            b.mark(take)
            b.sub(20, d)
            b.sub(0, d + 2)
            b.mark(skip)
    b.sub(3, 5)
    b.sub(4, 6)
    b.sub(22, 7, exit_loop := b.label())
    b.jump(finish := b.label())
    b.mark(exit_loop)
    b.copy(9, 8)
    b.mark(finish)
    return a, b


def emit(link, port, hi, lo):
    p = link.p
    a, b = programs()
    p.emit(
        p.code("scalar_cursor", a),
        [(27, link.ports[port], 24), (28, hi, 27), (29, lo, 27)],
    )
    p.emit(
        p.code("scalar_pair", b),
        [(0, link.ports[0], 27), src(1, Reg(28)), src(2, Reg(29)), src(20, 256)],
        base=0,
        target=Reg(8),
    )
