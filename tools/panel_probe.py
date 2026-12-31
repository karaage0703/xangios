"""Replay touches locally and emit one record per redraw. Defaults to RAM."""

from pathlib import Path

from tools import panel as p
from tools import panel_dsi as d
from tools import panel_entry as driver
from tools import panel_touch as touch

COLUMNS = (18, 3, 4, 5, 6, 7, 8, 9, 10, 11, 17)
POINTS = p.IO + 4 * (touch.REPORT + touch.BURST)


def game_samples():
    def tile(i):
        return (21 + 24 * ((i - 1) % 3), 54 + 24 * ((i - 1) // 3), 1)

    home = (66, 144, 1)
    reset = (24, 144, 1)
    yield (45, 57, 1)
    yield from map(tile, [1, 2, 4, 9])
    yield reset
    yield home
    yield (45, 88, 1)
    yield from map(tile, [1, 1, 4, 2, 5, 3])
    yield home
    yield (45, 119, 1)
    for seed in range(1, 9):
        yield (24, 109, seed)
    yield home


def samples():
    # Opening CALC first exposed a DMA failure on flash boots only.
    from tools.calc_ui import key_points

    points = key_points()
    yield (45, 147, 9)
    for label in (*"12+7=", "HOME"):
        yield (*points[label], 1)
    yield from game_samples()
    yield (45, 147, 1)
    for label in (*"12+7=", "AC", *"8-13==", "AC", *"999+1=5", "HOME"):
        yield (*points[label], 1)


class Exercise(driver.Entry):
    def __init__(self, length):
        super().__init__()
        self.length = length

    def status(self, addr):
        super().status(addr)
        # Advance only on a successful status read.
        self.li(5, p.STATE + 600)
        self.load(6, 5)
        self.li(7, self.length)
        self.branch(6, 7, "service", 7)
        self.li(7, POINTS)
        self.alu(7, 7, 6)
        self.imm(6, 6, 16)
        self.store(6, 5)
        self.store(7, 5, 4)
        self.load(30, 7, 0, 4)
        self.store(30, 8, 32)

    def contacts(self, addr):
        # Use a real full-length read. Inject the contact in the last slot.
        super().contacts(addr)
        self.li(5, p.STATE + 604)
        self.load(5, 5)
        self.li(7, p.IO + 4 * touch.REPORT)
        for i in range(touch.CONTACTS - 1):
            self.store(0, 7, 4 * touch.RECORD * i)
        for i in range(4):
            self.load(30, 5, 1 + i, 4)
            self.store(30, 7, 4 * ((touch.CONTACTS - 1) * touch.RECORD + i))

    def program(self, slot, frame):
        if slot == p.EVENT_SLOT:
            self.li(5, p.STATE + 604)
            self.load(5, 5)
            self.load(5, 5, 8, 4)
            self.store(5, 7, 36)
        super().program(slot, frame)

    def report(self, tag, *a, **kw):
        if tag != "A":
            super().report(tag, *a, **kw)

    def label(self, name):
        super().label(name)
        if name == "touch_error":
            self.jump("fault")
        if name == "painted":
            # Rolling checksum of the entire RGB565 source in uncached SRAM.
            self.delay(4000)
            self.li(5, p.UNCACHED + d.FB)
            self.li(6, 57600)
            self.li(7, 0)
            self.label("digest")
            self.load(28, 5)
            self.imm(29, 7, 5, 1)
            self.alu(7, 29, 7, 0, True)
            self.alu(7, 7, 28)
            self.imm(5, 5, 4)
            self.imm(6, 6, -1)
            self.branch(6, 0, "digest", 1)
            self.report("S", [7], [p.CELLS + 4 * i for i in COLUMNS])


def build(*, ram=True):
    points = bytearray()
    for x, y, seed in samples():
        # One 16-byte sample (raw report, seed, padding) followed by release.
        points.extend(
            bytes([8, 128 + (x >> 5), x * 8 & 255, y >> 5, y * 8 & 255, 1, 0, 0, seed])
            + bytes(23)
        )
    code = driver.entry(True, lambda: Exercise(len(points)))
    boot = bytearray(driver.prefix(code))
    start = POINTS - p.BASE
    if start + len(points) > len(boot):
        raise ValueError("too many samples")
    boot[start : start + len(points)] = points
    return p.assemble(bytes(boot), ram=ram)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--flash", action="store_true", help="build a three-segment diagnostic image"
    )
    args = parser.parse_args()
    data = build(ram=not args.flash)
    with args.file.open("xb") as f:
        f.write(data)
