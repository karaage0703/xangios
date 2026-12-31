"""Offline definitions of root controllers and their bounded stage bindings."""

from tools.xang import assets, kana, raster, romaji
from tools.xang.ir import R, Xang

SCREEN = assets.SCREEN
INPUT = SCREEN
STATE = INPUT + 4
FRONT = STATE + 104
FRAME_WORDS = FRONT + raster.W * raster.H
DICT = 16000

# Each stage only sees its working memory, never the committed state or pixels.
EVENT = [
    (None, 0, raster.CUR, 30000),
    ("assets.bin", 0, SCREEN, assets.FUEL),
    ("raster.bin", 0, SCREEN, raster.LIMIT),
]


def conversion(dictionary_words):
    return [
        ("romaji.bin", 0, romaji.WORDS, romaji.FUEL),
        ("kana.bin", DICT, dictionary_words, kana.FUEL),
    ]


def clear(f, start, size):
    f.store(start, 0)
    n = 1
    while n < size:
        f.copy(start, start + n, min(n, size - n))
        n *= 2


def event():
    f = Xang()
    for i in range(4):
        f.load(0, INPUT + i)
        f.le(R[0], -1, "bad")
        f.le(5 if i == 0 else 65536, R[0], "bad")
    clear(f, 0, raster.ROM)
    f.load(0, INPUT)
    f.eq(R[0], 0, "dispatch")
    f.copy(STATE, 24, 104)
    f.label("dispatch")
    f.copy(INPUT, 32, 4)
    f.call(1)
    f.call(2)
    f.call(3)
    # No stage can see the committed state or front buffer.
    f.copy(24, STATE, 104)
    f.copy(raster.FB, FRONT, raster.W * raster.H)
    f.ok()
    f.label("bad")
    f.fail()
    return f


def convert():
    f = Xang()
    # Finalize this reading and validate candidate indexes before either
    # decoder can consume user-provided input. Cell 27 holds their count.
    f.load(0, 27)
    f.le(R[0], -1, "bad")
    f.le(kana.MAX + 1, R[0], "bad")
    f.label("choice")
    f.eq(R[0], 0, "decode")
    f.set(0, R[0] - 1)
    f.load(1, DICT + kana.CHOICE + R[0])
    f.le(R[1], -2, "bad")
    f.le(10001, R[1], "bad")
    f.goto("choice")
    f.label("decode")
    f.store(25, 1)
    f.call(1)
    f.load(0, 26)
    f.le(R[0], -1, "bad")
    f.le(kana.MAX + 1, R[0], "bad")
    f.store(DICT + 24, R[0])
    f.copy(romaji.OUT, DICT + kana.SRC, R[0])
    f.call(2)
    f.ok()
    f.label("bad")
    f.fail()
    return f


BUILDERS = {"event.bin": event, "convert.bin": convert}
