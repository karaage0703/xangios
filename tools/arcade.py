"""Generate one forward-only SUBLEQ slot per game. Each call plays one move."""

from struct import pack

ZERO, NEG, ONE, KEY, DRAW, RESULT, INVALID, MOVES = range(8)
BOARD = range(8, 17)
TURN = 17
CURRENT, PREVIOUS, SCORE, LAST = range(8, 12)
TEMP, COUNT = 22, 23


class Program:
    def __init__(self):
        self.code = []
        self.labels = {}

    def sub(self, a, b, target=None):
        self.code.append((a, b, target if target else len(self.code) + 1))

    def label(self, name):
        self.labels[name] = len(self.code)

    def jump(self, name):
        self.sub(ZERO, ZERO, name)

    def set(self, cell, value):
        self.sub(cell, cell)
        for _ in range(value):
            self.sub(NEG, cell)

    def copy(self, src, dst):
        self.set(TEMP, 0)
        self.sub(src, TEMP)
        self.set(dst, 0)
        self.sub(TEMP, dst)

    def select(self, src, prefix, limit):
        # Positive input: branch on the decrement that reaches zero.
        self.copy(src, COUNT)
        for i in range(1, limit + 1):
            self.sub(ONE, COUNT, f"{prefix}{i}")
        self.jump("invalid")

    def binary(self):
        if not 1 <= len(self.code) <= 65535:
            raise ValueError("invalid instruction count")
        data = bytearray(pack("<I", len(self.code)))
        for pc, (a, b, target) in enumerate(self.code):
            dest = self.labels.get(target, target)
            if not (0 <= a < 24 and 0 <= b < 24 and pc < dest <= len(self.code)):
                raise ValueError(f"invalid instruction at {pc}")
            data += pack("<HHH", a, b, dest)
        return bytes(data).ljust(4096, b"\0")


def cross(key):
    yield key
    if key > 3:
        yield key - 3
    if key <= 6:
        yield key + 3
    if key % 3 != 1:
        yield key - 1
    if key % 3:
        yield key + 1


def lights(p):
    # Each reset pattern is the XOR of crosses from a known solution.
    solutions = (
        "1249",
        "2357",
        "1468",
        "12568",
        "13479",
        "24589",
        "134568",
        "123579",
        "2345678",
    )
    p.select(DRAW, "seed", 9)
    for i, keys in enumerate(solutions, 1):
        p.label(f"seed{i}")
        on = set()
        for key in keys:
            on.symmetric_difference_update(cross(int(key)))
        for pos in sorted(on):
            p.sub(NEG, 7 + pos)
        p.jump("done")

    p.label("play")
    p.select(KEY, "tap", 9)
    for key in range(1, 10):
        p.label(f"tap{key}")
        for pos in cross(key):
            cell = 7 + pos
            tag = f"{key}_{pos}"
            p.sub(ZERO, cell, "off" + tag)
            p.sub(cell, cell)
            p.jump("toggled" + tag)
            p.label("off" + tag)
            p.sub(NEG, cell)
            p.label("toggled" + tag)
        p.jump("check")
    p.label("check")
    p.sub(NEG, MOVES)
    p.set(TEMP, 0)
    for cell in BOARD:
        p.sub(cell, TEMP)
    p.sub(NEG, TEMP, "done")  # 1 - number lit
    p.sub(NEG, RESULT)
    p.jump("done")


def lines(p):
    p.sub(NEG, TURN)
    p.jump("done")
    p.label("play")
    p.select(KEY, "place", 9)
    for key, cell in enumerate(BOARD, 1):
        p.label(f"place{key}")
        p.sub(ZERO, cell, f"empty{key}")
        p.jump("invalid")
        p.label(f"empty{key}")
        p.copy(TURN, cell)
        p.jump("check")

    p.label("check")
    p.sub(NEG, MOVES)
    for start, stride in (
        (8, 1),
        (11, 1),
        (14, 1),
        (8, 3),
        (9, 3),
        (10, 3),
        (8, 4),
        (10, 2),
    ):
        skip = f"next{start}_{stride}"
        for i in range(3):
            # Both cell - turn <= 0 and cell - turn + 1 > 0 imply equality.
            match = f"le{start}_{stride}_{i}"
            p.copy(start + stride * i, COUNT)
            p.sub(TURN, COUNT, match)
            p.jump(skip)
            p.label(match)
            p.sub(NEG, COUNT, skip)
        p.copy(TURN, RESULT)
        p.jump("done")
        p.label(skip)
    p.set(COUNT, 9)
    p.sub(MOVES, COUNT, "draw")
    p.set(COUNT, 3)
    p.sub(TURN, COUNT)
    p.copy(COUNT, TURN)
    p.jump("done")
    p.label("draw")
    p.set(RESULT, 3)
    p.jump("done")


def rise(p):
    p.copy(DRAW, CURRENT)
    p.jump("done")
    p.label("play")
    p.select(KEY, "guess", 2)
    for key, a, b in ((1, DRAW, CURRENT), (2, CURRENT, DRAW)):
        p.label(f"guess{key}")
        p.copy(a, COUNT)
        p.sub(b, COUNT, "nonpositive")
        p.jump("correct")
    p.label("nonpositive")
    p.sub(NEG, COUNT, "wrong")
    p.set(LAST, 3)
    p.jump("show")
    p.label("correct")
    p.sub(NEG, SCORE)
    p.set(LAST, 1)
    p.jump("round")
    p.label("wrong")
    p.set(LAST, 2)
    p.label("round")
    p.sub(NEG, MOVES)
    p.set(COUNT, 7)
    p.sub(MOVES, COUNT, "finish")
    p.jump("show")
    p.label("finish")
    p.set(RESULT, 1)
    p.set(COUNT, 4)
    p.sub(SCORE, COUNT, "show")
    p.sub(NEG, RESULT)
    p.label("show")
    p.copy(CURRENT, PREVIOUS)
    p.copy(DRAW, CURRENT)
    p.jump("done")


GAMES = {"lights": lights, "lines": lines, "rise": rise}


def slot_bytes(game):
    p = Program()
    p.set(INVALID, 0)
    p.sub(ZERO, KEY, "nonpositive_key")
    p.sub(ZERO, RESULT, "play")
    p.jump("invalid")
    p.label("nonpositive_key")
    # Adding one is safe even for INT_MIN. Restore the caller's key.
    p.sub(NEG, KEY, "negative")
    for cell in range(KEY, 24):
        if cell != DRAW:
            p.set(cell, 0)
    GAMES[game](p)
    p.label("negative")
    p.sub(ONE, KEY)
    p.label("invalid")
    p.set(INVALID, 1)
    p.label("done")
    p.set(TEMP, 0)
    p.set(COUNT, 0)
    return p.binary()


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", choices=GAMES)
    sys.stdout.buffer.write(slot_bytes(parser.parse_args().game))
