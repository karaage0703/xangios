"""Identify independent lanes before emitting a fully checked execution template."""

from .core import read, write
from .fusion import INIT


def shape(link, name, n, m, r, w, init, every, jump):
    if jump != -1 or every or m != 1 or n < 128 or len(w) != 1 or not r:
        return
    expected = INIT.copy()
    if name == "logistic":
        expected[3:5] = [32768, 65536]
    if init != expected:
        return
    d = w[0][1]

    def safe(a):
        return (
            min(a, d) >= 0
            and max(a, d) + n <= 0x7FFFFFFF
            and (d == a or abs(d - a) >= n)
        )

    x = r[0][2]
    if not safe(x):
        return
    if name in ("combine", "mul18", "mul21") and len(r) == 2:
        y = r[1][2]
        if (
            safe(y)
            and r == [read(0, x), read(1, y)]
            and w == [write(3 if name == "combine" else 9, d)]
        ):
            return (1 if name == "combine" else int(name[-2:]), x, y, d, 0, 0, 0, 0)
    if name == "logistic" and r == [read(0, x)] and w == [write(2, d)]:
        return (2, x, 0, d, 0, 0, 0, 0)
    if name != "move" or w != [write(0, d)]:
        return
    if r == [read(0, x)]:
        return (3, x, 0, d, 0, 0, 0, 0)
    lut = r[-1][2]
    if (
        r == [read(1, x), read(0, lut, 0, port=1, index=1, count=65537)]
        and lut not in link.gains
        and 0 <= lut <= 0x7FFFFFFF - 65537
    ):
        return (4, x, 0, d, lut, 0, 0, 0)
    if len(r) != 4 or lut not in link.gains or not 0 <= lut <= 0x7FFFFFFF - 65536:
        return
    _, _, y, _, _, _, length, _ = r[1]
    port, vocab = r[2][1], r[2][6]
    if not (
        0 < length <= 0x7FFFFFFF - y
        and y >= 0
        and (d + n <= y or y + length <= d)
        and (x < d or x >= d + n)
        and 2 <= port < len(link.ports)
        and 0 < vocab * n <= 0x7FFFFFFF
    ):
        return
    if r == [
        read(17, x, 0),
        read(2, y, 0, index=17, count=length),
        read(1, 0, port=port, index=2, count=vocab, scale=n),
        read(0, lut, 0, port=1, index=1, count=65536),
    ]:
        return (5, x, y, d, lut, link.ports[port], length, vocab)
