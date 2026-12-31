"""Build the two forward-only panel programs and their opaque RGB565 atlas."""

from struct import pack

from tools.arcade import (
    BOARD,
    COUNT,
    CURRENT,
    INVALID,
    KEY,
    LAST,
    MOVES,
    NEG,
    ONE,
    PREVIOUS,
    RESULT,
    SCORE,
    TEMP,
    TURN,
    ZERO,
    Program,
)
from tools.panel_apps import APPS, ORDER, cards

MODE, X, Y, STEP = range(18, 22)
RECT = X


def constant(p, dst, value):
    """Binary expansion using TEMP as the negated partial sum."""
    bits = bin(value)[2:]
    p.set(dst, int(bits[:3], 2))
    for bit in bits[3:]:
        p.set(TEMP, 0)
        p.sub(dst, TEMP)
        p.sub(TEMP, dst)
        if bit == "1":
            p.sub(NEG, dst)


def input_slot(order=ORDER, apps=APPS) -> bytes:
    p = Program()

    def below(cell, limit, target):
        constant(p, COUNT, limit)
        p.sub(cell, COUNT, len(p.code) + 2)
        p.jump(target)

    p.set(KEY, 0)
    p.sub(ONE, KEY)
    p.sub(ZERO, MODE, "menu")
    below(Y, 134, "play")
    below(Y, 154, "nav")
    p.jump("end")
    p.label("nav")
    below(X, 5, "end")
    below(X, 43, "reset")
    below(X, 47, "end")
    below(X, 85, "home")
    p.jump("end")
    p.label("home")
    p.set(MODE, 0)
    p.jump("end")
    p.label("play")
    p.sub(ZERO, RESULT, "active")
    p.jump("end")
    p.label("active")
    below(MODE, 3, "grid")
    below(Y, 98, "end")
    below(Y, 121, "guess")
    p.jump("end")
    p.label("guess")
    below(X, 5, "end")
    below(X, 43, "high")
    below(X, 47, "end")
    below(X, 85, "low")
    p.jump("end")
    for name, key in (("high", 1), ("low", 2)):
        p.label(name)
        p.set(KEY, key)
        p.jump("end")

    p.label("grid")
    below(X, 9, "end")
    below(Y, 42, "end")
    for row in range(3):
        below(Y, 66 + 24 * row, f"row{row}")
    p.jump("end")
    for row in range(3):
        p.label(f"row{row}")
        p.set(KEY, 1 + row * 3)
        p.jump("column")
    p.label("column")
    for col in range(3):
        below(X, 33 + 24 * col, "end")
        p.sub(NEG, KEY)
    p.set(KEY, 0)
    p.sub(ONE, KEY)
    p.jump("end")

    p.label("menu")
    below(X, 5, "end")
    below(X, 85, "cards")
    p.jump("end")
    p.label("cards")
    for i, (y, height, _, _) in enumerate(cards(order, apps)):
        below(Y, y, "end")
        below(Y, y + height, f"game{i}")
    p.jump("end")
    for i, (_, _, mode, _) in enumerate(cards(order, apps)):
        p.label(f"game{i}")
        p.set(MODE, mode)
        p.jump("reset")
    p.label("reset")
    p.set(KEY, 0)
    p.label("end")
    return p.binary()


def view_slot() -> bytes:
    ids, _ = atlas()
    p = Program()

    def emit(name, cell=None):
        constant(p, RECT, ids[name])
        if cell is not None:
            p.set(TEMP, 0)
            p.sub(cell, TEMP)
            p.sub(TEMP, RECT)
        p.jump("end")

    def stages(names):
        p.copy(STEP, COUNT)
        p.sub(ZERO, COUNT, names[0])
        for name in names[1:]:
            p.sub(ONE, COUNT, name)
        p.jump("done")

    p.sub(ZERO, MODE, "home")
    p.copy(MODE, COUNT)
    p.sub(ONE, COUNT)
    p.sub(ONE, COUNT, "board")
    stages(
        [
            "base",
            "nav",
            "title",
            "stats",
            "number",
            "prev",
            "score",
            "round",
            "feedback",
            "choices",
        ]
    )
    p.label("home")
    labels = [f"card{i}" for i in range(len(ORDER))]
    stages(["base", "logo", *labels])
    p.label("board")
    stages(["base", "nav", "title", "status", "moves", "tens", "ones", *BOARD_LABELS])
    for name in ("logo", *labels, "stats", "nav", "moves"):
        p.label(name)
        emit(name)
    # Repeated subtraction, unrolled to bound latency. Show 99+ above 99.
    p.label("tens")
    constant(p, RECT, ids["tens0"])
    p.jump("digits")
    p.label("ones")
    constant(p, RECT, ids["ones0"])
    p.label("digits")
    p.copy(MOVES, COUNT)
    p.set(Y, 9)
    p.sub(Y, COUNT, "digit")
    p.sub(NEG, RECT)
    p.sub(NEG, Y)
    for _ in range(9):
        p.sub(Y, COUNT, "digit")
        p.sub(NEG, RECT)
    p.jump("end")
    p.label("digit")
    constant(p, Y, ids["ones0"])
    p.sub(RECT, Y, "units")
    p.jump("end")
    p.label("units")
    constant(p, RECT, ids["ones0"] + 9)
    p.set(TEMP, 0)
    p.sub(COUNT, TEMP)
    p.sub(TEMP, RECT)
    p.jump("end")
    p.label("base")
    emit("base")
    p.label("title")
    emit("base", MODE)  # three consecutive headings after base
    p.label("number")
    emit("zero", CURRENT)
    p.label("prev")
    emit("blank", PREVIOUS)
    p.label("score")
    emit("score", SCORE)
    p.label("round")
    emit("round", MOVES)
    p.label("feedback")
    p.sub(ZERO, RESULT, "last")
    emit("last3", RESULT)
    p.label("last")
    emit("last0", LAST)
    p.label("choices")
    p.sub(ZERO, RESULT, "buttons")
    p.jump("done")
    p.label("buttons")
    emit("choices")

    p.label("status")
    p.copy(MODE, COUNT)
    p.sub(ONE, COUNT, "lights")
    p.sub(ZERO, RESULT, "playing")
    emit("taken", RESULT)
    p.label("playing")
    p.sub(ZERO, INVALID, "turn")
    emit("taken")
    p.label("turn")
    emit("clear", TURN)
    p.label("lights")
    emit("tap", RESULT)

    # Each position owns four consecutive IDs: empty, X, O, lit.
    for label, cell in zip(BOARD_LABELS, BOARD):
        p.label(label)
        p.copy(cell, Y)
        p.jump("tile")
    p.label("tile")
    # Board steps start at 7, with four consecutive variants per tile.
    constant(p, RECT, ids[BOARD_LABELS[0]] - 4 * 7)
    p.set(TEMP, 0)
    p.sub(STEP, TEMP)
    for _ in range(4):
        p.sub(TEMP, RECT)
    p.sub(ZERO, Y, "end")
    p.copy(MODE, COUNT)
    p.sub(ONE, COUNT, "lit")
    p.set(TEMP, 0)
    p.sub(Y, TEMP)
    p.sub(TEMP, RECT)
    p.jump("end")
    p.label("lit")
    for _ in range(3):
        p.sub(NEG, RECT)
    p.jump("end")
    p.label("done")
    p.set(RECT, 0)
    p.label("end")
    p.sub(NEG, STEP)
    return p.binary()


BOARD_LABELS = tuple(f"tile{i}" for i in BOARD)
# Five rows of three bits, top to bottom.
FONT = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /-+>",
        (
            "25755",
            "65656",
            "34443",
            "65556",
            "74647",
            "74644",
            "34553",
            "55755",
            "72227",
            "11152",
            "55655",
            "44447",
            "57755",
            "57775",
            "25552",
            "65644",
            "25573",
            "65655",
            "34216",
            "72222",
            "55557",
            "55552",
            "55775",
            "55255",
            "55222",
            "71247",
            "75557",
            "26227",
            "71747",
            "71717",
            "55711",
            "74717",
            "74757",
            "71122",
            "75757",
            "75717",
            "00000",
            "11244",
            "00700",
            "02720",
            "42124",
        ),
    )
)

INK, NIGHT, EDGE, BLUE, LILAC, WHITE, GOLD, MINT, PINK, RED = range(10)
COLORS = (
    0x100F29,
    0x1C1C42,
    0x343465,
    0x5263AA,
    0xABAFF2,
    0xFFF7DA,
    0xFFCE62,
    0x62F5CE,
    0xFF86A2,
    0xCB516F,
    0x493875,
    0x704585,
    0xAC568B,
    0xE57386,
    0xFFA375,
    0xEC884F,
    0x259997,
)


class Canvas:
    def __init__(self, w, h, color=NIGHT):
        self.w, self.h = w, h
        self.pixels = bytearray([color]) * (w * h)

    def box(self, x, y, w, h, color):
        assert 0 <= x <= x + w <= self.w and 0 <= y <= y + h <= self.h
        for j in range(y, y + h):
            start = j * self.w + x
            self.pixels[start : start + w] = bytes([color]) * w

    def text(self, cx, y, word, color=WHITE, scale=1):
        x = cx - (4 * len(word) - 1) * scale // 2
        for ch in word:
            for j, row in enumerate(FONT[ch]):
                for i in range(3):
                    if int(row) & (4 >> i):
                        self.box(x + i * scale, y + j * scale, scale, scale, color)
            x += 4 * scale

    def key(self, x, y, w, h, face, shadow):
        for dy, height, color in ((0, h, INK), (1, h - 2, shadow), (1, h - 5, face)):
            self.box(x + 3, y + dy, w - 6, height, color)
            self.box(x + 1, y + dy + 2, w - 2, height - 4, color)
        self.box(x + 4, y + 1, w - 8, 1, WHITE)


def sky():
    c = Canvas(90, 160)
    for i, color in enumerate((EDGE, 10, 11, 12, 13, 14)):
        y = 73 + 12 * i
        c.box(0, y, 90, 160 - y, color)
    for i in range(81):
        x, y = 1 + (i * 47) % 88, 1 + (i * i * 7 + i * 31) % 105
        if 9 <= x <= 80 and y < 41:
            continue
        c.box(x, y, 1, 1, (BLUE, LILAC, EDGE)[i % 3])
    for x, y in ((7, 18), (81, 7), (80, 35), (9, 36), (3, 91)):
        c.box(x - 2, y, 5, 1, LILAC)
        c.box(x, y - 2, 1, 5, LILAC)
        c.box(x, y, 1, 1, WHITE)
    for y in range(128, 149):
        r = int((110 - (y - 138) ** 2) ** 0.5)
        if y < 139 or y % 3:
            c.box(45 - r, y, 2 * r + 1, 1, GOLD if y > 137 else WHITE)
    for x in range(90):
        for peaks, color in (
            (((7, 129), (27, 137), (68, 132), (85, 127)), 11),
            (((0, 134), (21, 142), (78, 137)), EDGE),
        ):
            y = min(h + abs(x - a) * 2 // 3 for a, h in peaks)
            if y < 148:
                c.box(x, y, 1, 148 - y, color)
    c.box(0, 148, 90, 12, 10)
    for i in range(35):
        c.box(i * 37 % 84, 148 + i * 7 % 12, 5, 1, 12)
    for i in range(6):
        c.box(34 + i * 2 + i % 2, 148 + 2 * i, 21 - i * 3, 1, 14)
    for x in range(90):
        h = max(1, 12 - min(x, 89 - x) // 2 + x % 3)
        c.box(x, 160 - h, 1, h, INK)
    return c


def menu(order=ORDER, apps=APPS):
    c = sky()
    c.text(45, 4, "P O C K E T", MINT)
    for y, color in ((16, RED), (14, GOLD), (13, WHITE)):
        c.text(45, y, "ARCADE", color, 3)
    c.text(45, 35, "TAP TO PLAY", LILAC)
    for y, height, _, app in cards(order, apps):
        color = {"lights": GOLD, "lines": MINT, "rise": PINK}.get(app.name, LILAC)
        c.key(5, y, 80, height, EDGE, INK)
        if height == 27:
            c.box(8, y + 4, 20, 16, NIGHT)
        if app.name == "lights":
            for k in range(9):
                c.box(
                    11 + 5 * (k % 3),
                    y + 5 + 5 * (k // 3),
                    4,
                    4,
                    BLUE if k % 2 == 0 and k != 4 else GOLD,
                )
        elif app.name == "lines":
            c.text(14, y + 6, "X", MINT, 2)
            c.text(22, y + 8, "O", PINK, 2)
        elif app.name == "rise":
            for j in range(6):
                c.box(12 + j, y + 11 - j, 12 - 2 * j, 1, MINT)
                c.box(12 + j, y + 13 + j, 12 - 2 * j, 1, PINK)
        elif app.name == "calc":
            c.box(11, y + 3, 14, 12, LILAC)
            c.box(13, y + 4, 10, 3, INK)
            c.box(19, y + 5, 3, 1, MINT)
            for x in (13, 17, 21):
                for dy in (8, 11):
                    c.box(x, y + dy, 2, 2, NIGHT if x < 21 else RED)
        c.text(52, y + 4, app.title, color, 2)
        if height == 27:
            c.text(53, y + 16, app.hint)
        c.text(80, y + (10 if height == 27 else 7), ">", color)
    return c


def atlas(order=ORDER, apps=APPS):
    ids, offsets = {}, {}
    data = bytearray(512 + 256 * 8)
    for i, rgb in enumerate(COLORS):
        value = (rgb >> 8 & 0xF800) | (rgb >> 5 & 0x7E0) | (rgb >> 3 & 31)
        data[2 * i : 2 * i + 2] = pack("<H", value)

    def add(name, x, y, c):
        assert name not in ids and len(ids) < 255
        assert x + c.w <= 90 and y + c.h <= 160
        pixels = bytes(c.pixels)
        if pixels not in offsets:
            offsets[pixels] = len(data)
            data.extend(pixels)
        at = 512 + 8 * len(ids)
        data[at : at + 8] = pack("<BBBBI", x, y, c.w, c.h, offsets[pixels])
        ids[name] = len(ids) + 1

    add("base", 0, 0, sky())
    for title, color, hint in (
        ("LIGHTS", GOLD, "TURN ALL OFF"),
        ("LINES", MINT, "3 IN A ROW"),
        ("RISE", PINK, "GUESS NEXT 1-9"),
    ):
        c = Canvas(58, 21)
        c.text(29, 1, title, RED, 2)
        c.text(29, 0, title, color, 2)
        c.text(29, 16, hint, LILAC)
        add(title, 16, 5, c)

    home = menu(order, apps)
    # The stored view emits four card IDs. Crop the background for unused IDs.
    for name, x, y, w, h in [("logo", 10, 4, 70, 36)] + [
        (f"card{i}", 5, y, 80, h) for i, (y, h, _, _) in enumerate(cards())
    ]:
        c = Canvas(w, h)
        for j in range(h):
            start = (y + j) * 90 + x
            c.pixels[j * w : (j + 1) * w] = home.pixels[start : start + w]
        add(name, x, y, c)
    c = Canvas(80, 20, INK)
    for x, label in ((0, "RESET"), (42, "HOME")):
        c.key(x, 0, 38, 20, EDGE, INK)
        c.text(x + 19, 6, label)
    add("nav", 5, 134, c)
    c = Canvas(34, 7, EDGE)
    c.text(11, 1, "MOVES")
    add("moves", 28, 119, c)
    for name, x in (("tens", 51), ("ones", 55)):
        for i in range(11):
            c = Canvas(7 if i == 10 and name == "ones" else 3, 5, EDGE)
            c.text(c.w // 2, 0, str(i) if i < 10 else ("9" if name == "tens" else "9+"))
            add(name + str(i), x, 120, c)

    for name, word in zip(
        ("tap", "clear", "x", "o", "taken", "winx", "wino", "draw"),
        (
            "TAP A TILE",
            "ALL CLEAR",
            "X TO PLAY",
            "O TO PLAY",
            "TILE TAKEN",
            "X WINS",
            "O WINS",
            "DRAW",
        ),
    ):
        c = Canvas(42, 7)
        c.text(21, 1, word, GOLD if name in ("clear", "winx", "wino") else WHITE)
        add(name, 24, 31, c)
    for i, label in enumerate(BOARD_LABELS):
        for k, symbol in enumerate(("", "X", "O", "+")):
            c = Canvas(24, 24, INK)
            c.key(1, 1, 22, 22, GOLD if k == 3 else EDGE, 15 if k == 3 else NIGHT)
            if symbol == "X":
                for j in range(10):
                    c.box(6 + j, 5 + j, 3, 2, MINT)
                    c.box(15 - j, 5 + j, 3, 2, MINT)
            elif symbol == "O":
                for j, inset in enumerate((3, 2, 1, 0, 0, 0, 0, 0, 0, 1, 2, 3)):
                    c.box(6 + inset, 5 + j, 12 - 2 * inset, 1, PINK)
                    if 3 <= j < 9:
                        notch = int(j in (3, 8))
                        c.box(9 + notch, 5 + j, 6 - 2 * notch, 1, EDGE)
            elif symbol == "+":
                c.text(12, 3, symbol, INK, 3)
            else:
                c.box(11, 10, 2, 2, BLUE)
            add(label + symbol, 9 + i % 3 * 24, 42 + i // 3 * 24, c)

    # Rise: number and scoreboard are separate opaque strips.
    for i in range(10):
        c = Canvas(12, 20)
        c.text(6, 0, str(i), GOLD, 4)
        add("zero" if not i else f"num{i}", 39, 33, c)
    c = Canvas(80, 15)
    for x, word in ((12, "PREV"), (40, "SCORE"), (68, "PLAY")):
        c.text(x, 0, word, LILAC)
    c.text(70, 9, "/7")
    add("stats", 5, 60, c)
    for name, x, count in (("blank", 16, 10), ("score", 44, 8), ("round", 68, 8)):
        for i in range(count):
            c = Canvas(3, 5)
            c.text(1, 0, "-" if name == "blank" and not i else str(i))
            add(name if not i else name + str(i), x, 69, c)
    for i, word in enumerate(
        ("WIN 4 OF 7", "CORRECT", "MISS", "TIE - RETRY", "YOU WIN", "YOU LOSE")
    ):
        c = Canvas(46, 7, EDGE)
        c.text(23, 1, word, (WHITE, MINT, PINK, GOLD, MINT, PINK)[i])
        add(f"last{i}", 22, 82, c)
    c = Canvas(80, 23, 10)
    for x, word, color, shade in ((0, "HIGH", MINT, 16), (42, "LOW", PINK, RED)):
        c.key(x, 0, 38, 23, color, shade)
        c.text(x + 19, 5, word, INK, 2)
    add("choices", 5, 98, c)
    if "calc" in order:
        from tools.calc_ui import add_rectangles

        add_rectangles(add)
    if len(data) > 58400:
        raise ValueError("panel atlas too large")
    return ids, bytes(data)


def art() -> bytes:
    return atlas()[1]
