"""Convert an app's drawing ports to raster records on SUBLEQ."""

from tools.xang import raster as ras
from tools.xang.ir import R, Xang

SCREEN = 2_000_000
FUEL = 10_000_000
ROWS = (ras.CUR - 128) // 8
DIRECTORY = ras.DB + 8 * ROWS
HALVES = DIRECTORY + 180
MAX_WIDTH = 32767
# One 180-size directory and a face (width, 80 glyphs, sentinel) per slot.
STRIDE = 180 + 82
PALETTE = SCREEN - ROWS - 1
INK = PALETTE - 1 - ROWS * ras.W
FIXED = INK - ROWS * STRIDE
SIZES = (15, 16, 17, 18, 19, 20, 22, 24, 28, 32, 34, 42, 44)
CHARS = (
    "".join(map(chr, range(32, 127)))
    + "".join(map(chr, range(0x3041, 0x3097)))
    + "".join(map(chr, range(0x30A1, 0x3100)))
    + "、。！？「」年日本語変換月火水木金土時分秒上下左右開始終了入力表示合計"
    + "一二三四五六七八九十百千万円個光種浮隙間抜度今杯飲達成風羽飛先点勝赤組青得加"
)


def font_rom(chars=CHARS, sizes=SIZES, fontface=None):
    """Load at raster.ROM. The application can only access the first 896 words."""
    from tools.host.xang_display import Assets

    atlas = Assets([], fontface=fontface)
    atlas.add([0] * (8 * ROWS + 180))
    atlas.add([i // 2 for i in range(MAX_WIDTH + 1)])
    for size in sorted(set(sizes)):
        if type(size) is not int or not 1 <= size <= 180:
            raise ValueError("font size")
        digits = [atlas.glyph(c, size, True)[0] for c in "-0123456789"]
        pairs = []
        for c in sorted(set(chars)):
            pairs.extend((ord(c), atlas.glyph(c, size, False)[0]))
        table = atlas.add([*digits, *pairs, -1])
        atlas.data[DIRECTORY - ras.ROM + size - 1] = table
    if ras.ROM + len(atlas.data) > FIXED:
        raise ValueError("font ROM too large")
    return atlas.data


def build():
    f = Xang()
    row, slot, db, op, table, ptr, i, a, b, width, count, glyph = R
    f.store(ras.ROM, ras.CUR)
    f.store(PALETTE - 1, 1)
    f.set(0, 0)
    f.label("row")
    f.set(1, 128 + 8 * row)
    f.load(3, slot)
    f.store(PALETTE + row + 1, 0)
    f.eq(op, 0, "next")
    f.le(op, -1, "bad")
    f.le(len(ras.OPS) + 1, op, "bad")
    f.load(7, slot + 1)
    f.le(a, -1, "bad")
    f.le(0x1000000, a, "bad")
    f.store(PALETTE + row + 1, a)
    f.store(PALETTE - 1, row + 2)
    f.set(2, ras.DB + 8 * row)
    f.store(db, op - 1)
    for j in range(1, 6):
        f.store(db + j, slot + j + 1)
    # Each enabled row gets one solid strip of its own palette index.
    f.set(5, INK + ras.W * row)
    f.store(db + 6, ptr)
    f.store(ptr, row + 1)
    n = 1
    while n < ras.W:
        f.copy(ptr, ptr + n, min(n, ras.W - n))
        n *= 2
    f.le(op, 4, "next")

    # Point only the requested size at this row's face. A missing size fails
    # before the raster stage can see a stale face from a previous frame.
    f.load(7, slot + 5)
    f.le(a, 0, "bad")
    f.le(181, a, "bad")
    f.load(4, DIRECTORY + a - 1)
    f.eq(table, 0, "bad")
    f.set(2, FIXED + STRIDE * row)
    f.store(ras.DB + 8 * row + 7, db)
    f.store(db + a - 1, db + 180)
    f.set(2, db + 180)
    f.set(6, 0)
    f.set(9, 0)
    f.eq(op, 6, "digits")

    # Text is a count followed by Unicode scalar values in app state.
    f.load(5, slot + 4)
    f.le(ptr, 39, "bad")
    f.le(128, ptr, "bad")
    f.load(10, ptr)
    f.le(count, -1, "bad")
    f.le(81, count, "bad")
    f.le(128, ptr + count, "bad")
    f.label("char")
    f.eq(i, count, "center")
    f.load(7, ptr + i + 1)
    f.set(8, table + 11)
    f.label("lookup")
    f.load(11, b)
    f.le(glyph, -1, "bad")
    f.eq(glyph, a, "glyph")
    f.le(a, glyph, "bad")
    f.set(8, b + 2)
    f.goto("lookup")
    f.label("glyph")
    f.load(11, b + 1)
    f.store(db + i + 1, glyph)
    f.load(11, glyph)
    f.set(9, width + glyph)
    f.set(6, i + 1)
    f.goto("char")
    f.label("center")
    f.le(MAX_WIDTH + 1, width, "bad")
    f.copy(HALVES + width, db, 1)
    f.store(db + i + 1, 0)
    f.goto("next")

    f.label("digits")
    f.copy(table, db, 11)
    f.load(7, table + 1)
    f.load(7, a)
    f.label("width")
    f.le(MAX_WIDTH + 1, width, "bad")
    f.copy(HALVES + width, db + 11 + i, 1)
    f.set(9, width + a)
    f.set(6, i + 1)
    f.le(i, 11, "width")
    f.label("next")
    f.set(0, row + 1)
    f.le(row + 1, ROWS, "row")
    f.ok()
    f.label("bad")
    f.fail()
    return f


BUILDERS = {"assets.bin": build}
