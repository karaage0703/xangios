"""Prepare the terminal's data ROMs and ABI. No firmware input is needed."""

import argparse
import sys
from array import array
from pathlib import Path

import z3

from tools.xang import (
    assets,
    emitter,
    kana,
    lexicon,
    raster,
    romaji,
)
from tools.xang import pipeline as p


def package(out, font, dictionary):
    if sys.byteorder != "little" or array("i").itemsize != 4:
        raise ValueError("expected little-endian 32-bit words")
    header = []
    assembly = [".section .rodata"]

    def embed(name, raw):
        if not raw or len(raw) % 4 or not name.isidentifier():
            raise ValueError(name)
        (out / name).write_bytes(raw)
        assembly.extend([".balign 4", f".globl {name}", f'{name}: .incbin "{name}"'])
        header.append(f'extern "C" const unsigned char {name}[{len(raw)}];')

    def stages(name, items):
        header.append(f"constexpr xos_stage {name}[] = {{")
        for file, offset, size, fuel in items:
            ptr = "fw_" + Path(file).stem if file else None
            data = f"{ptr}, sizeof({ptr})" if ptr else "nullptr, 0"
            header.append(f"    {{{data}, {offset}, {size}, {fuel}}},")
        header.append("};")

    def rom(name, offset, data, limit):
        if offset + len(data) // 4 > limit:
            raise ValueError(name)
        embed("rom_" + name, data)
        header.append(f"constexpr int at_{name} = {offset};")

    stages("events", p.EVENT)
    stages("conversion", p.conversion(len(dictionary) // 4))
    rom("font", raster.ROM, font.tobytes(), assets.FIXED)
    rom("latin", romaji.TABLE, romaji.ROM, p.DICT)
    rom("words", p.DICT, dictionary, 2**31 - 1)
    constants = {
        "PALETTE": assets.PALETTE,
        "FRAME_SIZE": p.FRAME_WORDS,
        "INPUT": p.INPUT,
        "STATE": p.STATE,
        "FRONT": p.FRONT,
        "WIDTH": raster.W,
        "HEIGHT": raster.H,
        "RAW": romaji.RAW,
        "MAX_TEXT": romaji.MAX_TEXT,
        "CHOICE": kana.CHOICE,
        "OUTPUT": kana.OUT,
    }
    for name, value in constants.items():
        header.append(f"constexpr int {name} = {value};")
    abi = dict(
        zip(
            ("OP_COUNT", "OP_TABLE", "MAX_OPS", "INS_COUNT", "INS_TABLE", "MAX_INS"),
            (
                emitter.N,
                emitter.ROWS,
                emitter.MAX_OPS,
                emitter.RESULT,
                emitter.OUT,
                emitter.MAX_INS,
            ),
            strict=True,
        )
    )
    abi.update({f"OP_{name.upper()}": i for i, name in enumerate(emitter.OPS)})
    for name, value in abi.items():
        header.append(f"static_assert({name} == {value});")
    (out / "layout.hpp").write_text("\n".join(header) + "\n")
    (out / "bundle.S").write_text("\n".join(assembly) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--chars", type=Path, help="additional UTF-8 characters for the atlas")
    parser.add_argument("--sizes", type=int, nargs="+", default=assets.SIZES)
    fonts = parser.add_mutually_exclusive_group()
    fonts.add_argument("--geometry-only", action="store_true")
    fonts.add_argument("--latin", action="store_true", help="Pillow's built-in Latin font")
    parser.add_argument("--terms", type=Path)
    parser.add_argument("--ipadic", type=Path)
    parser.add_argument("--dictionary", nargs=2, metavar=("ROM", "SHA256"))
    args = parser.parse_args()
    args.out.mkdir()
    if args.dictionary and (args.terms or args.ipadic):
        parser.error("choose a compiled dictionary or its source")
    if args.chars and (args.geometry_only or args.latin):
        parser.error("--chars requires the CJK atlas")
    if args.dictionary:
        dictionary = kana.Dictionary(*args.dictionary).data
    elif args.terms or args.ipadic:
        dest = args.out / "dictionary"
        lexicon.build(dest, args.ipadic, args.terms)
        dictionary = dest.read_bytes()
    else:
        # Empty trie. Unknown readings pass through the same decoder.
        dictionary = array(
            "i", [0] * kana.BASE + [kana.MATRIX + 1, kana.MATRIX, 0, 0, 0]
        ).tobytes()
    extra = args.chars.read_text(encoding="utf-8") if args.chars else ""
    if args.latin:
        from functools import cache

        from PIL import ImageFont

        face = cache(ImageFont.load_default)
        font = assets.font_rom(assets.CHARS[:95], args.sizes, lambda ch, size: face(size))
    else:
        font = assets.font_rom(assets.CHARS + extra, () if args.geometry_only else args.sizes)
    package(args.out, font, dictionary)
    print(Path(z3.__file__).parent)


if __name__ == "__main__":
    main()
