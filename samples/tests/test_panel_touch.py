"""Check the generated Tab5 bus transactions and execute the actual slot."""

import unittest
from struct import iter_unpack, unpack_from

from tools import panel_touch as panel
from tools.host.reference import run
from tools.program_table import body


class TouchTest(unittest.TestCase):
    def setUp(self):
        self.cells = [0, -1, 1] + [77] * 21
        self.regs = {}
        self.chip = {r: 0xA5 for r in (3, 5, 7, 11, 13)}
        self.events = []
        self.words = {}

    def execute(self, ops, sample=None):
        # Model FIFO side effects and compare command words against hw_ver1.
        tx, rx = [], []
        for op, addr, mask, value in ops:
            if op == 3:
                self.events.append(value)
                continue
            if op == 2:
                if addr == panel.RAW and len(rx) > panel.CHUNK:
                    self.assertEqual(self.regs[panel.FIFO] & 31, panel.CHUNK)
                    self.assertEqual(value, 1)
                    self.regs[panel.RAW] = 1
                elif addr == panel.RAW:
                    self.regs[panel.RAW] = 128
                    self.regs[panel.STATUS] = len(rx) << 8
                self.assertEqual(self.regs[addr] & mask, value)
                continue
            if op == 4:
                data = rx.pop(0) if addr == 0x500C401C else self.regs[addr]
                if value >= panel.REPORT:
                    self.words[value] = data & mask
                else:
                    self.cells[value] = data & mask
                continue
            self.assertIn(op, (1, 5))
            if op == 5:
                value = self.cells[value]
            if addr == 0x500C401C:
                self.assertEqual(mask, 0xFFFFFFFF)
                tx.append(value)
                continue
            self.regs[addr] = (self.regs.get(addr, 0) & ~mask) | (value & mask)
            if addr != 0x500C4004 or not value & 32:
                continue
            self.assertFalse(rx)
            if tx[0] == 0x86:
                _, reg, data = tx
                if self.regs[0x500C405C] == 0x902:
                    self.assertEqual(data, 0x87)
                    rx = [self.chip[reg]]
                else:
                    self.assertEqual(data & ~0x30, self.chip[reg] & ~0x30)
                    self.chip[reg] = data
                    self.events.append((reg, data & 0x30))
            else:
                self.assertEqual(tx, [0xAA, 0, tx[2], 0xAB])
                if sample is None:
                    rx = [{0: 1, 9: 10}[tx[2]]]
                else:
                    rx = {16: sample[:1], 20: sample[1:]}[tx[2]].copy()
            expected = [0x3000, 0x900 | (len(tx) - bool(rx))]
            if rx:
                expected.extend([0x3000, 0x901])
                if len(rx) > 1:
                    expected.append(0x1800 | (len(rx) - 1))
                expected.append(0x1C01)
            expected.append(0x1000)
            self.assertEqual(
                [self.regs[0x500C4058 + i * 4] for i in range(len(expected))], expected
            )
            self.regs[0x500C4020] = 0x80
            self.regs[0x500C4008] = len(rx) << 8
            tx.clear()
        self.assertFalse(rx or tx)

    def test_reset_and_light(self):
        for seed in (0, 0xFF, 0xA5, 0x5A):
            self.chip = dict.fromkeys(self.chip, seed)
            self.events.clear()
            self.execute(panel.init())
            self.assertEqual(
                self.events,
                [
                    (5, 0),
                    (3, 48),
                    (7, 0),
                    20000,
                    (13, seed & 32 | 16),
                    (11, seed & 32 | 16),
                    (3, 32),
                    (7, 16),
                    (5, 32),
                    100000,
                    500000,
                ],
            )
            self.assertEqual(self.cells[21], 1)
            self.assertEqual(self.regs[0x500E0268], 0xA0)
            self.assertEqual(self.regs[0x500E026C], 0x9F)
            self.assertEqual(self.regs[0x500E05D4], 69)
            self.assertEqual(self.regs[0x500E05D8], 68)
            self.assertEqual(self.regs[0x500E000C], 1 << 22)
        self.assertEqual(panel.backlight(), [(1, 0x500E0008, 0xFFFFFFFF, 1 << 22)])

    def test_poll_rejects_errors_even_with_stop(self):
        for ops, lengths in (
            (panel.init(), [1, 0] * 8 + [1, 1]),
            (panel.status(), [1]),
        ):
            polls = [(a, m, v) for op, a, m, v in ops if op == 2]
            self.assertEqual(len(polls), 2 * len(lengths))
            for i, size in enumerate(lengths):
                addr, mask, value = polls[2 * i]
                self.assertEqual((addr, value), (0x500C4020, 128))
                for raw in (0, 0x480, 0x180, 0xA0, 0x2080, 0x4080):
                    self.assertNotEqual(raw & mask, value)
                self.assertEqual(polls[2 * i + 1], (0x500C4008, 0x3F10, size << 8))

    def test_full_read(self):
        ops = panel.contacts()
        polls = [(a, m, v) for op, a, m, v in ops if op == 2]
        self.assertEqual(
            polls,
            [(panel.RAW, panel.ERRORS | 1, 1)] * 4
            + [(panel.RAW, panel.ERRORS | 128, 128), (panel.STATUS, 0x3F10, 14 << 8)],
        )
        self.assertEqual(
            4,
            sum(
                1 for op, a, m, v in ops if op == 1 and a == panel.BUS + 0x24 and v == 1
            ),
        )
        self.execute(ops, [8] + list(range(70)))
        self.assertEqual(
            self.words,
            {panel.REPORT + i: (i & 0xBF if i % 7 == 0 else i) for i in range(70)},
        )

    def test_repeated_samples(self):
        slot = body(panel.decode())
        (count,) = unpack_from("<I", slot)
        code = list(iter_unpack("<HHH", slot[4 : 4 + 6 * count]))
        for flags, valid, x, y, pressed in (
            (8, 128, 0, 0, True),
            (0x7F, 128, 719, 1279, True),
            (8, 128, 720, 0, False),
            (8, 128, 0, 1280, False),
            (8, 128, 256, 512, True),
            (8, 192, 719, 1279, True),  # Ignore the reserved bit above X.
            (8, 0, 719, 1279, False),
            (0, 128, 1, 1, False),
            (0x88, 128, 1, 1, True),
            (0x80, 128, 1, 1, False),
            (8, 255, 255, 65535, False),
        ):
            for active in range(10):
                data = [0] * 70
                data[7 * active : 7 * active + 7] = [
                    valid | (x >> 8),
                    x & 255,
                    y >> 8,
                    y & 255,
                    1,
                    2,
                    3,
                ]
                self.execute(panel.status(), [flags])
                self.cells[18] = 0
                self.cells = run(code, self.cells)
                if flags & 8:
                    self.assertEqual(self.cells[3], -1)
                    self.execute(panel.contacts(), [flags] + data)
                    for i in range(10):
                        self.cells[18] = i + 1
                        self.cells[9:13] = [
                            self.words[panel.REPORT + 7 * i + j] for j in range(4)
                        ]
                        self.cells = run(code, self.cells)
                        if self.cells[3] >= 0:
                            break
                    self.assertEqual(i, active if pressed else 9)
                self.assertEqual(self.cells[3:6], [1, x, y] if pressed else [0] * 3)
                self.assertEqual(self.cells[:3], [0, -1, 1])
                self.assertEqual(self.cells[19:], [77] * 5)
