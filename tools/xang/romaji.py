"""Whole-buffer romaji input. Only the saved control image walks the trie."""

import ctypes as ct
from functools import cache

from tools.xang import IMAGES
from tools.xang.emitter import verify_image
from tools.xang.ir import Xang, R
from tools.host.transfer import port

IMAGE_PATH = IMAGES / "romaji.bin"
MAX_TEXT, RAW, OUT, TABLE = 420, 2000, 2500, 4000
FUEL = 100 * MAX_TEXT + 16


def rules():
    """Offline spelling -> (consumed code points, kana)."""
    entries = {}

    def add(key, value, count=None):
        count = count or len(key)
        if key in entries or not 1 <= len(value) <= count <= len(key) <= 4:
            raise ValueError(key)
        entries[key] = count, value

    for stem, kana in [
        ("", "あいうえお"),
        ("k", "かきくけこ"),
        ("g", "がぎぐげご"),
        ("s", "さしすせそ"),
        ("z", "ざじずぜぞ"),
        ("t", "たちつてと"),
        ("d", "だぢづでど"),
        ("n", "なにぬねの"),
        ("h", "はひふへほ"),
        ("b", "ばびぶべぼ"),
        ("p", "ぱぴぷぺぽ"),
        ("m", "まみむめも"),
        ("r", "らりるれろ"),
        ("x", "ぁぃぅぇぉ"),
        ("l", "ぁぃぅぇぉ"),
    ]:
        for vowel, ch in zip("aiueo", kana, strict=True):
            add(stem + vowel, ch)

    for stems, base in [
        ("ky", "き"),
        ("gy", "ぎ"),
        ("sy sh", "し"),
        ("zy jy j", "じ"),
        ("ty cy ch", "ち"),
        ("dy", "ぢ"),
        ("ny", "に"),
        ("hy", "ひ"),
        ("by", "び"),
        ("py", "ぴ"),
        ("my", "み"),
        ("ry", "り"),
        ("fy", "ふ"),
        ("vy", "ゔ"),
    ]:
        for stem in stems.split():
            for vowel, small in zip("aiueo", "ゃぃゅぇょ", strict=True):
                if vowel != "i" or stem not in ("sh", "ch", "j"):
                    add(stem + vowel, base + small)

    for stem, base in [
        ("f", "ふ"),
        ("v", "ゔ"),
        ("ts", "つ"),
        ("kw", "く"),
        ("gw", "ぐ"),
        ("qw", "く"),
        ("sw", "す"),
        ("zw", "ず"),
        ("th", "て"),
        ("dh", "で"),
        ("tw", "と"),
        ("dw", "ど"),
        ("wh", "う"),
    ]:
        for vowel, small in zip("aiueo", "ぁぃぅぇぉ", strict=True):
            if vowel == "u" and stem in ("kw", "gw", "qw", "wh"):
                continue
            if stem in ("th", "dh"):
                small = {"a": "ゃ", "u": "ゅ", "o": "ょ"}.get(vowel, small)
            add(stem + vowel, base if vowel == "u" and stem in ("ts", "f", "v") else base + small)

    pairs = [
        "shi",
        "し",
        "chi",
        "ち",
        "ji",
        "じ",
        "ya",
        "や",
        "yu",
        "ゆ",
        "yo",
        "よ",
        "ye",
        "いぇ",
        "wa",
        "わ",
        "wi",
        "うぃ",
        "wu",
        "う",
        "we",
        "うぇ",
        "wo",
        "を",
        "ca",
        "か",
        "ci",
        "し",
        "cu",
        "く",
        "ce",
        "せ",
        "co",
        "こ",
        "qa",
        "くぁ",
        "qi",
        "くぃ",
        "qu",
        "く",
        "qe",
        "くぇ",
        "qo",
        "くぉ",
        "n'",
        "ん",
        "xn",
        "ん",
        "-",
        "ー",
        ".",
        "。",
        ",",
        "、",
        "[",
        "「",
        "]",
        "」",
        "/",
        "・",
    ]
    for key, kana in zip(pairs[::2], pairs[1::2], strict=True):
        add(key, kana)
    for prefix in "xl":
        for suffix, ch in zip(
            ("ya", "yu", "yo", "wa", "tu", "tsu", "ka", "ke"), "ゃゅょゎっっゕゖ", strict=True
        ):
            add(prefix + suffix, ch)
    for consonant in "bcdfghjklmpqrstvwxyz":
        add(consonant * 2, "っ", 1)
    add("tch", "っ", 1)
    for key in ("mb", "mp"):
        add(key, "ん", 1)
    # nn before a vowel or y leaves the second n for the next syllable.
    for c in "aiueoy":
        add("nn" + c, "ん", 1)
    return entries


def make_rom():
    entries = rules()
    prefixes = sorted({key[:i] for key in entries for i in range(len(key))})
    # Each row has a default and 128 ASCII edges. Positive edges are rows,
    # negative edges point to (consume, output length, output...) records.
    rows = {key: TABLE + 129 * i for i, key in enumerate(prefixes)}
    data = [0] * (129 * len(rows))

    def record(count, kana):
        addr = TABLE + len(data)
        data.extend((count, len(kana), *map(ord, kana)))
        return -addr

    for key in ("n", "nn"):
        data[rows[key] - TABLE] = record(len(key), "ん")
    for key, target in list(rows.items())[1:] + [
        (key, record(*value)) for key, value in entries.items()
    ]:
        base = rows[key[:-1]] - TABLE + 1
        data[base + ord(key[-1])] = data[base + ord(key[-1].upper())] = target
    return rows["n"], bytes((ct.c_int32 * len(data))(*data))


N_ROW, ROM = make_rom()
WORDS = TABLE + len(ROM) // 4


def load_rom(mem):
    """Install once in a private contiguous ctypes int32 RAM."""
    if getattr(mem, "_type_", None) is not ct.c_int32 or len(mem) < WORDS:
        raise ValueError("RAM")
    ct.memmove(ct.byref(mem, TABLE * 4), ROM, len(ROM))


def build():
    f = Xang()
    length, final, i, used, pos, row, ch, edge, count, size, *_ = R
    f.load(0, 24)
    f.load(1, 25)
    f.le(length, -1, "bad")
    f.le(MAX_TEXT + 1, length, "bad")
    f.le(final, -1, "bad")
    f.le(2, final, "bad")
    # i and used start at zero on entry to transfer.
    f.label("scan")
    f.le(length, i, "done")
    f.set(4, i)
    f.set(5, TABLE)
    f.label("probe")
    f.le(length, pos, "end")
    f.load(6, RAW + pos)
    f.le(128, ch, "default")
    f.load(7, row + 1 + ch)
    f.eq(edge, 0, "default")
    f.le(edge, -1, "emit")
    f.set(5, edge)
    f.set(4, pos + 1)
    f.goto("probe")

    f.label("end")
    f.eq(final, 1, "default")
    f.eq(row, N_ROW, "literal")
    f.label("default")
    f.load(7, row)
    f.eq(edge, 0, "literal")
    f.label("emit")
    f.load(8, -edge)
    f.load(9, 1 - edge)
    f.copy(2 - edge, OUT + used, size)
    f.set(2, i + count)
    f.set(3, used + size)
    f.goto("scan")
    f.label("literal")
    f.copy(RAW + i, OUT + used, 1)
    f.set(2, i + 1)
    f.set(3, used + 1)
    f.goto("scan")
    f.label("done")
    f.store(26, used)
    f.ok()
    f.label("bad")
    f.fail()
    return f


def convert(raw: str, final: bool = False) -> str:
    if not isinstance(raw, str) or len(raw) > MAX_TEXT or type(final) is not bool:
        raise ValueError("romaji input")
    mem = (ct.c_int32 * WORDS)()
    load_rom(mem)
    mem[24:26] = [len(raw), final]
    mem[RAW : RAW + len(raw)] = list(map(ord, raw))
    status = port(firmware(), mem, FUEL)
    if status or not 0 <= mem[26] <= len(raw):
        raise ValueError("romaji.bin", status)
    return "".join(map(chr, mem[OUT : OUT + mem[26]]))


@cache
def firmware():
    image = IMAGE_PATH.read_bytes()
    verify_image(build(), image)
    return image
