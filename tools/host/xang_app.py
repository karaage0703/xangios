"""Development reference for differential tests of the native xang terminal."""

import argparse
import ctypes as ct
import struct
from pathlib import Path

from tools.host.transfer import port
from tools.host.xang_display import Display
from tools.xang import IMAGES, emitter, raster, reader


def assemble(source):
    """Drive read.bin and emit.bin separately to cross-check the native assembler."""
    data = source.encode("ascii")
    if not 0 < len(data) <= reader.MAX_BYTES:
        raise ValueError("source size")
    ram = (ct.c_int32 * reader.WORDS)()
    ram[reader.SIZE] = len(data)
    ram[reader.SRC : reader.SRC + len(data)] = data
    if port((IMAGES / "read.bin").read_bytes(), ram, reader.FUEL):
        raise ValueError(f"invalid xang on line {ram[reader.LINE]}")
    work = (ct.c_int32 * emitter.WORDS).from_buffer(ram)
    if port((IMAGES / "emit.bin").read_bytes(), work, emitter.FUEL):
        raise ValueError("emitter refused the program")
    count = ram[emitter.RESULT]
    if not 1 <= count <= emitter.MAX_INS:
        raise ValueError("instruction count")
    return struct.pack(f"<I{3 * count}H", count, *work[emitter.OUT : emitter.OUT + 3 * count])


def render(work):
    """Independent mapping from app ports to the reference display."""
    rows = []
    for start in range(128, raster.CUR, 8):
        op, rgb, x, y, p, q, r, _ = work[start : start + 8]
        if op == 0:
            continue
        if not 1 <= op <= len(raster.OPS) or not 0 <= rgb <= 0xFFFFFF:
            raise ValueError("drawing port")
        if op in (5, 6) and not 1 <= q <= 180:
            raise ValueError("font size")
        if op == 5:
            if not 40 <= p <= 127 or not 0 <= work[p] <= min(80, 127 - p):
                raise ValueError("text outside app state")
            p = "".join(map(chr, work[p + 1 : p + 1 + work[p]]))
        argc = (0, 4, 3, 5, 4, 4)[op - 1]
        args = [x, y, p, q, r][:argc]
        rows.append([raster.OPS[op - 1], *args, f"#{rgb:06x}"])
    bus = (ct.c_int32 * raster.CUR)()
    for i in range(len(rows)):
        bus[128 + 8 * i] = 1
    return Display(rows).render(bus)


class App:
    """Keep only the 104 persistent words, including the previous input ports."""

    def __init__(self, source):
        self.control = assemble(source)
        self.state = (0,) * 104
        self.pixels = self.step(0)

    def step(self, event, x=0, y=0, key=0):
        if any(type(v) is not int or not 0 <= v <= 65535 for v in (event, x, y, key)) or event > 4:
            raise ValueError("invalid event")
        work = (ct.c_int32 * 896)()
        if event:
            work[24:128] = self.state
        work[32:36] = (event, x, y, key)
        if port(self.control, work, 30000):
            raise ValueError("app refused the event")
        # Commit only after the drawing controller has also finished.
        pixels = render(work)
        self.state = tuple(work[24:128])
        self.pixels = pixels
        return pixels


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path, help="new output directory")
    parser.add_argument("--tap", type=int, nargs=2, action="append", default=[])
    args = parser.parse_args()
    if args.source.suffix != ".xang":
        parser.error("expected an .xang app")
    app = App(args.source.read_text(encoding="ascii"))
    for x, y in args.tap:
        app.step(2, x, y)
    args.out.mkdir()
    (args.out / "control.bin").write_bytes(app.control)
    (args.out / "frame.png").write_bytes(app.pixels)
