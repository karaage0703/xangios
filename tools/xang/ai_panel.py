"""One chat interaction per xos_transfer. RAM starts at zero."""

import sys

from tools.program_table import build
from tools.xang.ir import R, Xang

# Persistent words, then the event supplied by the adapter and one-shot output.
STATE, PROVIDER, SERIAL, COUNT, EVENT, ARG, VALUE, LENGTH, ACTION = range(9)
EDIT, WAIT, ANSWER, ERROR = range(4)
SELECT, SEND, RECEIVE, RESET, IO_ERROR, PARSE = range(1, 7)
TRANSMIT, DISPLAY = 1, 2
FUEL = 400000
DATA, WIRE = 24, 24 + 512
LLAMA = 4  # XAI1 provider number for local chat


def program():
    f = Xang()
    state, provider, serial, event, arg, value, length = R[:7]
    for i, addr in enumerate((STATE, PROVIDER, SERIAL, EVENT, ARG, VALUE, LENGTH)):
        f.load(i, addr)
    f.store(ACTION, 0)

    def bounds(x, low, high):
        f.le(x, low - 1, "reject")
        f.le(high + 1, x, "reject")

    bounds(state, EDIT, ERROR)
    bounds(serial, 0, 999999)
    f.eq(event, PARSE, "parse")
    f.eq(event, RESET, "reset")
    f.eq(state, WAIT, "pending")
    f.eq(state, EDIT, "edit")
    f.label("reject")
    f.fail()

    f.label("reset")
    f.store(STATE, EDIT)
    f.ok()

    f.label("edit")
    f.eq(event, SELECT, "select")
    f.eq(event, SEND, "send")
    f.goto("reject")
    f.label("select")
    bounds(arg, LLAMA, LLAMA)
    f.store(PROVIDER, arg)
    f.store(COUNT, 800)
    f.ok()

    f.label("send")
    bounds(provider, LLAMA, LLAMA)
    bounds(length, 1, 512)
    bounds(value, 1, 1048576)
    f.store(COUNT, value)
    f.eq(serial, 999999, "wrap")
    f.store(SERIAL, serial + 1)
    f.goto("commit")
    f.label("wrap")
    f.store(SERIAL, 1)
    f.label("commit")
    f.store(STATE, WAIT)
    f.store(ACTION, TRANSMIT)
    f.goto("utf8")

    f.label("pending")
    f.eq(event, IO_ERROR, "error")
    f.eq(event, RECEIVE, "receive")
    f.goto("reject")
    f.label("receive")
    bounds(arg, 1, 999999)
    f.eq(arg, serial, "match")
    f.goto("reject")
    f.label("match")
    bounds(length, 1, 4096)
    bounds(value, 0, 1)
    f.store(ACTION, DISPLAY)
    f.eq(value, 1, "error")
    f.store(STATE, ANSWER)
    f.ok()
    f.label("error")
    f.store(STATE, ERROR)
    f.ok()
    wire(f, bounds)
    return f


def wire(f, bounds):
    """Only publish the new state and bytes after the entire frame succeeds."""
    i, end, c, event, hi, low, size, dest, num, digit, lead, left = R
    f.label("parse")
    bounds(size, 11, 8207)
    f.set(1, DATA + size)
    for pos, v in enumerate(b"XAR1 "):
        f.load(2, DATA + pos)
        f.eq(c, v, ("magic", pos))
        f.goto("reject")
        f.label(("magic", pos))
    f.set(0, DATA + 5)
    f.set(8, 0)
    f.load(2, i)
    bounds(c, 49, 57)
    f.label("id")
    f.le(100000, num, "reject")
    bounds(c, 48, 57)
    f.set(8, num * 10 + c - 48)
    f.set(0, i + 1)
    f.le(end, i, "reject")
    f.load(2, i)
    f.eq(c, 32, "status")
    f.goto("id")
    f.label("status")
    f.le(end, i + 4, "reject")
    f.store(ARG, num)
    f.load(2, i + 1)
    bounds(c, 48, 49)
    f.store(VALUE, c - 48)
    f.load(2, i + 2)
    bounds(c, 32, 32)
    f.set(0, i + 3)
    f.set(6, 0)
    f.label("unhex")
    f.le(4096, size, "reject")
    f.le(end, i + 1, "reject")
    for k in range(2):
        f.load(2, i + k)
        f.le(c, 57, ("decimal", k))
        bounds(c, 97, 102)
        f.set(4 + k, c - 87)
        f.goto(("next", k))
        f.label(("decimal", k))
        f.le(c, 47, "reject")
        f.set(4 + k, c - 48)
        f.label(("next", k))
    f.store(DATA + size, hi * 16 + low)
    f.set(6, size + 1)
    f.set(0, i + 2)
    f.le(i + 1, end, "unhex")
    f.store(LENGTH, size)

    # Validate either a question or the decoded answer, including the
    # restricted first continuation of E0, ED, F0 and F4.
    f.label("utf8")
    f.set(0, DATA)
    f.set(11, 0)
    f.set(4, 191)
    f.set(5, 128)
    f.label("byte")
    f.load(2, i)
    bounds(c, 1, 255)
    f.le(1, left, "continuation")
    f.le(c, 127, "advance")
    bounds(c, 194, 244)
    f.set(11, 1)
    f.le(c, 223, "advance")
    f.set(11, 2)
    f.eq(c, 224, "e0")
    f.eq(c, 237, "ed")
    f.le(c, 239, "advance")
    f.set(11, 3)
    f.eq(c, 240, "f0")
    f.eq(c, 244, "f4")
    f.goto("advance")
    for name, reg, v in (
        ("e0", 5, 160),
        ("ed", 4, 159),
        ("f0", 5, 144),
        ("f4", 4, 143),
    ):
        f.label(name)
        f.set(reg, v)
        f.goto("advance")
    f.label("continuation")
    bounds(c, low, hi)
    f.set(4, 191)
    f.set(5, 128)
    f.set(11, left - 1)
    f.label("advance")
    f.set(0, i + 1)
    f.le(i + 1, DATA + size, "byte")
    f.le(1, left, "reject")
    f.eq(event, SEND, "format")
    f.ok()

    f.label("format")
    for pos, v in enumerate(b"XAI1 "):
        f.store(WIRE + pos, v)
    f.set(7, WIRE + 5)
    for addr, places in ((SERIAL, 6), (PROVIDER, 1), (COUNT, 7)):
        f.load(8, addr)
        f.set(10, 0)
        for j in reversed(range(places)):
            step = 10**j
            f.set(9, 0)
            f.label(("divide", addr, j))
            f.le(num, step - 1, ("emit", addr, j))
            f.set(8, num - step)
            f.set(9, digit + 1)
            f.goto(("divide", addr, j))
            f.label(("emit", addr, j))
            if j:
                f.eq(lead + digit, 0, ("skip", addr, j))
            f.set(10, 1)
            f.store(dest, digit + 48)
            f.set(7, dest + 1)
            f.label(("skip", addr, j))
        f.store(dest, 32)
        f.set(7, dest + 1)
    f.set(0, DATA)
    f.label("hex")
    f.load(5, i)
    f.set(4, 0)
    f.label("nibbles")
    f.le(low, 15, "digits")
    f.set(5, low - 16)
    f.set(4, hi + 1)
    f.goto("nibbles")
    f.label("digits")
    for k, half in enumerate((hi, low)):
        f.le(half, 9, ("small", k))
        f.set(4 + k, half + 39)
        f.label(("small", k))
        f.store(dest + k, half + 48)
    f.set(7, dest + 2)
    f.set(0, i + 1)
    f.le(i + 1, DATA + size, "hex")
    f.store(dest, 10)
    f.store(LENGTH, dest + 1 - WIRE)
    f.ok()


if __name__ == "__main__":
    sys.stdout.buffer.write(build([program().binary()]))
