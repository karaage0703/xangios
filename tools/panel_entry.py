"""Regenerate the Tab5 startup, SUBLEQ I/O pages and peripheral transfers."""

from struct import pack, pack_into

from tools import panel_touch as touch
from tools.arcade import NEG, ONE, ZERO, Program
from tools.panel import (
    APPS,
    BASE,
    CELLS,
    DECODE_SLOT,
    EVENT,
    EVENT_SLOT,
    IO,
    LAYOUT,
    PAGES,
    PORT_SLOT,
    POWER,
    POWER_SLOT,
    ROOT,
    ROUTES,
    SLOTS,
    STACK,
    UNCACHED,
    USB,
    route_table,
)
from tools.panel_rv import Words

ALL = 0xFFFFFFFF
CACHE_INVALIDATE_ADDR = 0x4FC003E4  # ESP32-P4 ROM, ESP-IDF 5.4.4
CACHE_MAP_L1_DCACHE = 1 << 4
WDT = 0x50116000
FEED = [
    (1, WDT + 24, ALL, 0x50D83AA1),
    (1, WDT + 20, ALL, 1 << 31),
    (1, WDT + 24, ALL, 0),
]


def port():
    """SUBLEQ controls the transfer cursor and bounded retries.

    3 is the port selector, 4 the sampled completion bit, 5 the retry
    budget, 6 the next transfer or -1, 7 the cursor into the register data.
    """
    p = Program()
    p.set(6, 0)
    p.sub(ZERO, 3, "fault")
    p.sub(ONE, 5, "fault")
    p.copy(3, 6)
    p.copy(3, 23)
    p.sub(ONE, 23, "advance")
    p.sub(ONE, 23, "poll")
    p.jump("advance")
    p.label("fault")
    p.set(6, 0)
    p.sub(ONE, 6)
    p.jump("end")
    p.label("poll")
    p.sub(ZERO, 4, "end")
    p.set(6, 0)
    p.label("advance")
    p.sub(NEG, 7)
    p.label("end")
    return p.binary()


def event():
    """Convert a contact into a single tap. A release arms the next tap."""
    p = Program()
    # 3 contact, 4/5 physical pixels, 6 held, 7 tap, 8 seed, 9 entropy.
    p.set(7, 0)
    p.sub(ZERO, 3, "up")
    p.sub(ZERO, 6, "down")
    p.jump("end")
    p.label("down")
    p.set(6, 1)
    p.set(7, 1)
    p.copy(9, 8)
    # 1..16 from a free-running cycle counter, fold 10..16 into 1..7.
    p.set(23, 9)
    p.sub(23, 8, "small")
    p.jump("end")
    p.label("small")
    p.copy(9, 8)
    p.jump("end")
    p.label("up")
    p.set(6, 0)
    p.label("end")
    return p.binary()


def script(ops):
    data = bytearray()
    for op, addr, mask, value in ops:
        report_byte = (
            op == 4
            and addr == touch.DATA
            and touch.REPORT <= value < touch.REPORT + touch.BURST
        )
        if not 1 <= op <= 5 or (
            op in (4, 5) and not 8 <= value <= 21 and not report_byte
        ):
            raise ValueError("invalid register transfer")
        if op != 3 and (addr % 4 or not 0x50000000 <= addr < 0x50200000):
            raise ValueError(f"invalid device register {addr:#x}")
        if op == 2 and value & ~mask:
            raise ValueError("poll for impossible value")
        data.extend(pack("<4I", op, addr, mask, value))
    return data + bytes(16)


def prefix(code):
    from tools.panel_power import INITIAL

    if len(code) > 4096 - 256:
        raise ValueError("entry too large")
    desc = bytearray(256)
    pack_into("<I12x32s32s", desc, 0, 0xABCD5432, b"panel-1", b"xangiOS")
    pack_into("<HHB", desc, 176, 0, 199, 16)
    frame = pack("<3i84x", 0, -1, 1)
    routes = route_table()
    if ROUTES + len(routes) > CELLS + 600:
        raise ValueError("application table overlaps probe memory")
    return (bytes(desc) + code).ljust(4096, b"\0") + (
        frame * 3 + INITIAL + routes
    ).ljust(4096, b"\0")


class Entry(Words):
    # ABI: a0 is a program ID, a1 points to a frame. x8 IO, x9 table, x26 return
    # address. loop.bin preserves t0..t6, s0/s1, s9..s11 and ra.
    def start(self):
        self.li(2, STACK)
        self.li(8, IO)
        self.li(27, 0)
        self.vector = len(self.words)
        self.emit(0)
        self.emit(0)
        self.emit(0x30529073)  # csrw mtvec,t0, replaced below by trap vector
        self.emit(0x30047073)  # csrci mstatus,8

    def program(self, slot, frame):
        self.li(10, slot)
        self.li(11, frame)
        self.jump("run", 1)

    def invoke(self, column):
        # Label 0 is the menu. Its action address is never invoked.
        self.li(11, CELLS)
        self.load(7, 11, 72)
        self.li(5, len(APPS))
        self.branch(7, 5, "fault", 7)  # unsigned bounds check
        self.imm(10, 7, 4, 1)
        self.alu(10, 10, 11)
        self.load(10, 10, ROUTES - CELLS + 4 * column)
        self.branch(10, 0, "fault")
        self.jump("run", 1)

    def delay(self, us):
        self.li(10, us)
        self.li(5, 0x4FC0003C)  # P4 ROM ets_delay_us
        self.imm(1, 5, 0, 0, 0x67)

    def transfer(self, addr, error="fault"):
        self.load(9, 8, LAYOUT - IO)
        self.li(5, addr)
        self.alu(9, 9, 5)
        self.jump("script", 26)
        self.branch(5, 0, error, 1)

    def report(self, tag, regs=(), memory=()):
        # Diagnostic builds only. One short packet. Never wait for a USB host.
        skip = f"skip{len(self.words)}"
        self.li(29, USB)
        self.load(30, 29, 4)
        self.imm(30, 30, 2, 7)
        self.branch(30, 0, skip)
        self.li(30, ord(tag))
        self.store(30, 29)
        for reg in regs:
            self.imm(30, reg, 0)
            self.jump("send_word", 28)
        for addr in memory:
            self.li(30, addr)
            self.load(30, 30)
            self.jump("send_word", 28)
        self.li(30, 1)
        self.store(30, 29, 4)
        self.label(skip)

    def send_word(self):
        self.label("send_word")
        for i in range(4):
            if i:
                self.imm(30, 30, 8, 5)
            self.imm(31, 30, 255, 7)
            self.store(31, 29)
        self.ret(28)

    def runtime(self, debug=False):
        self.label("script")
        self.store(0, 8, 28)
        self.label("fetch")
        self.load(5, 8, 28)
        self.imm(5, 5, 4, 1)
        self.alu(25, 9, 5)
        self.load(5, 25)
        self.branch(5, 0, "done")
        self.store(5, 8, 12)
        self.store(0, 8, 16)
        self.li(5, 4096)
        self.store(5, 8, 20)
        self.label("port")
        self.program(PORT_SLOT, IO)
        self.load(5, 8, 24)
        self.branch(5, 0, "fetch")
        self.branch(5, 0, "done", 4)
        self.load(6, 25, 4)
        self.load(7, 25, 8)
        self.load(28, 25, 12)
        for n, label in enumerate(("put", "poll", "delay", "get", "cell"), 1):
            self.li(29, n)
            self.branch(5, 29, label)
        self.jump("fault")
        self.label("cell")
        self.imm(28, 28, 2, 1)
        self.alu(28, 28, 8)
        self.load(28, 28)
        self.label("put")
        self.li(29, -1)
        self.branch(7, 29, "write")
        self.load(29, 6)
        self.alu(28, 28, 29, 4)  # XOR, AND, XOR replaces just the selected bits
        self.alu(28, 28, 7, 7)
        self.alu(28, 28, 29, 4)
        self.label("write")
        self.store(28, 6)
        self.fence()
        self.jump("fetch")
        self.label("poll")
        self.load(29, 6)
        self.alu(29, 29, 7, 7)
        self.alu(29, 29, 28, 4)
        self.imm(29, 29, 1, 3)  # seqz
        self.store(29, 8, 16)
        self.jump("port")
        self.label("delay")
        self.imm(10, 28, 0)
        self.li(5, 0x4FC0003C)
        self.imm(1, 5, 0, 0, 0x67)
        self.jump("fetch")
        self.label("get")
        self.load(29, 6)
        self.alu(29, 29, 7, 7)
        self.imm(28, 28, 2, 1)
        self.alu(28, 28, 8)
        self.store(29, 28)
        self.jump("fetch")
        self.label("done")
        self.ret(26)
        self.label("run")
        # All records were checked before the first call. SUBLEQ can only
        # write its private frame, never the XSQT table or its bounds.
        self.load(12, 8, LAYOUT - IO + 4)
        self.branch(10, 12, "fault", 7)  # invalid unsigned ID
        self.li(12, PAGES)
        self.imm(10, 10, 3, 1)
        self.alu(10, 10, 12)
        self.load(10, 10, 12)
        self.alu(10, 10, 12)
        self.load(12, 10)
        self.li(13, 0)  # pc
        self.li(21, 24)  # number of cells
        loop = (ROOT / "adapters/arch/rv32i/loop.bin").read_bytes()
        if len(loop) != 140:
            raise ValueError("unexpected executor")
        # Skip the legacy 682 bound. All remaining relative branches
        # (including error and termination) keep their original targets.
        self.data(loop[0x18:])
        self.ret()
        if debug:
            self.send_word()
        self.label("fault")
        if debug:
            self.delay(100000)
            self.report("!", [25, 9], (IO + 28, IO + 84, 0x500C4020, 0x500C4008))
        self.jump("fault")
        self.label("trap")
        if debug:
            self.emit(0x342022F3)
            self.emit(0x34102373)
            self.emit(0x343023F3)
            self.report("?", [5, 6, 7])
        self.jump("trap")
        self.words[self.vector] = (
            (BASE + 256 + self.labels["trap"] * 4 + 2048) & 0xFFFFF000
        ) | 0x2B7
        self.words[self.vector + 1] = (
            ((256 + self.labels["trap"] * 4) & 4095) << 20
        ) | 0x28293

    def descriptors(self, dsi):
        """Build the linked list in uncached SRAM, one item per physical row."""
        # Flash boot leaves cached aliases of the loader and its stack here.
        # Discard only the ranges we are about to overwrite in full. A late
        # cache writeback can otherwise replace a live DMA link mid-frame.
        for base, size in (
            (dsi.LLI, dsi.LLI_COUNT * dsi.LLI_STRIDE),
            (dsi.FB, dsi.ROW_BYTES * (dsi.LLI_COUNT // dsi.REPEAT)),
        ):
            if base % 128 or size % 128:
                raise ValueError("DMA storage must own complete cache lines")
            self.li(10, CACHE_MAP_L1_DCACHE)
            self.li(11, base)
            self.li(12, size)
            self.li(5, CACHE_INVALIDATE_ADDR)
            self.imm(1, 5, 0, 0, 0x67)
            self.branch(10, 0, "fault", 1)
        self.fence()
        self.li(5, dsi.LLI + UNCACHED)
        self.li(6, dsi.FB)
        self.li(7, dsi.LLI + 65)
        self.li(28, dsi.LLI_COUNT // dsi.REPEAT)
        self.label("line")
        self.li(29, dsi.REPEAT)
        self.label("repeat")
        self.store(6, 5)
        self.store(0, 5, 4)
        for off, value in [
            (8, dsi._FIFO),
            (16, dsi.ROW_BYTES // 8 - 1),
            (32, dsi._CTL_LO),
            (36, dsi.LLI_CTL_HI),
        ]:
            self.li(30, value)
            self.store(30, 5, off)
        for i in (12, 20, 28, 40, 44, 48, 52, 56, 60):
            self.store(0, 5, i)
        self.store(7, 5, 24)
        self.imm(5, 5, 64)
        self.imm(7, 7, 64)
        self.imm(29, 29, -1)
        self.branch(29, 0, "repeat", 1)
        self.imm(6, 6, dsi.ROW_BYTES)
        self.imm(28, 28, -1)
        self.branch(28, 0, "line", 1)
        self.li(30, 1)
        self.store(30, 5, -40)
        self.li(30, dsi.LLI_CTL_HI | dsi.LLI_LAST_MASK)
        self.store(30, 5, -28)
        self.fence()

    def refresh(self, dsi, addr):
        status, done, _ = dsi.rearm()
        self.li(5, status)
        self.load(5, 5)
        self.imm(5, 5, done, 7)
        # Leave the bus idle between polls. Read the sensor once per frame.
        self.branch(5, 0, "service")
        self.li(5, dsi.LLI + UNCACHED + dsi.LLI_VALID_OFFSET)
        self.li(6, dsi.LLI_COUNT - 1)
        self.li(7, dsi.LLI_CTL_HI)
        self.label("valid")
        self.store(7, 5)
        self.imm(5, 5, dsi.LLI_STRIDE)
        self.imm(6, 6, -1)
        self.branch(6, 0, "valid", 1)
        self.li(7, dsi.LLI_CTL_HI | dsi.LLI_LAST_MASK)
        self.store(7, 5)
        self.fence()
        self.transfer(addr)
        self.imm(27, 27, 1)

    def status(self, addr):
        self.transfer(addr, "touch_error")

    def contacts(self, addr):
        self.transfer(addr, "touch_error")

    def sample(self, addresses, debug):
        self.status(addresses["status"])
        self.store(0, 8, 72)
        self.program(DECODE_SLOT, IO)
        self.load(5, 8, 12)
        self.branch(5, 0, "sampled")
        self.contacts(addresses["contacts"])
        self.li(6, IO + touch.REPORT * 4)
        self.li(7, 0)
        self.label("record")
        self.imm(7, 7, 1)
        self.store(7, 8, 72)
        for offset in range(0, 16, 4):
            self.load(5, 6, offset)
            self.store(5, 8, 36 + offset)
        self.program(DECODE_SLOT, IO)
        self.load(5, 8, 12)
        self.branch(5, 0, "sampled", 5)  # A point or a release
        self.imm(6, 6, touch.RECORD * 4)
        self.li(5, touch.CONTACTS)
        self.branch(7, 5, "record", 6)
        self.label("touch_error")
        if debug:
            self.report("E", [27], (IO + 28, touch.RAW, touch.STATUS))
        self.jump("service")  # Never dispatch a failed or partial sample.
        self.label("sampled")

    def validate(self):
        """Validate all XSQT ranges and forward branches before changing any frame."""
        # a0 = base, a1 = end, a2 = number of remaining rows, a3 = row,
        # a4 = canonical cursor. The loader supplies independent bounds.
        self.li(10, PAGES)
        self.load(11, 8, LAYOUT - IO)
        self.li(5, BASE + 0x25000)
        self.branch(5, 11, "fault", 6)
        self.load(12, 8, LAYOUT - IO + 4)
        self.li(5, len(SLOTS))
        self.branch(5, 12, "fault", 6)
        self.branch(12, 0, "fault")
        self.imm(13, 10, 12)
        self.imm(14, 12, 3, 1)
        self.alu(14, 14, 13)
        self.branch(11, 14, "fault", 6)
        for offset, value in ((0, 0x54515358), (4, 1)):  # XSQT, version 1
            self.load(5, 10, offset)
            self.li(6, value)
            self.branch(5, 6, "fault", 1)
        self.load(5, 10, 8)
        self.branch(5, 12, "fault", 1)

        self.label("row_check")
        self.load(5, 13)
        self.alu(6, 14, 10, sub=True)
        self.branch(5, 6, "fault", 1)
        self.imm(14, 14, 4)
        self.branch(11, 14, "fault", 6)
        self.load(15, 14, -4)  # N
        self.branch(15, 0, "fault")
        self.imm(5, 15, 16, 5)
        self.branch(5, 0, "fault", 1)  # N <= 65535, hence 6*N cannot wrap
        self.imm(5, 15, 1, 1)
        self.alu(5, 5, 15)
        self.imm(5, 5, 1, 1)
        self.alu(6, 14, 5)
        self.branch(11, 6, "fault", 6)
        self.imm(5, 5, 4)
        self.load(6, 13, 4)
        self.branch(5, 6, "fault", 1)

        self.li(16, 0)
        self.li(17, 24)
        self.label("op_check")
        for offset in (0, 2):
            self.load(5, 14, offset, 5)  # lhu
            self.branch(5, 17, "fault", 7)
        self.load(5, 14, 4, 5)
        self.branch(16, 5, "fault", 7)
        self.branch(15, 5, "fault", 6)
        self.imm(14, 14, 6)
        self.imm(16, 16, 1)
        self.branch(16, 15, "op_check", 6)
        self.imm(5, 14, 2, 7)
        self.branch(5, 0, "aligned")
        self.imm(14, 14, 2)
        self.branch(11, 14, "fault", 6)
        self.load(5, 14, -2, 5)
        self.branch(5, 0, "fault", 1)
        self.label("aligned")
        self.imm(13, 13, 8)
        self.imm(12, 12, -1)
        self.branch(12, 0, "row_check", 1)
        self.branch(14, 11, "fault", 1)

    def power(self):
        # Read just the VO3 trim fields. The LDO search runs in SUBLEQ.
        self.li(6, 0x5012D04C)
        self.load(5, 6)
        self.li(7, 0x1F00)
        self.alu(5, 5, 7, 7)
        self.branch(5, 0, "uncalibrated")
        self.load(5, 6, 4)
        self.li(6, POWER)
        for i, (shift, mask) in enumerate(((6, 255), (14, 63), (20, 63))):
            self.imm(7, 5, shift, 5)
            self.imm(7, 7, mask, 7)
            self.store(7, 6, 12 + 4 * i)
        self.label("uncalibrated")
        self.li(7, 128)
        self.label("calibrate")
        self.program(POWER_SLOT, POWER)
        self.imm(7, 7, -1)
        self.branch(7, 0, "calibrate", 1)
        self.load(5, 11, 36)
        self.load(6, 11, 40)
        self.imm(5, 5, 28, 1)
        self.imm(6, 6, 23, 1)
        self.alu(5, 5, 6, 6)
        self.li(6, 1 << 26)
        self.alu(5, 5, 6, 6)
        self.store(5, 8, 80)

    def blitter(self, art, dsi):
        # Compose the complete view off-screen. DMA must never see a base
        # rectangle temporarily cover the keys, digits or game pieces.
        width, height = dsi.WIDTH // 8, dsi.LLI_COUNT // dsi.REPEAT
        canvas = dsi.FB + height * dsi.ROW_BYTES
        previous = canvas + width * height
        if previous + width * height > 0x4FF80000:
            raise ValueError("indexed frames exceed the Tab5 SRAM budget")
        self.label("draw")
        self.li(11, CELLS)
        self.store(0, 11, 84)
        self.label("view")
        self.invoke(2)
        self.load(5, 11, 76)
        self.branch(5, 0, "present")
        self.li(6, 255)
        self.branch(6, 5, "fault", 6)
        self.load(7, 11, 84)
        self.li(6, 32)
        self.branch(6, 7, "fault", 6)
        self.load(6, 8, LAYOUT - IO)
        self.li(7, art)
        self.alu(6, 6, 7)
        self.imm(5, 5, 3, 1)
        self.alu(5, 5, 6)
        self.imm(5, 5, 504)
        self.load(7, 5, 0, 4)  # left
        self.load(10, 5, 1, 4)  # top
        self.load(11, 5, 2, 4)  # width
        self.load(12, 5, 3, 4)  # height
        self.load(13, 5, 4)
        self.branch(11, 0, "fault")
        self.branch(12, 0, "fault")
        self.alu(13, 13, 6)
        for pos, size, limit in ((7, 11, width), (10, 12, height)):
            self.alu(14, pos, size)
            self.li(15, limit)
            self.branch(15, 14, "fault", 6)
        self.li(14, canvas)
        self.alu(14, 14, 7)
        for shift in range(width.bit_length()):  # y * 90 on RV32I
            if width & (1 << shift):
                self.imm(7, 10, shift, 1)
                self.alu(14, 14, 7)
        self.label("row")
        self.imm(15, 14, 0)
        self.imm(16, 11, 0)
        self.label("pixel")
        self.load(17, 13, 0, 4)
        self.store(17, 15, 0, 0)
        self.imm(13, 13, 1)
        self.imm(15, 15, 1)
        self.imm(16, 16, -1)
        self.branch(16, 0, "pixel", 1)
        self.imm(14, 14, width)
        self.imm(12, 12, -1)
        self.branch(12, 0, "row", 1)
        self.jump("view")

        # Both index planes are CPU-only. Expand only the pixels that
        # changed, except before the first refresh (x27 == 0) when the
        # previous plane and the RGB565 framebuffer are uninitialized.
        self.label("present")
        self.load(6, 8, LAYOUT - IO)
        self.li(7, art)
        self.alu(6, 6, 7)
        self.li(13, canvas)
        self.li(14, previous)
        self.li(15, dsi.FB + UNCACHED)
        self.li(16, width * height)
        self.label("compare")
        self.load(17, 13, 0, 4)
        self.branch(27, 0, "expand")
        self.load(28, 14, 0, 4)
        self.branch(17, 28, "advance_pixel")
        self.label("expand")
        self.store(17, 14, 0, 0)
        self.imm(17, 17, 1, 1)
        self.alu(17, 17, 6)
        self.load(17, 17, 0, 5)
        self.imm(28, 17, 16, 1)
        self.alu(17, 17, 28, 6)
        for offset in range(0, 16, 4):
            self.store(17, 15, offset)
        self.label("advance_pixel")
        self.imm(13, 13, 1)
        self.imm(14, 14, 1)
        self.imm(15, 15, 16)
        self.imm(16, 16, -1)
        self.branch(16, 0, "compare", 1)
        self.label("painted")
        self.fence()
        self.ret(4)


def tables():
    from tools import panel_dsi as d

    segments = {}
    raw = bytearray()
    for name, ops in (
        ("reset", touch.init()),
        ("display", d.init()),
        ("light", touch.backlight()),
        ("frame", d.rearm()[2]),
        ("status", touch.status()),
        ("contacts", touch.contacts()),
        ("feed", FEED),
    ):
        segments[name] = len(raw)
        raw += script(ops)
    return segments, bytes(raw)


def entry(debug=False, writer=Entry):
    from tools import panel_dsi as d

    addresses, ops = tables()
    w = writer()
    w.start()
    w.validate()
    w.descriptors(d)
    w.transfer(addresses["reset"])
    w.load(5, 8, 84)
    w.li(6, 1)
    w.branch(5, 6, "fault", 1)  # v3 only
    w.load(5, 8, 76)
    w.li(6, touch.CONTACTS)
    w.branch(5, 6, "fault", 1)
    w.power()
    if debug:
        w.report("F", memory=[IO + 80])
    w.jump("draw", 4)
    w.transfer(addresses["display"])
    w.transfer(addresses["light"])
    w.label("service")
    w.refresh(d, addresses["frame"])
    w.transfer(addresses["feed"])
    w.sample(addresses, debug)
    if debug:
        w.report(
            "A",
            [27],
            (
                0x50081188,
                0x500A0858,
                0x500A00BC,
                0x500A00C0,
                CELLS + 72,
                CELLS + 28,
                IO + 12,
                IO + 16,
                IO + 20,
                IO + 32,
                IO + 72,
            ),
        )
    w.li(7, EVENT)
    for offset in (12, 16, 20):
        w.load(5, 8, offset)
        w.store(5, 7, offset)
    # Sample the free-running cycle counter. The event page selects a seed.
    w.emit(0xC00022F3)
    w.imm(5, 5, 5, 5)
    w.imm(5, 5, 15, 7)
    w.imm(5, 5, 1)
    w.store(5, 7, 36)
    w.program(EVENT_SLOT, EVENT)
    w.load(5, 7, 28)
    w.branch(5, 0, "service")
    w.li(6, CELLS)
    for offset in (0, 4):
        w.load(5, 7, 16 + offset)
        w.imm(5, 5, 3, 5)  # pixels to 8x8 cells
        w.store(5, 6, 76 + offset)
    w.load(5, 7, 32)
    w.store(5, 6, 16)
    w.invoke(1)
    w.load(5, 6, 12)
    w.load(7, 6, 72)
    w.branch(7, 0, "redraw")
    w.branch(5, 0, "redraw", 4)
    w.invoke(0)
    w.store(7, 6, 72)  # app reset clears this private register
    w.label("redraw")
    w.jump("draw", 4)
    w.jump("service")
    w.blitter(len(ops), d)
    w.runtime(debug)
    return w.binary()


def parts():
    from tools import panel_power, panel_touch

    return {
        "panel_entry": prefix(entry()),
        "panel_data": tables()[1],
        "panel_port": port(),
        "panel_decode": panel_touch.decode(),
        "panel_event": event(),
        "panel_power": panel_power.calibration(),
    }
