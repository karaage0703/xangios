"""Offline assembly of one event handler per endpoint."""

from tools.xang import IMAGES
from tools.xang.ir import Xang, R

EVENT, INPUT, OUTPUT, WAIT = 24, 25, 30, 35
ROM = 36
REMAINING, ELAPSED = 60, 61
IDLE_MS = 1000


def image(rx):
    return IMAGES / ("listen.bin" if rx else "offer.bin")


def program(rx):
    f = Xang()
    f.load(0, EVENT)
    f.copy(ROM + 18, OUTPUT, 5)
    f.eq(R[0], 0, "boot")
    f.le(R[0], 0, "invalid")
    f.le(4, R[0], "invalid")
    f.load(1, REMAINING)
    f.load(2, ELAPSED)
    f.le(R[1], 0, "invalid")
    f.le(IDLE_MS + 1, R[1], "invalid")
    f.le(0, R[2], "check")
    f.label("invalid")
    f.fail()
    f.label("check")
    # Expiration wins even if data also became readable on this wakeup.
    f.le(R[1], R[2], "empty")
    f.eq(R[0], 1, "packet")
    f.eq(R[0], 2, "empty")
    # No data yet. Do not re-run the endpoint or emit the last reply.
    f.store(REMAINING, R[1] - R[2])
    f.store(WAIT, 1)
    f.ok()
    f.label("empty")
    f.copy(ROM + 4, 4, 5)
    f.goto("run")
    f.label("packet")
    f.copy(INPUT, 4, 5)
    f.label("run")
    f.call(1 if rx else 2)
    if rx:
        f.copy(18, OUTPUT, 5)
    f.goto("finish")
    f.label("boot")
    f.copy(ROM, 0, 24)
    if not rx:
        f.copy(9, OUTPUT, 5)
    f.label("finish")
    f.copy(2, WAIT, 1)
    f.load(3, 2)
    f.store(REMAINING, IDLE_MS * R[3])
    f.ok()
    return f


BUILDERS = {"listen.bin": lambda: program(True), "offer.bin": lambda: program(False)}
