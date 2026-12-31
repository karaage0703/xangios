"""SUBLEQ design validation and RGB decoding before frame compilation."""

import json
from functools import cache
from pathlib import Path

from tools.xang.ir import Xang, R
from tools.host import transfer

_COLORS = ("background", "panel", "accent", "ink", "muted", "edge")


@cache
def program():
    f = Xang()
    at, out, ch, end, rgb, size = R[:6]
    f.load(5, 24)
    f.le(size, -1, "bad")
    f.le(9, size, "bad")
    for addr in range(25, 28):
        f.load(5, addr)
        f.le(size, 0, "bad")
    f.load(5, 28)
    f.eq(size, 8, "style")
    f.goto("bad")
    f.label("style")
    for token in ("standard", "terminal"):
        for i, c in enumerate(token):
            f.load(2, 29 + i)
            f.eq(ch, ord(c), (token, i))
            f.goto(token)
            f.label((token, i))
        f.goto("colors")
        f.label(token)
    f.goto("bad")
    f.label("colors")
    f.set(0, 40)
    f.set(1, 88)
    f.label("next")
    f.load(5, at)
    f.eq(size, 7, "prefix")
    f.goto("bad")
    f.label("prefix")
    f.load(2, at + 1)
    f.eq(ch, ord("#"), "init")
    f.goto("bad")
    f.label("init")
    f.set(4, 0)
    f.set(3, at + 8)
    f.set(0, at + 2)
    f.label("digit")
    f.load(2, at)
    for lo, hi, offset in (("0", "9", 0), ("A", "F", 10), ("a", "f", 10)):
        f.le(ch, ord(lo) - 1, "bad")
        f.le(ch, ord(hi), lo)
    f.goto("bad")
    for lo, offset in (("0", 0), ("A", 10), ("a", 10)):
        f.label(lo)
        f.set(4, rgb * 16 + ch - ord(lo) + offset)
        f.goto("accumulate")
    f.label("accumulate")
    f.set(0, at + 1)
    f.le(at + 1, end, "digit")
    f.store(out, rgb)
    f.set(1, out + 1)
    f.le(out, 93, "next")
    for i, color in enumerate((0xA79AFF, 0x191A31, 0xFFCC76)):
        f.store(94 + i, color)
    f.ok()
    f.label("bad")
    f.fail()
    return f.binary()


def load(path):
    return decode(json.loads(path.read_text(encoding="utf-8")))


def decode(data):
    if not isinstance(data, dict) or type(data.get("radius")) is not int:
        raise ValueError("expected design object and integer radius")
    m = [0] * 97
    m[24] = data["radius"]
    for i, key in enumerate(("name", "brand", "prompt")):
        value = data.get(key)
        if isinstance(value, str):
            m[25 + i] = len(value.strip()) if value.isprintable() else -1
    for pos, key in [(28, "style")] + [
        (40 + 8 * i, key) for i, key in enumerate(_COLORS)
    ]:
        value = data.get(key)
        if not isinstance(value, str):
            continue
        m[pos] = len(value)
        chunk = value[: 8 if pos == 28 else 7]
        m[pos + 1 : pos + 1 + len(chunk)] = map(ord, chunk)
    try:
        palette = transfer.run(program(), [], m)[88:97]
    except ValueError as exc:
        raise ValueError(
            "配色は#RRGGBB、角丸は0〜8、styleはstandardかterminalを指定"
        ) from exc
    return data, tuple(palette)


DATA, PALETTE = load(Path(__file__).with_name("skin.json"))
