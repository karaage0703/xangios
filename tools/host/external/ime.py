"""SUBLEQ keyboard port for the external shell. Only the client retains state."""

import ctypes as ct
import mmap
from pathlib import Path
from tempfile import TemporaryFile
from weakref import finalize

from tools.xang import kana, romaji
from tools.xang.ir import Xang, R
from tools.host import transfer

BASE, RAW, SHOW, EVENT, CHOICE, OUT = 1200, 1700, 2200, 2700, 3200, 3800
CODES = ("none", "send", "home", "delete", "full")
# Scan codes 8,13,27,32,37..40,113,117..120. Negative values represent a device event.
INSERT, REPLACE, EXECUTE, DRAW, PASTE = -1, -2, -3, -4, -5


def edit():
    f = Xang()
    key, jp, phase, b, r, s, k, part, shift, cap, x, y = R
    for i in range(10):
        f.load(i, 24 + i)
    for code, label in [
        (DRAW, "output"),
        (REPLACE, "replace"),
        (PASTE, "literal"),
        (INSERT, "printable"),
        (113, "toggle"),
        (8, "erase"),
        (27, "cancel"),
        (13, "return"),
        (EXECUTE, "execute"),
        (32, "space"),
        (117, "hira"),
        (118, "kata"),
        (119, "latin"),
        (120, "latin"),
        (37, "prev"),
        (39, "next"),
        (9, "tab"),
        (40, "forward"),
        (38, "backward"),
    ]:
        f.eq(key, code, label)
    f.goto("output")
    f.label("replace")
    f.set(3, 0)
    f.set(4, 0)
    f.set(5, 0)
    f.goto("literal")
    f.label("toggle")
    f.set(1, 1 - jp)
    f.goto("commit")
    f.label("erase")
    f.le(2, phase, "reading")
    f.le(1, r, "shorten")
    f.eq(b, 0, "emptyDelete")
    f.set(3, b - 1)
    f.goto("clear")
    f.label("shorten")
    f.set(4, r - 1)
    f.eq(r, 0, "clear")
    f.goto("reading")
    f.label("emptyDelete")
    f.store(48, 3)
    f.goto("output")
    f.label("cancel")
    f.le(2, phase, "reading")
    f.le(1, r, "clear")
    f.store(48, 2)
    f.goto("output")
    f.label("return")
    f.le(1, r, "commit")
    f.label("execute")
    f.store(48, 1)
    f.label("commit")
    f.eq(phase, 1, "finishN")
    f.copy(SHOW, BASE + b, s)
    f.set(3, b + s)
    f.goto("clear")
    f.label("finishN")
    f.store(41, 1)
    f.goto("hira")
    f.label("space")
    f.le(1, r, "convert")
    f.store(EVENT, 32)
    f.set(6, 1)
    f.goto("literal")
    f.label("convert")
    f.eq(phase, 2, "cycle")
    f.set(2, 2)
    f.set(7, 0)
    f.store(43, 1)
    f.goto("output")
    f.label("cycle")
    f.eq(shift, 1, "backward")
    f.label("forward")
    f.eq(phase, 2, "up")
    f.goto("output")
    f.label("up")
    f.load(10, CHOICE + part)
    f.store(CHOICE + part, x + 1)
    f.goto("output")
    f.label("backward")
    f.eq(phase, 2, "down")
    f.goto("output")
    f.label("down")
    f.load(10, CHOICE + part)
    f.store(CHOICE + part, x - 1)
    f.goto("output")
    f.label("tab")
    f.eq(shift, 1, "prev")
    f.label("next")
    f.eq(phase, 2, "moveRight")
    f.goto("output")
    f.label("moveRight")
    f.set(7, part + 1)
    f.goto("output")
    f.label("prev")
    f.eq(phase, 2, "moveLeft")
    f.goto("output")
    f.label("moveLeft")
    f.set(7, part - 1)
    f.goto("output")
    for label, tag in [("hira", 5), ("kata", 3), ("latin", 4)]:
        f.label(label)
        f.eq(r, 0, "output")
        f.set(2, tag)
        f.goto("output")
    f.label("printable")
    # Pasted or already-composed Unicode must not be transliterated again.
    f.set(10, 0)
    f.label("unicode")
    f.le(k, x, "ascii")
    f.load(11, EVENT + x)
    f.le(128, y, "literal")
    f.set(10, x + 1)
    f.goto("unicode")
    f.label("ascii")
    f.eq(jp, 0, "literal")
    f.le(phase, 1, "append")
    f.copy(SHOW, BASE + b, s)
    f.set(3, b + s)
    f.set(4, 0)
    f.label("append")
    f.le(cap + 1, b + r + k, "full")
    f.copy(EVENT, RAW + r, k)
    f.set(4, r + k)
    f.label("reading")
    f.set(2, 1)
    f.set(7, 0)
    f.goto("output")
    f.label("literal")
    f.le(cap + 1, b + s + k, "full")
    f.copy(SHOW, BASE + b, s)
    f.set(3, b + s)
    f.copy(EVENT, BASE + b, k)
    f.set(3, b + k)
    f.label("clear")
    f.set(2, 0)
    f.set(4, 0)
    f.set(5, 0)
    f.set(7, 0)
    f.goto("output")
    f.label("full")
    f.store(48, 4)
    f.ok()
    f.label("output")
    f.store(25, jp)
    f.store(26, phase)
    f.store(27, b)
    f.store(28, r)
    f.store(29, s)
    f.store(31, part)
    f.eq(phase, 0, "done")
    f.eq(phase, 4, "asTyped")
    f.eq(phase, 1, "incremental")
    f.store(40, 2)
    f.eq(phase, 2, "request")
    f.goto("done")
    f.label("request")
    f.store(42, 1)
    f.goto("done")
    f.label("incremental")
    f.store(40, 1)
    f.goto("done")
    f.label("asTyped")
    f.copy(RAW, SHOW, r)
    f.store(29, r)
    f.label("done")
    f.ok()
    return f


def finish():
    f = Xang()
    phase, b, s, cap, i, ch, p, q = R[:8]
    f.load(0, 26)
    f.load(1, 27)
    f.load(2, 29)
    f.load(3, 33)
    f.le(cap + 1, b + s, "full")
    f.eq(phase, 3, "katakana")
    f.goto("combine")
    f.label("katakana")
    f.set(4, 0)
    f.label("loop")
    f.le(s, i, "combine")
    f.load(5, SHOW + i)
    f.le(ch, 0x3040, "advance")
    f.le(0x3097, ch, "advance")
    f.store(SHOW + i, ch + 96)
    f.label("advance")
    f.set(4, i + 1)
    f.goto("loop")
    f.label("combine")
    f.copy(BASE, OUT, b)
    f.copy(SHOW, OUT + b, s)
    f.store(44, b + s)
    f.load(5, 41)
    f.eq(ch, 1, "save")
    f.eq(phase, 2, "mark")
    f.store(45, b)
    f.store(46, b + s)
    f.ok()
    f.label("mark")
    f.load(6, 52)
    f.load(7, 53)
    f.store(45, b + p)
    f.store(46, b + q)
    f.ok()
    f.label("save")
    f.copy(SHOW, BASE + b, s)
    f.store(27, b + s)
    for i in (26, 28, 29, 31):
        f.store(i, 0)
    f.store(45, b + s)
    f.store(46, b + s)
    f.ok()
    f.label("full")
    f.store(48, 4)
    f.ok()
    return f


def scalar(x, lo=0, hi=420):
    if type(x) is not int or not lo <= x <= hi:
        raise ValueError("keyboard input")
    return x


def write(m, at, text, cap):
    if (
        type(text) is not str
        or len(text) > cap
        or any(0xD800 <= ord(c) <= 0xDFFF for c in text)
    ):
        raise ValueError("keyboard text")
    m[at : at + len(text)] = list(map(ord, text))
    return len(text)


def read(m, at, n):
    return "".join(map(chr, m[at : at + n]))


# Each leaf addresses its own window. Only this controller crosses windows.
ROMA = 5000
DICT = ROMA + romaji.WORDS


def controller():
    f = Xang()
    mode, length, convert, reset, full = R[:5]
    f.call(1)
    f.load(4, 48)
    f.eq(full, 4, "done")
    f.load(0, 40)
    f.eq(mode, 0, "compose")
    f.load(1, 28)
    f.store(ROMA + 24, length)
    f.store(ROMA + 25, mode - 1)
    f.copy(RAW, ROMA + romaji.RAW, length)
    f.call(2)
    f.load(1, ROMA + 26)
    f.load(2, 42)
    f.eq(convert, 1, "convert")
    f.copy(ROMA + romaji.OUT, SHOW, length)
    f.store(29, length)
    f.goto("compose")

    f.label("convert")
    f.store(DICT + 24, length)
    f.copy(ROMA + romaji.OUT, DICT + kana.SRC, length)
    f.copy(31, DICT + 25, 1)
    f.load(3, 43)
    f.eq(reset, 1, "decode")
    f.copy(CHOICE, DICT + kana.CHOICE, kana.MAX)
    f.label("decode")
    f.call(3)
    # parts, nth, candidate count, output length, focus and selected span
    for src, dst in enumerate((50, 49, 51, 29, 31, 52, 53), 27):
        f.copy(DICT + src, dst, 1)
    f.load(1, 29)
    f.copy(DICT + kana.OUT, SHOW, length)
    f.load(1, 50)
    f.copy(DICT + kana.CHOICE, CHOICE, length)
    f.label("compose")
    f.call(4)
    f.label("done")
    f.ok()
    return f


class Stage(ct.Structure):
    """adapters/arch/ports.h xos_stage."""

    _fields_ = [
        ("image", ct.c_char_p),
        ("size", ct.c_size_t),
        ("start", ct.c_size_t),
        ("words", ct.c_size_t),
        ("fuel", ct.c_uint32),
    ] + ([("reserved", ct.c_uint32 * 3)] if ct.sizeof(ct.c_void_p) == 4 else [])


def stage(xang, start, words, fuel, path=None):
    raw = xang.binary()
    if path is not None:
        saved = path.read_bytes()
        if saved != raw:
            raise ValueError("keyboard firmware mismatch")
        raw = saved
    image = transfer.image(raw)
    return Stage(image, len(image), start, words, fuel)


class Keyboard:
    def __init__(self, path: Path):
        try:
            digest = path.with_suffix(".sha256").read_text(encoding="ascii").strip()
            data = kana.Dictionary(path, digest).data
        except OSError as exc:
            raise ValueError("keyboard dictionary") from exc
        words = len(data) // 4
        self._root = transfer.image(controller().binary())
        self._stages = (Stage * 4)(
            stage(edit(), 0, ROMA, 60000),
            stage(romaji.build(), ROMA, romaji.WORDS, romaji.FUEL, romaji.IMAGE_PATH),
            stage(kana.build(), DICT, words, kana.FUEL, kana.PATH),
            stage(finish(), 0, ROMA, 60000),
        )
        # A private function object keeps other users' ctypes prototypes intact.
        self._chain = transfer.driver()["xos_chain_work"]
        self._chain.argtypes = [
            ct.c_char_p,
            ct.c_size_t,
            ct.POINTER(transfer.Cell),
            ct.c_size_t,
            ct.c_uint32,
            ct.POINTER(Stage),
            ct.c_size_t,
        ]
        self._memory = transfer.Cell * (DICT + words)
        template = self._template = TemporaryFile()  # noqa: SIM115 - shared until Keyboard is collected
        finalize(self, template.close)
        template.seek((ROMA + romaji.TABLE) * 4)
        template.write(romaji.ROM)
        template.write(data)
        template.flush()

    def input_port(self, body: dict) -> dict:
        if type(body) is not dict or type(body.get("shift", False)) is not bool:
            raise ValueError("keyboard event")
        # Private copy-on-write pages include all scratch and dictionary cells.
        ram = mmap.mmap(self._template.fileno(), 0, access=mmap.ACCESS_COPY)
        m = self._memory.from_buffer(ram)
        st = body.get("state", {})
        if type(st) is not dict:
            raise ValueError("keyboard state")
        cap = kana.MAX
        b, r, s, k = (
            write(m, i, t, cap)
            for i, t in (
                (BASE, st.get("base", "")),
                (RAW, st.get("raw", "")),
                (SHOW, st.get("shown", "")),
                (EVENT, body.get("text", "")),
            )
        )
        if b + s > cap or b + r > cap:
            raise ValueError("input length")
        choices = st.get("choices", [])
        if type(choices) is not list or len(choices) > cap:
            raise ValueError("selection")
        phase = scalar(st.get("phase", 0), 0, 5)
        focus = scalar(st.get("focus", 0))
        jp = scalar(st.get("jp", 1), 0, 1)
        key = scalar(body.get("key"), -5, 300)
        if key == INSERT and not k:
            raise ValueError("empty insertion")
        if phase == 0:
            if r or s or focus:
                raise ValueError("idle state")
        elif not jp or not r or not s or focus >= r:
            raise ValueError("preedit state")
        if phase == 2:
            if not focus < len(choices) <= r:
                raise ValueError("conversion state")
        elif choices:
            raise ValueError("unexpected choices")
        m[CHOICE : CHOICE + len(choices)] = [scalar(v, 0, 9999) for v in choices]
        m[24:34] = [
            key,
            jp,
            phase,
            b,
            r,
            s,
            k,
            focus,
            int(body.get("shift") is True),
            cap,
        ]
        if self._chain(
            self._root, len(self._root), m, len(m), 128, self._stages, len(self._stages)
        ):
            raise ValueError("keyboard transfer")
        if m[48] == 4:
            return {"action": "full"}
        return {
            "action": CODES[m[48]],
            "value": read(m, OUT, m[44]),
            "span": m[45:47],
            "nth": m[49],
            "total": m[51],
            "parts": m[50],
            "state": {
                "jp": m[25],
                "phase": m[26],
                "base": read(m, BASE, m[27]),
                "raw": read(m, RAW, m[28]),
                "shown": read(m, SHOW, m[29]),
                "focus": m[31],
                "choices": m[CHOICE : CHOICE + m[50]],
            },
        }


def keyboard_route():
    """Decide which events belong to the IME. Let native input handle the rest."""
    f = Xang()
    key, first, char, end, phase, jp, queued, length = R[:8]
    for i in range(8):
        f.load(i, 24 + i)
    f.store(32, 0)
    f.eq(key, 113, "take")
    f.eq(first, ord("/"), "native")
    f.le(1, queued, "take")
    f.eq(jp, 0, "native")
    f.eq(end, 0, "native")
    f.eq(key, 9, "tab")
    f.le(1, phase, "take")
    f.le(kana.MAX, length, "native")
    f.eq(key, INSERT, "letter")
    f.goto("native")
    f.label("letter")
    f.le(char, ord("a") - 1, "native")
    f.le(char, ord("z"), "take")
    f.goto("native")
    f.label("tab")
    f.eq(phase, 2, "take")
    f.goto("native")
    f.label("take")
    f.store(32, 1)
    f.label("native")
    f.ok()
    return f


def hint():
    """Pick a status line for the single prompt, including native input mode."""
    f = Xang()
    f.load(0, 24)
    f.load(1, 25)
    f.load(2, 26)
    f.store(27, 0)
    f.eq(R[0], 0, "direct")
    f.eq(R[1], 2, "choice")
    f.le(1, R[1], "reading")
    f.eq(R[2], 113, "toggle")
    f.ok()
    for i, label in enumerate(("direct", "choice", "reading", "toggle"), 1):
        f.label(label)
        f.store(27, i)
        f.ok()
    return f


HINTS = (
    "",
    "英数入力　F2 かな入力へ",
    "← → 文節　空白 次の候補　Enter 確定",
    "かな入力　空白 変換　Enter 確定　F2 英数",
    "かな入力　F2 英数入力へ",
)


def browser_spec(encode, programs):
    """Run the same chain up to the dictionary port in browser memory."""
    programs.update(
        keyboardRoute=encode(keyboard_route().binary()),
        keyboardHint=encode(hint().binary()),
        keyboardEntry=encode(edit().binary()),
        keyboardRoman=encode(romaji.IMAGE_PATH.read_bytes()),
        keyboardFinish=encode(finish().binary()),
    )
    return {
        "control": encode(controller().binary()),
        "rom": encode(romaji.ROM),
        "table": ROMA + romaji.TABLE,
        "windows": [
            ["keyboardEntry", 0, ROMA],
            ["keyboardRoman", ROMA, DICT],
            None,  # kana.bin and the verified dictionary remain on the host
            ["keyboardFinish", 0, ROMA],
        ],
        "size": DICT + kana.CHOICE + kana.MAX,
        "limit": kana.MAX,
        "codes": CODES,
        "hints": list(HINTS),
        "addresses": [BASE, RAW, SHOW, EVENT, CHOICE, OUT],
    }
