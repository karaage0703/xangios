"""Light seed flight. One control image invocation per 30 Hz tick."""

from math import isqrt

from tools.xang.emitter import assemble
from tools.xang.emitter import verify_image as verify
from tools.xang.ir import Xang, R


def build(speed, gap):
    if type(speed) is not int or not 2 <= speed <= 6:
        raise ValueError("speed must be an integer in 2..6")
    if type(gap) is not int or not 120 <= gap <= 240:
        raise ValueError("gap must be an integer in 120..240")

    f = Xang()
    cmd, y, v, x, center, score, dx, dy = R[:8]
    f.load(0, 24)
    f.eq(cmd, 0, "reset")
    f.eq(cmd, 1, "step")
    f.eq(cmd, 2, "step")
    f.fail()

    f.label("reset")
    for addr, value in enumerate((2400, 0, 340, 240, 0, 0, 0), 25):
        f.store(addr, value)
    f.ok()

    f.label("step")
    f.load(8, 30)
    f.eq(R[8], 1, "done")
    for reg in range(1, 6):
        f.load(reg, 24 + reg)
    f.eq(cmd, 2, "lift")
    f.set(2, v + 5)
    f.le(v, 90, "move")
    f.set(2, 90)
    f.goto("move")
    f.label("lift")
    f.set(2, -64)

    f.label("move")
    f.set(1, y + v)
    f.set(3, x - speed)
    f.store(25, y)
    f.store(26, v)
    f.store(27, x)
    f.le(y, 100, "hit")
    f.le(4700, y, "hit")
    f.le(x, -20, "respawn")
    f.le(x, 55, "passed")
    f.le(117, x, "done")

    # dx is distance to the nearest vertical face in pixels (negative inside).
    # dy is signed clearance to the nearer horizontal edge in tenths.
    f.set(6, x - 106)
    f.le(86, x, "vertical")
    f.set(6, 66 - x)
    f.label("vertical")
    f.set(7, center * 10 - y + gap * 5)
    f.le(center * 10, y, "circle")
    f.set(7, y - center * 10 + gap * 5)
    f.label("circle")
    # Compile the radius profile for integer horizontal offsets.
    for offset in range(10):
        f.le(dx, offset, f"radius{offset}")
    f.le(dy, 0, "hit")
    f.ok()
    for offset in range(10):
        f.label(f"radius{offset}")
        f.le(dy, isqrt(10000 - (10 * offset) ** 2), "hit")
        f.ok()

    f.label("passed")
    # Previous x >= 56 iff this is the first fully clear frame.
    f.le(x + speed, 55, "done")
    f.store(29, score + 1)
    f.ok()

    f.label("respawn")
    f.store(27, 380)
    f.eq(center, 240, "high")
    f.eq(center, 200, "low")
    f.store(28, 240)
    f.ok()
    f.label("high")
    f.store(28, 200)
    f.ok()
    f.label("low")
    f.store(28, 280)
    f.ok()

    f.label("hit")
    f.store(30, 1)
    f.label("done")
    f.ok()
    return f


def verified_binary(speed, gap):
    xang = build(speed, gap)
    raw = assemble(xang)
    verify(xang, raw)
    return raw
