"""Tab5 v3, ESP32-P4 hw_ver1. Generate MMIO data and one SUBLEQ slot.

The executor must abort on failed polls (especially before expander writes)
and skip the decoder and event dispatch entirely on a failed sample.
Allow at least 5 ms per poll. The bus and I2C0 belong to this driver.
"""

from tools.arcade import NEG, ONE, ZERO, Program
from tools.panel import IO, STATE

# This board reports ten seven-byte records. Reserve a word per byte above
# the frames and probe inputs. These are never SUBLEQ operand addresses.
CONTACTS, RECORD = 10, 7
REPORT = (STATE + 2048 - IO) // 4
BURST = CONTACTS * RECORD
CHUNK = 2 * RECORD

FULL = 0xFFFFFFFF
GPIO, MUX, CLOCK = 0x500E0000, 0x500E1000, 0x500E6000
BUS = 0x500C4000
CTR, STATUS, FIFO, DATA, RAW = (BUS + n for n in (4, 8, 0x18, 0x1C, 0x20))
CMD = BUS + 0x58
MASTER, UPDATE, START = 0x10, 0x800, 0x20
RESTART, WRITE_ACK, READ_ACK, READ_NACK, STOP = 0x3000, 0x900, 0x1800, 0x1C00, 0x1000
COMPLETE = 1 << 7
# FIFO errors, arbitration loss, SCL timeout, NACK and both state timeouts.
ERRORS = sum(1 << bit for bit in (2, 5, 6, 8, 10, 11, 12, 13, 14))
LCD, TOUCH = 0x10, 0x20
BL, IRQ = 1 << 22, 1 << 23


def _write(addr, value, mask=FULL):
    return (1, addr, mask, value)


def _transfer(prefix, receive=(), send_cell=None, stream=False):
    """prefix includes the write address. End each read with a master NACK."""
    tx = [_write(DATA, byte) for byte in prefix]
    if send_cell is not None:
        tx.append((5, DATA, FULL, send_cell))
    commands = [RESTART, WRITE_ACK | len(tx)]
    if receive:
        tx.append(_write(DATA, prefix[0] | 1))
        commands.extend((RESTART, WRITE_ACK | 1))
        if len(receive) > 1:
            commands.append(READ_ACK | (len(receive) - 1))
        commands.append(READ_NACK | 1)
    commands.append(STOP)
    threshold = CHUNK if stream else 0
    ops = [
        _write(CTR, MASTER | 0x400),  # self-clearing FSM reset
        _write(FIFO, 0x7000),
        _write(FIFO, 0x4000 | threshold),
        *tx,
        *(_write(CMD + 4 * i, word) for i, word in enumerate(commands)),
        _write(CTR, MASTER | UPDATE),
        _write(BUS + 0x24, 0x7FFFF),  # W1C, never read/modify/write
        _write(CTR, MASTER | START),
    ]
    if stream:
        # Keep the whole report in one I2C exchange. Drain the 32-byte
        # hardware FIFO in groups of 14 and acknowledge each watermark.
        while len(receive) > CHUNK:
            ops.append((2, RAW, 1 | ERRORS, 1))
            ops.extend((4, DATA, mask, cell) for cell, mask in receive[:CHUNK])
            ops.append(_write(BUS + 0x24, 1))
            receive = receive[CHUNK:]
    ops.extend(
        [
            (2, RAW, COMPLETE | ERRORS, COMPLETE),
            (2, STATUS, 0x3F10, len(receive) << 8),
        ]
    )
    ops.extend((4, DATA, mask, cell) for cell, mask in receive)
    return ops


def _expander(reg, mask, value):
    # PI4IOE5V6408 at 0x43. COMD7 is R/W and always beyond STOP.
    # Stage the byte there so setting bits never requires reading the TX port.
    scratch = CMD + 7 * 4
    return [
        *_transfer([0x86, reg], [(8, 0xFF)]),
        (5, scratch, FULL, 8),
        _write(scratch, value, mask),
        (4, scratch, 0xFF, 8),
        *_transfer([0x86, reg], send_cell=8),
    ]


def _output(pin):
    return [
        _write(GPIO + 0x74 + pin * 4, 0, 4),
        _write(GPIO + 0x558 + pin * 4, 0x500),  # GPIO data, software OE
        _write(MUX + 4 + pin * 4, 0x1000, 0x7380),
        _write(GPIO + 0x24, 1 << pin),
    ]


def init() -> list[tuple[int, int, int, int]]:
    """Before DSI. Keep BL low. Return the firmware byte in cell 21."""
    ops = [
        _write(GPIO + 0xC, BL),
        *_output(22),
        _write(CLOCK + 0x1C, 1 << 12, 1 << 12),
        _write(CLOCK + 0xC4, 1 << 22, 1 << 22),
        _write(CLOCK + 0xC4, 0, 1 << 22),
        _write(CLOCK + 0x40, 2, 0x3FFFFFF),  # XTAL 40 MHz, /1
        _write(CTR, MASTER),
        _write(BUS + 0x28, 0),
        # 100 kHz: 200 cycles low, 98 wait + 102 high, sample at 100.
        _write(BUS, 199),
        _write(BUS + 0x38, (98 << 9) | 102),
        _write(BUS + 0x30, 49),
        _write(BUS + 0x34, 99),
        *(_write(BUS + n, 199) for n in (0x40, 0x44, 0x48, 0x4C)),
        _write(BUS + 0xC, 0x20 | 17),  # 2^17 clocks, about 3.28 ms
        _write(BUS + 0x50, 0x377),
        _write(CTR, MASTER | UPDATE),
    ]
    for pin, signal in ((31, 69), (32, 68)):  # SDA, SCL
        ops.extend(
            [
                _write(GPIO + 0x74 + pin * 4, 4, 4),  # open drain
                _write(GPIO + 0x558 + pin * 4, signal),
                _write(GPIO + 0x158 + signal * 4, 0x80 | pin),
                _write(MUX + 4 + pin * 4, 0x1300, 0x7380),  # GPIO, input, pull-up
                _write(GPIO + (0x24 if pin < 32 else 0x30), 1 << (pin % 32)),
            ]
        )
    both = LCD | TOUCH
    ops.extend(
        [
            *_expander(0x05, both, 0),  # preload low before enabling drivers
            *_expander(0x03, both, both),
            *_expander(0x07, both, 0),
            _write(GPIO + 8, IRQ),
            *_output(23),
            (3, 0, 0, 20_000),
            *_expander(0x0D, LCD, LCD),  # LCD input with pull-up and high-Z
            *_expander(0x0B, LCD, LCD),
            *_expander(0x03, LCD, 0),
            *_expander(0x07, LCD, LCD),
            *_expander(0x05, TOUCH, TOUCH),  # TOUCH push-pull high
            (3, 0, 0, 100_000),
            _write(GPIO + 0x28, IRQ),
            _write(MUX + 0x60, 0x200, 0x200),
            (3, 0, 0, 500_000),
            *_transfer([0xAA, 0, 0], [(21, 0xFF)]),
            *_transfer([0xAA, 0, 9], [(19, 0xFF)]),
        ]
    )
    return ops


def backlight() -> list[tuple[int, int, int, int]]:
    return [_write(GPIO + 8, BL)]


def status():
    # Use with_coord independently of reset and proximity indications.
    return _transfer([0xAA, 0, 0x10], [(8, 8)])


def contacts():
    return _transfer(
        [0xAA, 0, 0x14],
        [(REPORT + i, 0xBF if i % RECORD == 0 else 0xFF) for i in range(BURST)],
        stream=True,
    )


def decode() -> bytes:
    """8 with_coord, 18 record (0 for status), 9..12 XH, XL, YH, YL.

    Return -1 for another record, 1 for a press or 0 for release in cell 3.
    """
    p = Program()
    tmp, limit = 16, 17

    def double(cell):
        p.set(tmp, 0)
        p.sub(cell, tmp)
        p.sub(tmp, cell)

    def constant(value):
        p.set(limit, 1)
        for bit in bin(value)[3:]:
            double(limit)
            if bit == "1":
                p.sub(NEG, limit)

    p.sub(ZERO, 8, "invalid")
    p.sub(ZERO, 18, "request")
    constant(127)
    p.sub(limit, 9, "next")  # valid bit required
    p.sub(ONE, 9)
    for high, low, out, bound in ((9, 10, 4, 720), (11, 12, 5, 1280)):
        for _ in range(8):
            double(high)
        p.set(tmp, 0)
        p.sub(high, tmp)
        p.sub(low, tmp)
        p.set(out, 0)
        p.sub(tmp, out)
        constant(bound)
        p.sub(out, limit, "next")
    p.set(3, 1)
    p.jump("done")
    p.label("next")
    constant(CONTACTS)
    p.sub(18, limit, "invalid")
    p.label("request")
    p.set(3, 0)
    p.sub(ONE, 3)
    p.jump("done")
    p.label("invalid")
    for cell in (3, 4, 5):
        p.set(cell, 0)
    p.label("done")
    return p.binary()
