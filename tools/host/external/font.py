"""Pre-render Noto into RGB rows. Only the ROM builder imports Pillow."""

import ctypes as ct
from array import array
from pathlib import Path

from tools.xang.ir import Xang, R
from tools.host.external import skin

FB = 100_000
ROM = 400_000
BMP = 65536
SQUARE = ord("□")
STYLES = (
    (0xEFF3FF, 0x101020),
    (0xEFF3FF, 0x242543),
    (0x62F5CE, 0x101020),
    (0xB2B3D0, 0x101020),
    (0x101020, 0x62F5CE),
    (0x62F5CE, 0x242543),
)
GLYPH = 16 * 16
BLOCK = GLYPH * len(STYLES)


def _characters():
    codes = set(range(32, 127))
    for row in range(1, 85):
        for col in range(1, 95):
            try:
                codes.add(ord(bytes((160 + row, 160 + col)).decode("euc_jp")))
            except UnicodeDecodeError:
                continue
    codes.update(range(0x3041, 0x3097))
    codes.update(range(0x3099, 0x3100))
    codes.update(range(0xFF01, 0xFF60))
    codes.update(map(ord, "～－￠￡￢∥·"))
    return sorted(codes)


def _palette(fg, bg):
    def blend(alpha):
        color = 0
        for shift in (0, 8, 16):
            ink = (fg >> shift) & 255
            paper = (bg >> shift) & 255
            color |= ((ink * alpha + paper * (255 - alpha) + 127) // 255) << shift
        return color

    return [blend(a) for a in range(256)]


def build(path: Path, *, compact=False):
    from PIL import Image, ImageDraw, ImageFont

    face = ImageFont.truetype(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 16
    )
    if face.getname()[0] != "Noto Sans CJK JP":
        raise ValueError("expected Japanese face")
    codes = _characters()
    base = ROM + BMP
    index = array("i", [base + codes.index(SQUARE) * BLOCK]) * BMP
    for i, code in enumerate(codes):
        index[code] = base + i * BLOCK
    palettes = [_palette(*style) for style in STYLES]
    with path.open("xb") as stream:
        index.tofile(stream)
        if compact:
            # The portable launcher expands the six RGB planes on first use.
            for palette in palettes:
                array("i", palette).tofile(stream)
        for code in codes:
            width = 8 if code < 128 else 16
            mask = Image.new("L", (32, 32))
            ImageDraw.Draw(mask).text((4, 20), chr(code), 255, font=face, anchor="ls")
            tile = Image.new("L", (16, 16))
            box = mask.getbbox()
            if box:
                ink = mask.crop(box)
                w, h = min(width, ink.width), min(16, ink.height)
                if ink.size != (w, h):
                    ink = ink.resize((w, h), Image.Resampling.LANCZOS)
                x = (
                    (width - w) // 2
                    if width == 8
                    else min(width - w, max(0, box[0] - 4))
                )
                tile.paste(ink, (x, min(16 - h, max(0, box[1] - 6))))
            pixels = tile.tobytes()
            if compact:
                stream.write(pixels)
            else:
                array("i", (p[a] for p in palettes for a in pixels)).tofile(stream)


def words(path: Path):
    size = path.stat().st_size
    if size < (BMP + BLOCK) * 4 or (size - BMP * 4) % (BLOCK * 4):
        raise ValueError("invalid font ROM size")
    return ROM + size // 4


def _recolor(pixels):
    bg, panel, accent, ink, muted = skin.PALETTE[:5]
    styles = (
        (ink, bg),
        (ink, panel),
        (accent, bg),
        (muted, bg),
        (bg, accent),
        (accent, panel),
    )
    if styles == STYLES:
        return

    # Rounding merges two pairs of levels in style 0. Style 1 resolves both.
    pairs = zip(_palette(*STYLES[0]), _palette(*STYLES[1]))
    levels = {pair: alpha for alpha, pair in enumerate(pairs)}
    tables = []
    for style in styles:
        rgb = array("i", _palette(*style)).tobytes()
        tables.append([rgb[channel::4] for channel in range(4)])

    for start in range(0, len(pixels), BLOCK):
        block = pixels[start : start + BLOCK]
        pairs = zip(block[:GLYPH], block[GLYPH : 2 * GLYPH])
        try:
            mask = bytes(map(levels.__getitem__, pairs))
        except KeyError:
            # Nonstandard devices can supply synthetic, already colored tiles.
            continue
        for i, channels in enumerate(tables):
            tile = block[i * GLYPH : (i + 1) * GLYPH].cast("B")
            for channel, table in enumerate(channels):
                tile[channel::4] = mask.translate(table)


def install(ram, path: Path):
    end = words(path)
    if not isinstance(ram, ct.Array) or ram._type_ is not ct.c_int32:
        raise TypeError("expected int32 RAM")
    if len(ram) < end:
        raise ValueError("insufficient RAM")
    target = memoryview(ram).cast("B")[ROM * 4 : end * 4]
    with path.open("rb") as stream:
        if stream.readinto(target) != len(target):
            raise ValueError("short font ROM")
    base = ROM + BMP
    for addr in target.cast("i")[:BMP]:
        if not base <= addr <= end - BLOCK or (addr - base) % BLOCK:
            raise ValueError("invalid glyph pointer")
    _recolor(target.cast("i")[BMP:])


def paint() -> Xang:
    """Render commands without scratch RAM. y tracks the first of 16 ink rows."""
    f = Xang()
    cmd, ptr, end, x, y, dst, right, top, bottom, style, src, width = R
    f.set(0, 2048)
    f.label("command")
    f.load(2, 40)
    f.le(end, 0, "done")
    f.le(65, end, "invalid")
    f.le(2048 + end * 8, cmd, "done")
    f.load(1, cmd)
    f.le(ptr, -1, "invalid")
    # Strings may occupy either non-framebuffer interval below the ROM.
    f.set(5, FB)
    f.le(ptr, FB - 1, "string")
    f.le(ptr, FB + 400 * 740 - 1, "invalid")
    f.le(ROM, ptr, "invalid")
    f.set(5, ROM)
    f.label("string")
    f.load(2, ptr)
    f.le(end, 0, "next")
    f.le(dst - ptr, end, "invalid")
    f.set(2, ptr + end)
    f.load(3, cmd + 1)
    f.load(4, cmd + 2)
    f.load(6, cmd + 3)
    f.load(7, cmd + 4)
    f.load(8, cmd + 5)
    f.load(9, cmd + 6)
    f.le(style, -1, "invalid")
    f.le(len(STYLES), style, "invalid")
    f.set(9, style * GLYPH)
    f.le(400, x, "next")
    f.le(right, 7, "next")
    f.set(6, x + right)
    f.le(right, 400, "limit")
    f.set(6, 400)
    f.label("limit")
    f.le(0, top, "top")
    f.set(7, 0)
    f.label("top")
    f.le(bottom, 740, "bottom")
    f.set(8, 740)
    f.label("bottom")
    f.le(bottom, top, "next")
    f.le(bottom, y, "next")
    f.set(4, y + 4)

    f.label("char")
    f.le(end, ptr, "next")
    f.le(bottom, y, "next")
    f.set(1, ptr + 1)
    f.load(10, ptr)
    f.le(src, 0, "unknown")
    f.eq(src, 10, "newline")
    f.le(BMP, src, "unknown")
    f.goto("measure")
    f.label("unknown")
    f.set(10, SQUARE)
    f.label("measure")
    f.set(11, 16)
    f.le(128, src, "wrap")
    f.set(11, 8)
    f.label("wrap")
    f.le(x + width, right, "draw")
    f.load(5, cmd + 1)
    # A box narrower than one glyph cannot show it, even on a fresh line.
    f.le(right, dst + width - 1, "char")
    f.set(3, dst)
    f.set(4, y + 24)
    f.le(bottom, y, "next")
    f.label("draw")
    f.le(x, -1, "advance")
    f.le(y + 16, top, "advance")
    f.load(10, ROM + src)
    f.set(10, src + style)
    f.set(5, FB + y * 400 + x)
    # Unroll the common case to avoid re-entering the controller for each
    # row's clip checks, counter, address increments and backward branch.
    f.le(y, top - 1, "clip")
    f.le(bottom, y + 15, "clip")
    for row in range(16):
        f.copy(src + row * 16, dst + row * 400, width)
    f.label("advance")
    f.set(3, x + width)
    f.goto("char")
    f.label("newline")
    f.load(3, cmd + 1)
    f.set(4, y + 24)
    f.goto("char")
    f.label("next")
    f.set(0, cmd + 8)
    f.goto("command")
    f.label("clip")
    for row in range(16):
        f.le(y + row, top - 1, ("skip", row))
        f.le(bottom, y + row, "advance")
        f.copy(src + row * 16, dst + row * 400, width)
        f.label(("skip", row))
    f.goto("advance")
    f.label("invalid")
    f.fail()
    f.label("done")
    f.ok()
    return f


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build the shell font ROM.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    build(args.output, compact=args.compact)
