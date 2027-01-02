"""Forward-only sample calculator touch and display pages."""

from tools.arcade import COUNT, KEY, NEG, ONE, TEMP, ZERO, Program
from tools.panel_ui import (
    EDGE,
    GOLD,
    INK,
    MINT,
    MODE,
    NIGHT,
    PINK,
    RECT,
    RED,
    STEP,
    WHITE,
    Canvas,
    X,
    Y,
    atlas,
    constant,
)

VALUE, OP, STATUS = 5, 7, 8
KEYS = ("AC", *"0123456789+-=")
# Zero and equals each span two columns.
ROWS = (("7", "8", "9", "AC"), ("4", "5", "6", "-"), ("1", "2", "3", "+"), ("0", "="))
BUTTONS = [(53, 10, 32, 18, "HOME")] + [
    (5 + width * col, 59 + 21 * row, width, 21, key)
    for row, labels in enumerate(ROWS)
    for width in [80 // len(labels)]
    for col, key in enumerate(labels)
]


def key_points() -> dict[str, tuple[int, int]]:
    return {key: (x + w // 2, y + h // 2) for x, y, w, h, key in BUTTONS}


def input_slot() -> bytes:
    p = Program()

    def below(cell, limit, target):
        constant(p, COUNT, limit)
        p.sub(cell, COUNT, len(p.code) + 2)
        p.jump(target)

    p.set(KEY, 0)
    p.sub(ONE, KEY)
    below(X, 5, "end")
    below(X, 85, "inside")
    p.jump("end")
    p.label("inside")
    below(Y, 10, "end")
    below(Y, 28, "header")
    below(Y, 59, "end")
    for row in range(len(ROWS)):
        below(Y, 59 + 21 * (row + 1), f"row{row}")
    p.jump("end")
    p.label("header")
    below(X, 53, "end")
    p.set(MODE, 0)
    p.jump("end")
    for row, labels in enumerate(ROWS):
        p.label(f"row{row}")
        for col, key in enumerate(labels[:-1]):
            below(X, 5 + (col + 1) * (80 // len(labels)), key)
        p.jump(labels[-1])
    for value, key in enumerate(KEYS):
        p.label(key)
        p.set(KEY, value)
        p.jump("end")
    p.label("end")
    return p.binary()


def view_slot() -> bytes:
    ids, _ = atlas()
    p = Program()
    magnitude, sign, hundreds, tens = range(9, 13)

    def emit(name, offset=None):
        constant(p, RECT, ids[name])
        if offset is not None:
            p.set(TEMP, 0)
            p.sub(offset, TEMP)
            p.sub(TEMP, RECT)
        p.jump("end")

    def split(unit, digit):
        # First subtract unit - 1 so exact multiples advance the digit.
        # At the first nonpositive result restore the remainder.
        p.set(digit, 0)
        constant(p, Y, unit - 1)
        p.sub(Y, magnitude, f"rest{unit}")
        p.sub(NEG, Y)
        for _ in range(9):
            p.sub(NEG, digit)
            p.sub(Y, magnitude, f"restore{unit}")
        p.label(f"restore{unit}")
        p.sub(ONE, Y)
        p.label(f"rest{unit}")
        p.set(TEMP, 0)
        p.sub(Y, TEMP)
        p.sub(TEMP, magnitude)

    p.copy(STEP, COUNT)
    p.sub(ZERO, COUNT, "base")
    for stage in ("case", "operator", "sign", "hundreds", "tens", "ones"):
        p.sub(ONE, COUNT, stage)
    p.jump("done")
    p.label("base")
    emit("base")
    p.label("case")
    emit("calc")
    p.label("operator")
    p.copy(STATUS, COUNT)
    p.sub(ONE, COUNT)
    p.sub(ONE, COUNT, "normal")
    emit("error")
    p.label("normal")
    emit("op0", OP)
    p.label("sign")
    p.copy(STATUS, COUNT)
    p.sub(ONE, COUNT)
    p.sub(ONE, COUNT, "number")
    p.jump("done")
    p.label("number")
    p.set(sign, 0)
    p.set(magnitude, 0)
    p.sub(VALUE, magnitude, "positive")
    p.sub(NEG, sign)
    p.jump("decimal")
    p.label("positive")
    p.copy(VALUE, magnitude)
    p.label("decimal")
    split(100, hundreds)
    split(10, tens)
    # Keep digits for the following steps. Index 10 is a leading space.
    p.sub(ZERO, hundreds, "short")
    p.jump("signed")
    p.label("short")
    p.set(hundreds, 10)
    p.sub(ZERO, tens, "single")
    p.jump("signed")
    p.label("single")
    p.set(tens, 10)
    p.label("signed")
    emit("sign0", sign)
    for name, digit in (("hundreds", hundreds), ("tens", tens), ("ones", magnitude)):
        p.label(name)
        emit(name + "_0", digit)
    p.label("done")
    p.set(RECT, 0)
    p.label("end")
    p.sub(NEG, STEP)
    return p.binary()


def add_rectangles(add):
    c = Canvas(80, 133, INK)
    c.text(22, 4, "CALC", MINT, 2)
    c.box(0, 20, 80, 27, EDGE)
    c.box(2, 22, 76, 23, INK)
    for x, y, w, h, key in BUTTONS:
        x, y = x - 5, y - 10
        face, shadow, ink = EDGE, NIGHT, WHITE
        if key == "AC":
            face, shadow, ink = PINK, RED, INK
        elif key in "+-":
            face, shadow, ink = GOLD, 15, INK
        elif key == "=":
            face, shadow, ink = MINT, 16, INK
        c.key(x, y, w, h, face, shadow)
        if key == "=":
            for dy in (7, 12):
                c.box(x + 14, y + dy, 12, 2, ink)
        else:
            scale = 1 if key == "HOME" else 2
            c.text(x + w // 2, y + (h - 3 - 5 * scale) // 2, key, ink, scale)
    add("calc", 5, 10, c)
    for name, x in (("hundreds", 43), ("tens", 56), ("ones", 69)):
        for i in range(11):
            c = Canvas(9, 15, INK)
            if i < 10:
                c.text(4, 0, str(i), MINT, 3)
            add(f"{name}_{i}", x, 36, c)
    for name, x, symbols, color in (("op", 11, " +-", GOLD), ("sign", 30, " -", MINT)):
        for i, char in enumerate(symbols):
            c = Canvas(9, 15, INK)
            c.text(4, 0, char, color, 3)
            add(name + str(i), x, 36, c)
    c = Canvas(38, 10, INK)
    c.text(19, 0, "ERROR", PINK, 2)
    add("error", 26, 38, c)
