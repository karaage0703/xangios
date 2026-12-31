"""Kana-kanji decoder. Each conversion gets private scratch pages."""

import ctypes as ct
from functools import cache
from hashlib import sha256
from pathlib import Path

from tools.xang import IMAGES
from tools.xang.emitter import verify_image
from tools.xang.ir import Xang, R
from tools.host import transfer as cpu

BASE = 8192
MATRIX = BASE + 2

PATH = IMAGES / "kana.bin"
SRC, DP, OUT, CHOICE = 128, 1000, 4000, 6000
MAX = 420
FUEL = 2500000


def build():
    f = Xang()
    n, i, j, node, edge, ch, prev, word, score, cost, ptr, t = R
    f.load(0, 24)
    f.set(1, 0)
    f.store(DP + 1, MATRIX)
    f.label("clear")
    f.le(n, i, "begin")
    f.set(1, i + 1)
    f.store(DP + i * 6, 100000000)
    f.goto("clear")
    f.label("begin")
    f.set(1, 0)
    f.label("source")
    f.le(n, i, "backtrack")
    f.load(6, DP + i * 6)
    f.load(9, DP + 6 + i * 6)
    f.le(cost, prev + 14500, "known")
    f.store(DP + 6 + i * 6, prev + 14500)
    f.store(DP + 7 + i * 6, MATRIX)
    f.store(DP + 8 + i * 6, i)
    f.store(DP + 9 + i * 6, 0)
    f.store(DP + 10 + i * 6, 0)
    f.label("known")
    f.load(3, BASE)
    f.set(2, i)
    f.label("match")
    f.le(n, j, "advance")
    f.load(4, node)
    f.load(5, SRC + j)
    f.label("search")
    f.eq(edge, 0, "advance")
    f.load(11, edge)
    f.eq(t, ch, "found")
    f.le(t, ch, "right")
    f.load(4, edge + 1)
    f.goto("search")
    f.label("right")
    f.load(4, edge + 2)
    f.goto("search")
    f.label("found")
    f.set(2, j + 1)
    f.load(3, edge + 3)
    f.load(11, node + 1)
    f.eq(t, 0, "match")
    f.set(7, node + 2)
    f.label("variants")
    f.eq(word, 0, "match")
    f.load(10, DP + 1 + i * 6)
    f.load(11, word + 2)
    f.load(9, ptr + t)
    f.load(11, word + 1)
    f.set(8, prev + cost + t)
    f.load(10, word + 3)
    f.le(j + 1, n, "internal")
    f.load(9, ptr)
    f.set(8, score + cost)
    f.label("internal")
    f.load(9, DP + j * 6)
    f.le(cost, score, "next")
    f.store(DP + j * 6, score)
    f.store(DP + 1 + j * 6, ptr)
    f.store(DP + 2 + j * 6, i)
    f.store(DP + 3 + j * 6, word)
    f.store(DP + 4 + j * 6, node)
    f.label("next")
    f.load(7, word)
    f.goto("variants")
    f.label("advance")
    f.set(1, i + 1)
    f.goto("source")
    f.label("backtrack")
    f.set(1, n)
    f.set(2, 0)
    f.label("link")
    f.eq(i, 0, "focus")
    f.load(6, DP + 2 + i * 6)
    f.store(DP + 5 + prev * 6, i)
    f.set(1, prev)
    f.set(2, j + 1)
    f.goto("link")
    f.label("focus")
    f.store(27, j)
    f.load(4, 25)
    f.le(0, edge, "positive")
    f.set(4, j - 1)
    f.label("positive")
    f.le(edge + 1, j, "valid")
    f.set(4, 0)
    f.label("valid")
    f.store(31, edge)
    f.set(2, 0)
    f.set(5, 0)
    f.set(8, 0)
    f.label("render")
    f.le(n, i, "done")
    f.load(6, DP + 5 + i * 6)
    f.load(3, DP + 4 + prev * 6)
    f.load(7, DP + 3 + prev * 6)
    f.set(9, 1)
    f.eq(node, 0, "count")
    f.load(9, node + 1)
    f.set(9, cost + 1)
    f.label("count")
    f.load(10, CHOICE + ch)
    f.le(0, ptr, "wrap")
    f.set(10, cost - 1)
    f.label("wrap")
    f.le(ptr + 1, cost, "ready")
    f.set(10, 0)
    f.label("ready")
    f.store(CHOICE + ch, ptr)
    f.eq(ch, edge, "selected")
    f.goto("pick")
    f.label("selected")
    f.store(28, ptr)
    f.store(29, cost)
    f.store(32, score)
    f.label("pick")
    f.eq(word, 0, "literal")
    f.eq(ptr, 0, "copy")
    f.eq(ptr + 1, cost, "literal")
    f.set(11, node + 2)
    f.label("choose")
    f.eq(t, word, "skip")
    f.set(10, ptr - 1)
    f.eq(ptr, 0, "override")
    f.label("skip")
    f.load(11, t)
    f.eq(t, 0, "literal")
    f.goto("choose")
    f.label("override")
    f.set(7, t)
    f.label("copy")
    f.load(9, word + 4)
    f.le(MAX + 1, score + cost, "long")
    f.copy(word + 5, OUT + score, cost)
    f.goto("copied")
    f.label("literal")
    f.set(9, prev - i)
    f.le(MAX + 1, score + cost, "long")
    f.copy(SRC + i, OUT + score, cost)
    f.label("copied")
    f.set(8, score + cost)
    f.eq(ch, edge, "mark")
    f.goto("continue")
    f.label("mark")
    f.store(33, score)
    f.label("continue")
    f.set(1, prev)
    f.set(5, ch + 1)
    f.goto("render")
    f.label("long")
    f.fail()
    f.label("done")
    f.store(30, score)
    f.ok()
    return f


@cache
def firmware():
    raw = PATH.read_bytes()
    verify_image(build(), raw)
    return raw


class Dictionary:
    def __init__(self, path, digest):
        self.data = Path(path).read_bytes()
        if (
            len(self.data) <= MATRIX * 4
            or len(self.data) % 4
            or sha256(self.data).hexdigest() != digest
        ):
            raise ValueError("dictionary")

    def convert(self, text, focus=0, choices=()):

        if (
            type(text) is not str
            or len(text) > MAX
            or type(focus) is not int
            or not -1 <= focus <= MAX
        ):
            raise ValueError("reading")
        if len(choices) > MAX or any(type(x) is not int or not -1 <= x <= 10000 for x in choices):
            raise ValueError("choice")

        m = (ct.c_int32 * (len(self.data) // 4)).from_buffer_copy(self.data)
        m[24:26] = [len(text), focus]
        m[SRC : SRC + len(text)] = list(map(ord, text))
        m[CHOICE : CHOICE + len(choices)] = choices
        status = cpu.port(firmware(), m, FUEL)
        if status:
            raise ValueError("conversion", status)
        return {
            "text": "".join(map(chr, m[OUT : OUT + m[30]])),
            "focus": m[31],
            "parts": m[27],
            "choices": m[CHOICE : CHOICE + m[27]],
            "nth": m[28],
            "total": m[29],
            "span": m[32:34],
        }
