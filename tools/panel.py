"""Assemble the Tab5 v3 sample panel from SUBLEQ pages, RV32I bytes and device data."""

from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from

from tools import panel_apps, program_table

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "adapters/boards/tab5"
BASE, USB = 0x4FF00000, 0x500D2000
UNCACHED = 0x40000000
STACK = BASE + 0x27FF0
STATE = BASE + 4096
CELLS, IO, EVENT, POWER = STATE, STATE + 96, STATE + 192, STATE + 288
PAGES = BASE + 8192
FOURTH = panel_apps.APPS[3]
EXTRA_SLOTS = tuple(
    f"samples/apps/{name}" for name in (FOURTH.name, FOURTH.touch, FOURTH.view)
)
SLOTS = (
    # Menu routes reserve 0 for no action. Only the driver calls the port.
    "adapters/boards/tab5/panel_port",
    *(f"samples/apps/{app.name}" for app in panel_apps.GAMES),
    "samples/apps/panel_input",
    "samples/apps/panel_view",
    "adapters/boards/tab5/panel_decode",
    "adapters/boards/tab5/panel_event",
    "adapters/boards/tab5/panel_power",
    *EXTRA_SLOTS,
)
PORT_SLOT, DECODE_SLOT, EVENT_SLOT, POWER_SLOT = (
    SLOTS.index(f"adapters/boards/tab5/panel_{name}")
    for name in ("port", "decode", "event", "power")
)
APPS = panel_apps.routes(panel_apps.APPS, SLOTS)
ROUTES = POWER + 96
LAYOUT = STATE + 704


def layout(touch=None, *, games_only=False):
    """Build an XSQT image. Device transfers and artwork immediately follow it."""
    programs = []
    for name in SLOTS:
        if games_only and name in EXTRA_SLOTS:
            continue
        page = (
            touch
            if touch is not None and name == "samples/apps/panel_input"
            else (ROOT / f"{name}.bin").read_bytes()
        )
        programs.append(panel_apps.check_page(page))
    return program_table.build(programs)


def route_table(rows=APPS):
    """Store program IDs, so changing the size of a program needs no relocation."""
    return b"".join(
        pack(
            "<3I4x",
            *(SLOTS.index(f"samples/apps/{name}") if name else 0 for name in row),
        )
        for row in rows
    )


def image(payload, ram=False):
    """USB ROM loading takes one segment. P4 flash boot needs two MMU mappings."""
    if len(payload) > 0x25000 or len(payload) % 4:
        raise ValueError("payload overlaps stack reserve or is not word aligned")
    if ram:
        segments = [(BASE, payload)]
    else:
        # ESP-IDF 5.4.4 unpack_load_app on P4 requires exactly two flash
        # mappings. Use distinct 64 KiB pages for the app descriptor and
        # the payload digest. All code and game data still run from SRAM.
        offset = 24 + 3 * 8 + len(payload)
        segments = [
            (0x40020020, payload[:256]),
            (BASE + 256, payload[256:]),
            (0x40000000 + (offset & 0xFFFF), sha256(payload).digest()),
        ]
    data = pack(
        "<4BIB3xHBHH4xB",
        0xE9,
        len(segments),
        2,
        0x4F,
        BASE + 256,
        0xEE,
        18,
        0,
        1,
        199,
        1,
    )
    check = 0xEF
    for addr, blob in segments:
        data += pack("<II", addr, len(blob)) + blob
        for b in blob:
            check ^= b
    data += bytes(15 - len(data) % 16) + bytes([check])
    return data + sha256(data).digest()


def build(debug=False, ram=False, *, order=None, games_only=False):
    if debug:
        from tools.panel_entry import entry, prefix

        boot = prefix(entry(True))
    else:
        boot = (DIR / "panel_entry.bin").read_bytes()
    return assemble(boot, ram, order=order, games_only=games_only)


def assemble(boot, ram, *, order=None, games_only=False):
    if len(boot) != PAGES - BASE:
        raise ValueError("invalid boot area")
    data = (DIR / "panel_data.bin").read_bytes()
    apps = panel_apps.GAMES if games_only else panel_apps.APPS
    if games_only and order is None:
        order = tuple(app.name for app in apps)
    if order is None:
        touch = None
        art = (DIR / "panel_art.bin").read_bytes()
    else:
        from tools import panel_ui

        touch = panel_ui.input_slot(order, apps)
        art = panel_ui.atlas(order, apps)[1]
    slots = layout(touch, games_only=games_only)
    routes = route_table()
    offset = ROUTES - BASE
    if boot[offset : offset + len(routes)] != routes:
        raise ValueError("app catalogue changed: regenerate panel_entry.bin")
    # Relocate only data. No edits to P4 machine code for a new program size.
    if boot[LAYOUT - BASE : LAYOUT - BASE + 8] != bytes(8):
        raise ValueError("expected empty XSQT bounds: regenerate panel_entry.bin")
    boot = bytearray(boot)
    active = route_table(panel_apps.routes(apps, SLOTS))
    boot[offset : offset + len(routes)] = active.ljust(len(routes), b"\0")
    count = len(SLOTS) - (len(EXTRA_SLOTS) if games_only else 0)
    boot[LAYOUT - BASE : LAYOUT - BASE + 8] = pack("<II", PAGES + len(slots), count)
    for i in range(255):
        x, y, w, h, start = unpack_from("<BBBBI", art, 512 + i * 8)
        if x + w > 90 or y + h > 160 or start + w * h > len(art):
            raise ValueError(f"invalid rectangle {i + 1}")
    return image(boot + slots + data + art + bytes(-len(art) % 4), ram)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument(
        "--ram", action="store_true", help="ROM load_ram only, never flash"
    )
    parser.add_argument(
        "--menu", nargs="+", metavar="APP", help="all IDs in display order"
    )
    parser.add_argument(
        "--games-only", action="store_true", help="register only LIGHTS, LINES and RISE"
    )
    args = parser.parse_args()
    firmware = build(args.trace, args.ram, order=args.menu, games_only=args.games_only)
    with args.file.open("xb") as f:
        f.write(firmware)
