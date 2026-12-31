"""Execute the complete P4 image. Only hardware and ROM calls are simulated."""

import unittest
from hashlib import sha256
from struct import iter_unpack, pack, pack_into, unpack, unpack_from

import unicorn as u
from test_panel_ui import ART, INITIAL, frame, tap
from unicorn import riscv_const as rv

from tools import panel as p
from tools import (
    panel_apps,
    panel_entry,
    panel_power,
    panel_probe,
    panel_ui,
    program_table,
)
from tools import panel_dsi as d
from tools.host.emulate import Loop


def pixels(state, art=ART):
    data = bytearray(720 * 160 * 2)
    for i in frame(state):
        x, y, w, h, start = unpack_from("<BBBBI", art, 512 + (i - 1) * 8)
        for row in range(y, y + h):
            for col in range(x, x + w):
                offset = 16 * (row * 90 + col)
                color = 2 * art[start]
                data[offset : offset + 16] = art[color : color + 2] * 8
                start += 1
    return data


class Panel(unittest.TestCase):
    def test_image(self):
        for name, blob in panel_entry.parts().items():
            self.assertEqual((p.DIR / f"{name}.bin").read_bytes(), blob)
        for name in p.SLOTS:
            with self.subTest(page=name):
                page = (p.ROOT / f"{name}.bin").read_bytes()
                (count,) = unpack_from("<I", page)
                self.assertTrue(1 <= count <= 65535)
                stop = 4 + count * 6
                self.assertEqual(program_table.body(page), page[:stop])
                for pc, (a, b, next_pc) in enumerate(iter_unpack("<HHH", page[4:stop])):
                    self.assertTrue(a < 24 and b < 24 and pc < next_pc <= count)
        firmware = p.build()
        self.assertEqual(firmware[:2], b"\xe9\x03")
        self.assertEqual(unpack_from("<I", firmware, 4)[0], p.BASE + 256)
        self.assertEqual(sha256(firmware[:-32]).digest(), firmware[-32:])
        self.assertEqual(
            firmware.count(
                (p.ROOT / "adapters/arch/rv32i/loop.bin").read_bytes()[0x18:]
            ),
            1,
        )
        self.assertNotIn(b"xangiOS: Pocket Arcade ready", firmware)

    def test_packed_slots(self):
        blob = p.layout()
        self.assertEqual(unpack_from("<4sII", blob), (b"XSQT", 1, len(p.SLOTS)))
        self.assertIn(blob, p.build(ram=True))
        for index, name in enumerate(p.SLOTS):
            with self.subTest(slot=name):
                page = (p.ROOT / f"{name}.bin").read_bytes()
                start, size = program_table.lookup(blob, index)
                self.assertEqual(blob[start : start + size], program_table.body(page))
        self.assertLess(len(blob), len(p.SLOTS) * 4096)

    def test_boot_validation(self):
        # An invalid record must halt the boot before any frame is modified.
        ram = p.build(ram=True)
        payload = ram[32 : 32 + unpack_from("<I", ram, 28)[0]]
        xsqt = p.layout()
        first = unpack_from("<I", xsqt, 12)[0]
        last = program_table.lookup(xsqt, len(p.SLOTS) - 1)[0]
        pad = next(
            start + size
            for start, size in iter_unpack("<II", xsqt[12:first])
            if size % 4
        )
        # Identify the fault loop without relying on a hard-coded PC.
        end = p.BASE + 256 + len(panel_entry.entry())
        fault = end - 8
        self.assertEqual(unpack_from("<I", payload, fault - p.BASE)[0], 0x6F)
        for offset, fmt, bad in (
            (0, "I", 0),
            (4, "I", 2),
            (8, "I", 0xFFFFFFFF),
            (12, "I", first - 4),
            (16, "I", 0xFFFFFFFE),
            (20, "I", first),
            (first, "I", 0),
            (first, "I", 0x80000001),
            (last + 4, "H", 24),
            (last + 8, "H", 0),
            (pad, "H", 1),
            (p.LAYOUT - p.PAGES, "I", p.PAGES + len(xsqt) - 1),
            (p.LAYOUT - p.PAGES, "I", p.PAGES + len(xsqt) + 4),
            (p.LAYOUT - p.PAGES, "I", 0xFFFFFFFF),
        ):
            with self.subTest(offset=offset, bad=bad):
                data = bytearray(payload)
                pack_into("<" + fmt, data, p.PAGES - p.BASE + offset, bad)
                vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
                vm.mem_map(p.BASE, 0x25000)
                vm.mem_write(p.BASE, bytes(data))
                before = vm.mem_read(p.STATE, p.PAGES - p.STATE)
                vm.emu_start(p.BASE + 256, fault, count=100000)
                self.assertEqual(vm.reg_read(rv.UC_RISCV_REG_PC), fault)
                self.assertEqual(vm.mem_read(p.STATE, p.PAGES - p.STATE), before)

    def test_long_input(self):
        # Reach the 683rd instruction in the actual Tab5 runner. Only that
        # instruction changes cell 23, so a 682-step truncation is visible.
        n = 683
        body = (
            pack("<I", n)
            + b"".join(pack("<3H", 0, 0, pc + 1) for pc in range(n - 1))
            + pack("<3H", 2, 23, n)
        )
        xsqt = p.layout(touch=body)
        slot = p.SLOTS.index("samples/apps/panel_input")
        self.assertEqual(program_table.lookup(xsqt, slot)[1], 4 + 6 * n)
        code = panel_entry.Entry()
        code.start()
        code.validate()
        code.program(slot, p.CELLS)
        exit_pc = p.BASE + 256 + len(code.words) * 4
        code.runtime()
        boot = bytearray(panel_entry.prefix(code.binary()))
        pack_into("<II", boot, p.LAYOUT - p.BASE, p.PAGES + len(xsqt), len(p.SLOTS))
        vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
        vm.mem_map(p.BASE, 0x25000)
        vm.mem_write(p.BASE, bytes(boot) + xsqt)
        vm.emu_start(p.BASE + 256, exit_pc, count=100000)
        self.assertEqual(vm.reg_read(rv.UC_RISCV_REG_PC), exit_pc)
        self.assertEqual(
            unpack("<24i", vm.mem_read(p.CELLS, 96)), (0, -1, 1, *([0] * 20), -1)
        )

    def test_loader_layout(self):
        for debug in (False, True):
            ram = p.build(debug, ram=True)
            self.assertEqual(ram[:2], b"\xe9\x01")
            base, size = unpack_from("<II", ram, 24)
            self.assertEqual(base, p.BASE)
            payload = ram[32 : 32 + size]
            flash = p.build(debug)
            offset = 24
            check = 0xEF
            mapped = set()
            for i, expected in enumerate(
                [payload[:256], payload[256:], sha256(payload).digest()]
            ):
                addr, length = unpack_from("<II", flash, offset)
                offset += 8
                if i == 1:
                    self.assertEqual(addr, p.BASE + 256)
                else:
                    self.assertEqual(offset % 65536, addr % 65536)
                    self.assertTrue(0x40000000 <= addr < 0x44000000)
                    mapped.add(addr // 65536)
                self.assertEqual(flash[offset : offset + length], expected)
                for byte in expected:
                    check ^= byte
                offset += length
            self.assertEqual(len(mapped), 2)
            self.assertEqual(flash[-33], check)
            self.assertEqual(flash[-32:], sha256(flash[:-32]).digest())

    def test_board_capture(self):
        capture = p.ROOT / "samples/tests/fixtures/tab5/panel.txt"
        rows = capture.read_text().splitlines()
        # The saved board capture belongs to #32, before migration to XSQT.
        self.assertEqual(
            rows[0].split(),
            [
                "17f1f0576189c8e061c03cc9ddad12f8414b3c83b6ed448b1fc84712f61f9d59",
                "8672e7daae9f606b3c1c92b2d96b0219b937724b63a5d540930f0c560d97b15f",
            ],
        )
        # Pin the current probe image separately from the historical capture.
        self.assertEqual(
            sha256(panel_probe.build()).hexdigest(),
            "c879843457434257c00c4c4ff286362d699997b7a107d88aead7f000e28eaece",
        )
        # Include the power-up packet in the raw USB capture.
        raw = bytes.fromhex("46000080e5" + "".join(rows[1:]))
        self.assertEqual(
            sha256(raw).hexdigest(),
            "ce41f98aa3ed7364f301506a6b83e91f2b5cde6d75361c112c74bce02963ba00",
        )
        for ram in (True, False):
            self.assertIn(p.layout(), panel_probe.build(ram=ram))
        state = INITIAL
        steps = [None, *panel_probe.samples()]
        self.assertEqual(len(rows), 1 + len(steps))
        for step, row in zip(steps, rows[1:]):
            if step is not None:
                state = tap(state, *step)
            checksum = 0
            for (word,) in iter_unpack("<I", pixels(state)):
                checksum = (31 * checksum + word) & 0xFFFFFFFF
            expected = [checksum, *[state[i] & 0xFFFFFFFF for i in panel_probe.COLUMNS]]
            self.assertEqual(bytes.fromhex(row), b"S" + pack("<12I", *expected))

    def test_factory_trim(self):
        cpu = Loop("rv32i", panel_power.calibration())
        for raw in [
            (0, 0, 0),
            (12, 6, 15),
            (127, 31, 31),
            (128, 32, 32),
            (255, 63, 63),
            (135, 50, 37),
        ]:
            cells = bytearray(panel_power.INITIAL)
            cells[12:24] = pack("<3i", *raw)
            for _ in range(128):
                cells = cpu.execute(bytes(cells))

            def trim(code, sign, bias, default):
                return (
                    bias + (sign - code if code >= sign else code) if code else default
                )

            k = trim(raw[0], 128, 975, 1000)
            v = trim(raw[1], 32, -3, 0)
            c = trim(raw[2], 32, 990, 1000)
            expected = min(
                (
                    abs(
                        ((10 + a if a < 9 else 2 * a + 2) * k + 20 * v) * (4000 + b * c)
                        - 200000000
                    ),
                    a,
                    b,
                )
                for a in range(16)
                for b in range(8)
            )
            self.assertEqual(unpack_from("<3i", cells, 32), expected)

    def test_image_session(self):
        self.exercise(None, ART)

    def test_reordered_session(self):
        # The reference still receives the original touches. Only remap the
        # physical home-screen coordinates sent to the simulated P4.
        order = panel_apps.ORDER[::-1]
        self.exercise(order, panel_ui.atlas(order)[1])

    def test_games_only_session(self):
        order = ("rise", "lights", "lines")
        self.exercise(
            order, panel_ui.atlas(order, panel_apps.GAMES)[1], games_only=True
        )

    def test_probe_session(self):
        # Compare the new diagnostic firmware with the previous board run.
        capture = p.ROOT / "samples/tests/fixtures/tab5/panel.txt"
        self.exercise(None, ART, packets=capture.read_text().splitlines()[1:])

    def exercise(self, order, art, *, games_only=False, packets=None):
        data = (
            p.build(ram=True, order=order, games_only=games_only)
            if packets is None
            else panel_probe.build()
        )
        report = bytearray()
        frames = []
        start, n = unpack_from("<II", data, 24)
        vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
        vm.mem_map(start, 0xC0000)
        vm.mem_map(start + p.UNCACHED, 0xC0000)
        vm.mem_write(start, data[32 : 32 + n])
        vm.mem_map(0x4FC00000, 4096)
        vm.mem_write(0x4FC0003C, pack("<I", 0x8067))
        # Model the P4 ROM cache operation independently of the encoder.
        # The bootloader may still own dirty lines where the DMA list goes.
        invalidated = []

        def invalidate(vm, address, size, user):
            args = (rv.UC_RISCV_REG_A0, rv.UC_RISCV_REG_A1, rv.UC_RISCV_REG_A2)
            mask, base, length = (vm.reg_read(i) for i in args)
            invalidated.append((mask, base, length))
            self.assertEqual(vm.mem_read(base + p.UNCACHED, length), bytes(length))

        vm.mem_write(0x4FC003E4, pack("<II", 0x513, 0x8067))  # return 0
        vm.hook_add(u.UC_HOOK_CODE, invalidate, begin=0x4FC003E4, end=0x4FC003E4)
        # Peripheral readbacks. Simulate one contact, a held sample, then release.
        regs = {
            0x500E6024: 1 << 16,
            0x500E6028: 23 << 16,
            0x500A00B0: 0x95,
            0x500A0074: 5,
            0x50081188: 2,
        }
        chip = {}
        tx = []
        rx = []
        finger = [0] * 71
        reads = []
        injected_failure = False

        def read(vm, off, size, user):
            addr = 0x50000000 + off
            if addr == p.USB + 4:
                return 2
            if addr == 0x500C401C:
                return rx.pop(0)
            if addr == 0x500C4008:
                return len(rx) << 8
            if addr == 0x500C4020:
                if injected_failure and len(rx) == 56:
                    return 0x401
                return 1 if len(rx) > 14 else 128
            if addr in (0x50081058, 0x50081018):
                return 0
            return regs.get(addr, 0)

        def write(vm, off, size, val, user):
            addr = 0x50000000 + off
            regs[addr] = val
            if addr == p.USB:
                report.append(val)
            if addr == p.USB + 4:
                if report.startswith(b"S"):
                    frames.append(report.hex())
                    if packets is not None and len(frames) == len(packets):
                        vm.emu_stop()
                report.clear()
            if addr == 0x500C4018 and val & 0x1000:
                rx.clear()
            if addr == 0x500C401C:
                tx.append(val)
            if addr == 0x500C4004 and val & 32:
                if tx[0] == 0x86:
                    if regs[0x500C405C] == 0x902:
                        rx.append(chip.get(tx[1], 0))
                    else:
                        chip[tx[1]] = tx[2]
                else:
                    reads.append(tx[2])
                    if injected_failure and tx[2] == 16 and reads.count(20) == 2:
                        finger[:] = [0] * 71
                    rx.extend({0: [1], 9: [10], 16: finger[:1], 20: finger[1:]}[tx[2]])
                tx.clear()

        vm.mmio_map(0x50000000, 0x200000, read, None, write, None)
        at = start + 256
        if packets is not None:
            vm.emu_start(at, 0, count=300_000_000)
            self.assertEqual(frames, packets)
            return
        end = at + 4 * next(
            i
            for i in range(900)
            if unpack_from("<I", data, 288 + i * 4)[0] == 0xC00022F3
        )
        pc = rv.UC_RISCV_REG_PC

        def step(seed, n=6_000_000):
            vm.emu_start(vm.reg_read(pc), end, count=n)
            self.assertEqual(vm.reg_read(pc), end)
            vm.reg_write(rv.UC_RISCV_REG_T0, (seed - 1) << 5)
            vm.reg_write(pc, end + 4)

        vm.reg_write(pc, at)
        step(1)
        self.assertEqual(invalidated, [(16, d.LLI, 81920), (16, d.FB, 230400)])
        self.assertEqual(
            vm.mem_read(d.LLI + p.UNCACHED, 81920), d.descriptors(d.FB, d.LLI)
        )
        self.assertEqual(regs[0x501151C4], 0x97000000)
        state = INITIAL
        self.assertEqual(
            bytes(vm.mem_read(d.FB + p.UNCACHED, 230400)), pixels(state, art)
        )
        self.assertEqual(reads, [0, 9, 16])
        # Verify that an I2C error after a good status cannot dispatch a stale touch.
        finger[:8] = [8, 129, 104, 2, 192, 1, 0, 0]
        injected_failure = True
        step(1)
        self.assertEqual(reads[3:], [16, 20, 16, 20, 16])
        self.assertEqual(vm.mem_read(p.EVENT + 24, 8), bytes(8))
        self.assertEqual(vm.mem_read(p.CELLS + 72, 4), bytes(4))
        injected_failure = False
        # Dispatch must preserve the route table, XSQT bounds and programs.
        # Skip the live touch report between the directory and the programs.
        protected = (
            (p.ROUTES, 16 * len(p.APPS)),
            (p.LAYOUT, 8),
            (p.PAGES, unpack_from("<I", data, 32 + p.LAYOUT - p.BASE)[0] - p.PAGES),
        )
        before = {addr: bytes(vm.mem_read(addr, size)) for addr, size in protected}
        if games_only:
            # Tap the vacant fourth card before launching any game.
            samples = [(45, 147, 1), *panel_probe.game_samples()]
        else:
            # CALC HOME -> LIGHTS -> first move, reusing the same frame.
            samples = list(panel_probe.samples()) + list(panel_probe.game_samples())[:2]
        # Final pixels alone cannot detect painting over the keypad with
        # the background and restoring it during an in-flight DMA transfer.
        fb = d.FB + p.UNCACHED
        writes = []
        track = False

        def trace_store(vm, access, addr, size, value, user):
            if track:
                writes.append((addr - fb, size, value))

        vm.hook_add(u.UC_HOOK_MEM_WRITE, trace_store, begin=fb, end=fb + 230400 - 1)
        for index, (x, y, seed) in enumerate(samples):
            ref_y = y
            if order and not state[18]:
                mode = next(
                    mode for top, h, mode, _ in panel_apps.cards() if top <= y < top + h
                )
                if games_only and mode == 4:
                    ref_y = 0  # outside every card in the four-app reference
                else:
                    position = order.index(panel_apps.ORDER[mode - 1])
                    y = 54 + 31 * position
            finger[0] = 0x88 if index % 2 == 0 else 8
            start_slot = 1 + 7 * (index % 10)
            finger[start_slot : start_slot + 7] = [
                128 + (x >> 5),
                x * 8 & 255,
                y >> 5,
                y * 8 & 255,
                1,
                0,
                0,
            ]
            next_state = tap(state, x, ref_y, seed)
            track = state[18] == next_state[18] == 4
            writes.clear()
            if track:
                old = bytes(vm.mem_read(fb, 230400))
            step(seed)
            step(seed)
            self.assertEqual(reads[-2:], [16, 20])
            finger[:] = [0] * 71
            step(seed)
            self.assertEqual(reads[-2:], [20, 16])
            for addr, expected in before.items():
                self.assertEqual(vm.mem_read(addr, len(expected)), expected, hex(addr))
            launching = not state[18]
            state = next_state
            if launching and state[18] in (1, 2, 3):
                self.assertEqual(state[:19], tap(INITIAL, x, ref_y, seed)[:19])
            self.assertEqual(
                unpack("<19i", vm.mem_read(p.CELLS, 76)), tuple(state[:19])
            )
            got = bytes(vm.mem_read(d.FB + p.UNCACHED, 230400))
            self.assertEqual(sha256(got).digest(), sha256(pixels(state, art)).digest())
            if track:
                # Exactly one final store per changed word, including AC,
                # negative results, repeated equals and recovery from ERROR.
                delta = [
                    (i, 4, unpack_from("<I", got, i)[0])
                    for i in range(0, len(got), 4)
                    if old[i : i + 4] != got[i : i + 4]
                ]
                self.assertEqual(len(writes), len(delta))
                self.assertEqual(writes, delta)
                for offset, _, _ in writes:
                    row, col = divmod(offset // 16, 90)
                    self.assertTrue(36 <= row <= 50 and 11 <= col <= 77, (row, col))
