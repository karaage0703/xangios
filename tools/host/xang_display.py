"""Assemble literal assets once. During a frame only run the saved image and encode VRAM."""

import ctypes as ct
import re
import struct
import zlib
from array import array
from functools import lru_cache

from PIL import ImageFont

from tools.xang import IMAGES
from tools.xang.emitter import verify_image as verify
from tools.xang.raster import FB, LIMIT, OPS, ROM, H, W, build
from tools.host.transfer import port

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
MAX_WORDS = 2_000_000
INK = bytes(int(i >= 104) for i in range(256))


@lru_cache(maxsize=1)
def firmware():
    image = (IMAGES / "raster.bin").read_bytes()
    if not verify(build(), image):
        raise ValueError("invalid display firmware")
    return image


@lru_cache(maxsize=12)
def font(size):
    return ImageFont.truetype(FONT, size, index=0, layout_engine=ImageFont.Layout.BASIC)


class Assets:
    """Build an address table from the compiler's static ROM, never from frame input."""

    def __init__(self, rows, width=W, height=H, prepare=None, fontface=None):
        self.base = FB + width * height
        self.width = width
        self.fontface = fontface
        self.data = array("i", [128 + 8 * len(rows)])
        self.data.extend(10**j for j in reversed(range(10)))
        self.data.extend(i // 2 for i in range(width + 1))
        db = self.base + len(self.data)
        self.data.extend([0] * (8 * len(rows)))
        self.glyphs = {}
        self.faces = {}
        inks = {}
        palette = bytearray(3)

        def ink(color):
            if color not in inks:
                inks[color] = self.add([len(palette) // 3] * width)
                palette.extend(bytes.fromhex(color[1:]))
            return inks[color]

        stream = prepare(self, ink) if prepare else 0
        for i, row in enumerate(rows):
            op, *args, color = row
            ink(color)
            values = [0 if isinstance(v, str) or v is None else v for v in args]
            fixed = self.add(values)
            links = [0] * 5
            for j, v in enumerate(args):
                links[j] = 129 + i * 8 + j if v is None else fixed + j
            face = stream if op == "run" else 0
            if op in ("text", "number"):
                face = self.face(args[2] if op == "text" else None, args[3])
            offset = db - self.base + 8 * i
            self.data[offset : offset + 8] = array(
                "i", [(OPS + ("run",)).index(op), *links, inks[color], face]
            )
        self.palette = bytes(palette)

    def add(self, values):
        start = self.base + len(self.data)
        self.data.extend(values)
        if len(self.data) > MAX_WORDS:
            raise ValueError("フォントの種類を減らすかサイズを固定してください")
        return start

    def glyph(self, ch, size, mono):
        key = ch, size, mono
        if key in self.glyphs:
            return self.glyphs[key]
        face = self.fontface(ch, size) if self.fontface else font(size)
        mask, (x, y) = face.getmask2(ch, mode="L", anchor="ls")
        step = max(1, round(face.getlength(ch)))
        if mono:
            cell = max(1, round(face.getlength("0")))
            x += (cell - step) // 2
            step = cell
        y += round(size * 0.37)
        width, height = mask.size
        bitmap = bytes(mask).translate(INK)
        runs = []
        for j in range(height):
            for span in re.finditer(b"\x01+", bitmap[j * width : (j + 1) * width]):
                left = x + span.start()
                runs.extend(((y + j) * self.width + left, span.end() - span.start(), left, y + j))
        end = self.base + len(self.data) + 6 + len(runs)
        address = self.add([step, end, x, x + width, y, y + height, *runs])
        self.glyphs[key] = (address, step)
        return address, step

    def face(self, text, fixed):
        key = text, fixed
        if key in self.faces:
            return self.faces[key]
        lookup = []
        sizes = range(1, 181) if fixed is None else [max(1, min(180, fixed))]
        for size in sizes:
            chars = "-0123456789" if text is None else text
            glyphs = [self.glyph(ch, size, text is None) for ch in chars]
            addresses = [g[0] for g in glyphs]
            if text is None:
                meta = addresses + [n * glyphs[1][1] // 2 for n in range(12)]
            else:
                meta = [sum(g[1] for g in glyphs) // 2, *addresses, 0]
            lookup.append(self.add(meta))
        table = self.add(lookup if fixed is None else lookup * 180)
        self.faces[key] = table
        return table


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


HEADER = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 3, 0, 0, 0))
END = chunk(b"IEND", b"")


class Display:
    def __init__(self, rows):
        assets = Assets(rows)
        self.data = assets.data.tobytes()
        self.prefix = HEADER + chunk(b"PLTE", assets.palette)
        self.memory = ct.c_int32 * (ROM + len(assets.data))

    def initial(self, bus):
        if not isinstance(bus, ct.Array) or bus._type_ is not ct.c_int32 or len(bus) != 896:
            raise ValueError("expected a 896-word application frame")
        mem = self.memory()
        ct.memmove(mem, bus, 896 * 4)
        ct.memmove(ct.byref(mem, ROM * 4), self.data, len(self.data))
        return mem

    def render(self, bus):
        mem = self.initial(bus)
        status = port(firmware(), mem, LIMIT)
        if status:
            raise ValueError("描画の処理量または座標の上限を超えました", status)
        # Transfer only. Low byte = one palette index, PNG filter 0 per row.
        pixels = ct.string_at(ct.byref(mem, FB * 4), W * H * 4)[::4]
        scanlines = b"".join(b"\x00" + pixels[i : i + W] for i in range(0, W * H, W))
        return self.prefix + chunk(b"IDAT", zlib.compress(scanlines, 1)) + END
