# /// script
# dependencies = ["pillow>=10"]
# ///
"""Pack the sprite directory and immutable text resources for XAR2."""
import json
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

base = Path(sys.argv[1]).resolve()
font = ImageFont.truetype(sys.argv[2], 24, index=0)
assets = {}
glyphs = {}

def image(index, img, px, py):
    if not 0 < index <= 65535 or index in assets:
        raise ValueError(f"Invalid or duplicate image ID {index}")
    if img.width > 1280 or img.height > 1280:
        raise ValueError(f"Image {index} exceeds player dimensions")
    # Threshold alpha in Pillow so large atlases avoid a Python loop per pixel.
    rgba = img.convert('RGBA')
    mask = rgba.getchannel('A').point(lambda a: 255 if a < 112 else 0)
    rgba.putalpha(0)
    rgba.paste((255, 255, 255, 255), mask=mask)
    buf = rgba.tobytes('raw', 'BGRA')
    assets[index] = (img.width, img.height, px, py, buf)

def glyph(c):
    if c not in glyphs:
        n = len(glyphs)
        index = 1+n if n < 10 else 1000+n
        img = Image.new("RGBA", (round(font.getlength(c)), 32))
        ImageDraw.Draw(img).text((0, 14), c, font=font, fill="white", anchor="lm")
        image(index, img, 0, 16)
        glyphs[c] = index
    return glyphs[c]

for c in '0123456789':
    glyph(c)
for k, label in json.loads((base/'ja.json').read_text()).items():
    codes = [-1-'①②③'.index(c) if c in '①②③' else glyph(c) for c in label]
    if not codes or not 10 < int(k) <= 1009 or int(k) in assets:
        raise ValueError(f"Invalid or duplicate label ID {k}")
    assets[int(k)] = (0, len(codes), 0, 0, struct.pack(f'<{len(codes)}i', *codes))

art = json.loads((base/'art/index.json').read_text())
n = max(max(assets), max(map(int, art), default=0))
if n > 65535:
    raise ValueError("Invalid image ID")
directory = bytearray(4+20*n)
struct.pack_into('<I', directory, 0, n)

with Path(sys.argv[3]).open('wb') as out:
    out.seek(len(directory))

    def emit(i):
        w, h, x, y, blob = assets[i]
        if out.tell() + len(blob) > 1024**3:
            raise ValueError("Atlas exceeds 1 GiB")
        struct.pack_into('<5i', directory, 4+20*(i-1), w, h, x, y, out.tell())
        out.write(blob)
        assets[i] = None  # Keep the ID reserved without retaining the bitmap.

    # Preserve the original ID order even when art and glyph IDs interleave.
    pending = [(i, None) for i in assets] + [(int(k), v) for k, v in art.items()]
    for i, entry in sorted(pending, key=lambda item: item[0]):
        if entry is not None:
            file, x, y = entry
            if Path(file).name != file or not file.endswith(".png"):
                raise ValueError("Expected a local PNG filename")
            with Image.open(base/"art"/file) as img:
                image(i, img, x, y)
        emit(i)
    size = out.tell()
    out.seek(0)
    out.write(directory)
print(len(glyphs), 'glyphs,', len(assets), 'assets,', size, 'bytes')
