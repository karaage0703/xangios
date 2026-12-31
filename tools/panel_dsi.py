"""Tab5 v3 ST7121 parameters for the binary MMIO interpreter (P4 hw_ver1).

The board must release panel reset first. Reserve both SRAM ranges and use
only their uncached aliases for CPU stores after cleaning any prior aliases.
Fence stores before starting DMA. Channel 1 requires exclusive DW_GDMA use.
"""

from struct import pack_into

FB = 0x4FF40000
LLI = 0x4FF28000
UNCACHED_OFFSET = 0x40000000
WIDTH = 720
REPEAT = 8
ROW_BYTES = WIDTH * 2
LLI_COUNT = 1280
LLI_STRIDE = 64
LLI_VALID_OFFSET = 36
LLI_VALID_MASK = 1 << 31
LLI_LAST_MASK = 1 << 30
# Enable AXI read/write burst limits, both programmed to 16.
LLI_CTL_HI = LLI_VALID_MASK | (16 << 16) | (1 << 15) | (16 << 7) | (1 << 6)
# Memory master 1 increments, DSI master 0 fixed. 64-bit beats, 512/256 items.
_CTL_LO = 1 | (1 << 6) | (3 << 8) | (3 << 11) | (8 << 14) | (7 << 18)
_FIFO = 0x50105000
_CLK = 0x500E6000
_HOST = 0x500A0000
_BRG = 0x500A0800
_DMA = 0x50081000
_DONE = 2
Op = tuple[int, int, int, int]


def descriptors(fb: int, lli: int) -> bytes:
    """DMA addresses use normal SRAM addresses even for uncached CPU access."""
    fb_end = fb + ROW_BYTES * (LLI_COUNT // REPEAT)
    lli_end = lli + LLI_COUNT * LLI_STRIDE
    if fb % 8 or lli % LLI_STRIDE:
        raise ValueError("unaligned framebuffer or descriptor list")
    if min(fb, lli) < 0x4FF00000 or max(fb_end, lli_end) > 0x4FFC0000:
        raise ValueError("DMA address outside P4 internal SRAM")
    if fb < lli_end and lli < fb_end:
        raise ValueError("overlapping framebuffer and descriptor list")
    data = bytearray(lli_end - lli)
    for y in range(LLI_COUNT):
        last = y == LLI_COUNT - 1
        # LLP bit 0 selects memory master 1 even for the final null location.
        link = 1 if last else (lli + (y + 1) * LLI_STRIDE) | 1
        pack_into(
            "<QQQQII",
            data,
            y * LLI_STRIDE,
            fb + (y // REPEAT) * ROW_BYTES,
            _FIFO,
            ROW_BYTES // 8 - 1,
            link,
            _CTL_LO,
            LLI_CTL_HI | (LLI_LAST_MASK if last else 0),
        )
    return bytes(data)


def _write(addr, value, mask=0xFFFFFFFF):
    return (1, addr, mask, value)


def _poll(addr, mask, value):
    return (2, addr, mask, value)


def _delay(us):
    return (3, 0, 0, us)


def rearm() -> tuple[int, int, list[Op]]:
    """After DMA_DONE restore VALID on all entries, preserve LAST, then fence.

    CPU can store LLI_CTL_HI at each uncached +36, adding LLI_LAST_MASK
    only on the final descriptor. Execute the returned operations afterwards.
    """
    return (
        _DMA + 0x188,
        _DONE,
        [
            _poll(_DMA + 0x18, 1, 0),
            _write(_DMA + 0x198, _DONE),
            _write(_DMA + 0x128, LLI | 1),
            _write(_DMA + 0x18, 0x101),
        ],
    )


# Repacked ST7121 DCS parameters from Espressif m5stack_tab5 1.3.1,
# priv_include/disp_init_data_st7121.h. Copyright 2026 Espressif Systems
# (Shanghai) CO LTD. Apache-2.0, see adapters/boards/tab5/NOTICE.md.
_PANEL = (
    "01",  # software reset before the vendor sequence
    "607121a2",
    "607121a3",
    "607121a4",
    "7821",
    "79ef",
    "a431",
    "b700005f5f441a",
    "b0226b1189254343",
    "bfa7a7",
    "a5f003",
    "d7102c142a8080",
    "9071235a20241121",
    "a380018cff4500000000004600001e5c1e8010000500000000004600001e5c1e8010ef58000000ff",
    "a60a00247136000000686891ff00247137000000686891ff00247100000000686891ff002c71000100006868ffff00088008800600000000",
    "a71a1ac06440041540004000686891ff08806440263740000000686891ff088064408c9d40000000686891ff08806440aebf00002000686891ff088079",
    "ac1d18191d1819041c1d080a10120c0e1416001d1d1d1d1d18191d1819061c1d090b11130d0f1517021d1d1d1d",
    "ad0c404600074b4bfffff0400e01074242ffff010000ffffffff",
    "aef0ff03f0ff0300",
    "b215190523492d032e5cd2ff1060fd20c000",
    "e82060048e8e3e04dcdc3e06fa263e",
    "750304",
    "e74b0000be4b8c201af07d147d147d147d14ff003230730000c86aff5a64388815b101016401017cff1a51",
    "e10c0c",
    "ea150001",
    "c80000040810001f01393e007806e2021133017a0d21c40b190832a0081a0af37f0ec5e803ff",
    "c90000040810001f01393e007806e2021133017a0d21c40b190832a0081a0af37f0ec5e803ff",
    "60712100",
    "11",
    "29",
    "3500",
    "20",
    "3600",  # no inversion or mirroring
)


def _command(packet):
    status = _HOST + 0x74
    if len(packet) <= 2:
        kind = 0x05 if len(packet) == 1 else 0x15
        header = kind | (int.from_bytes(packet, "little") << 8)
    else:
        header = 0x39 | (len(packet) << 8)
        for i in range(0, len(packet), 4):
            yield _poll(status, 8, 0)
            yield _write(_HOST + 0x70, int.from_bytes(packet[i : i + 4], "little"))
    yield _poll(status, 2, 0)
    yield _write(_HOST + 0x6C, header)
    yield _poll(status, 5, 5)  # both TX FIFOs empty
    if packet[0] in (1, 0x11, 0x29):
        yield _delay({1: 120_000, 0x11: 80_000, 0x29: 800_000}[packet[0]])


def init() -> list[Op]:
    """Ordered table. All polls require a finite timeout in the interpreter."""
    h, b, d, c = _HOST, _BRG, _DMA, _CLK
    ops = [
        # PMU VO3 at 2500 mV. SUBLEQ selects the factory-adjusted value for cell 20.
        _write(0x501151C0, 0, 1 << 14),
        (5, 0x501151C4, 0xF7800000, 20),
        _write(0x501151C0, 0x180, 0xF80),
        _delay(1000),
        _write(c + 0x18, 1 << 12, 1 << 12),
        _write(c + 0xC0, 1 << 26, 1 << 26),
        _write(c + 0xC0, 0, 1 << 26),
        # Boot SPLL 480 MHz, REF20 and REF240 dividers 24 and 2.
        _poll(c + 0x24, 0xFF0000, 1 << 16),
        _poll(c + 0x28, 0xFF0000, 23 << 16),
        _write(c + 0x28, 1 << 30, 1 << 30),
        _write(c + 0x2C, 256, 256),
        _write(c + 0x38, 0, 3 << 30),
        _write(c + 0x3C, 3, 3),
        _write(h + 0xA4, 1),  # two lanes
        _write(h + 4, 1),
        _write(h + 0xA0, 1),
        _write(h + 0xA0, 3),
        _write(h + 0xA0, 7),
        _write(h + 0xA0, 15),
    ]
    # D-PHY 20 MHz * 48 / 1 = 960 Mbps per lane. Latch address on
    # falling TESTCLK, data on rising TESTCLK. M-1 is split at bit 5.
    for reg, val in ((0x44, 0x34), (0x19, 0x30), (0x17, 0), (0x18, 15), (0x18, 0x81)):
        ops.extend(
            [
                _write(h + 0xB4, 0),
                _write(h + 0xB8, 0x10000 | reg),
                _write(h + 0xB4, 2),
                _write(h + 0xB4, 0),
                _write(h + 0xB8, val),
                _write(h + 0xB4, 2),
                _write(h + 0xB4, 0),
            ]
        )
    ops.extend(
        [
            _poll(h + 0xB0, 1, 1),
            _poll(h + 0xB0, 0x94, 0x94),
            _write(h + 0x34, 1),
            _write(h + 0x94, 0),
            _write(h + 0x9C, (50 << 16) | 104),
            _write(h + 0x98, (46 << 16) | 128),
            _write(h + 0x2C, 0x19),
            _write(h + 8, 0x0C06),
            *(_write(h + off, 0) for off in range(0x78, 0x90, 4)),
            _write(h + 0xF4, 6000),
            _write(h + 0xA4, 0x3F01),
            _write(h + 0x68, 0x010F7F02),
            _write(c + 0x3C, 0x2A0, 0xFFE0),  # PLL240 / 3
            _delay(120_000),
        ]
    )
    for packet in _PANEL:
        ops.extend(_command(bytes.fromhex(packet)))

    # RGB565 VC0 burst video with LP blanking. Convert each horizontal
    # interval independently from 80 MHz pixels to 120 MHz lane bytes.
    hsa, hbp, active, hfp = (n * 120 // 80 for n in (2, 40, WIDTH, 40))
    ops.extend(
        [
            _write(h + 0x0C, 0),
            _write(h + 0x10, 0),
            _write(h + 0x14, 0),
            _write(h + 0x38, 0xFF02),
            _write(h + 0x3C, WIDTH),
            _write(h + 0x40, 0),
            _write(h + 0x44, 0),
            _write(h + 0x48, hsa),
            _write(h + 0x4C, hbp),
            _write(h + 0x50, hsa + hbp + active + hfp),
            _write(h + 0x54, 20),
            _write(h + 0x58, 24),
            _write(h + 0x5C, 200),
            _write(h + 0x60, LLI_COUNT),
            _write(b + 0x30, (LLI_COUNT << 16) | 1524),
            _write(b + 0x34, (20 << 16) | 24),
            _write(b + 0x38, (WIDTH << 16) | 802),
            _write(b + 0x3C, (2 << 16) | 40),
            _write(b + 0x40, WIDTH << 4),
            _write(b + 0x18, 2),
            _write(b + 0x0C, (1 << 31) | (ROW_BYTES * LLI_COUNT // 8)),
            _write(b + 0x68, (1 << 31) | (ROW_BYTES // 8)),
            # Four-bit multiblock count. Group eight rows per request group,
            # suppress artificial gaps. Only the final DMA LLI ends the list.
            _write(b + 0x88, REPEAT << 4),
            _write(b + 0x1C, 0, 1 << 29),
            _write(b + 0x6C, 1 << 28, 3 << 28),
            _write(b + 8, 256),
            _write(b + 0x8C, 768),
            _write(b + 4, 1),
            _write(b + 0x44, 1),
            _write(c + 0x14, 1 << 13, 1 << 13),
            _write(c + 0x18, 32, 32),
            _write(c + 0xC0, 1 << 21, 1 << 21),
            _write(c + 0xC0, 0, 1 << 21),
            _write(d + 0x58, 1),
            _poll(d + 0x58, 1, 0),
            _write(d + 0x10, 1),  # polling only
            _write(d + 0x120, 15),  # linked list on both sides
            _write(d + 0x124, (1 << 27) | (4 << 23) | (1 << 17) | 1),
            _write(d + 0x180, _DONE, _DONE),
            _write(d + 0x12C, 0),
            *rearm()[2],
            _write(h + 0x34, 0),
            _write(h + 0x94, 3),
            _write(b + 0x40, (WIDTH << 4) | 1),
            _write(b + 0x44, 1),
        ]
    )
    return ops
