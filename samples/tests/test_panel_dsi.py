"""Decode Tab5 MMIO and DW_GDMA data independently of the generator."""

import unittest
from hashlib import sha256
from struct import pack_into, unpack_from

from tools import panel_dsi as dsi


class PanelDSI(unittest.TestCase):
    def test_two_frames(self):
        self.assertEqual((dsi.FB, dsi.LLI), (0x4FF40000, 0x4FF28000))
        data = bytearray(dsi.descriptors(dsi.FB, dsi.LLI))
        self.assertEqual(len(data), 81920)
        for frame in range(2):
            address = 0x4FF28001
            for y in range(1280):
                self.assertEqual(address, 0x4FF28001 + 64 * y)
                offset = (address & ~63) - dsi.LLI
                src, dst, count, address, low, high = unpack_from(
                    "<QQQQII", data, offset
                )
                self.assertEqual(src, 0x4FF40000 + (y // 8) * 1440)
                self.assertEqual((dst, count, low), (0x50105000, 179, 0x1E1B41))
                self.assertEqual(high, 0xC0108840 if y == 1279 else 0x80108840)
                self.assertEqual(data[offset + 40 : offset + 64], bytes(24))
                data[offset + 39] &= 0x7F  # model DMA consuming VALID
            self.assertEqual(address, 1)
            if frame == 0:
                for i in range(dsi.LLI_COUNT):
                    value = dsi.LLI_CTL_HI
                    if i == dsi.LLI_COUNT - 1:
                        value |= dsi.LLI_LAST_MASK
                    pack_into(
                        "<I", data, i * dsi.LLI_STRIDE + dsi.LLI_VALID_OFFSET, value
                    )

    def test_addresses(self):
        blob = dsi.descriptors(0x4FF50000, 0x4FF10000)
        self.assertEqual(unpack_from("<I", blob, 512)[0], 0x4FF505A0)
        self.assertEqual(unpack_from("<I", blob, 24)[0], 0x4FF10041)
        for fb, lli in (
            (dsi.FB + 1, dsi.LLI),
            (dsi.FB, dsi.LLI + 8),
            (dsi.FB, dsi.FB),
            (0x4FF90000, dsi.LLI),
            (dsi.FB, 0x8FF28000),
        ):
            with self.assertRaises(ValueError):
                dsi.descriptors(fb, lli)

    def test_packets(self):
        ops = dsi.init()
        payload = bytearray()
        packets = []
        for i, (op, address, mask, word) in enumerate(ops):
            if address not in (0x500A006C, 0x500A0070):
                continue
            self.assertEqual((op, mask), (1, 0xFFFFFFFF))
            if address == 0x500A0070:
                self.assertEqual(ops[i - 1], (2, 0x500A0074, 8, 0))
                payload.extend(word.to_bytes(4, "little"))
                continue
            self.assertEqual(ops[i - 1], (2, 0x500A0074, 2, 0))
            self.assertEqual(ops[i + 1], (2, 0x500A0074, 5, 5))
            if word & 255 == 0x39:
                size = word >> 8
                self.assertEqual(len(payload), (size + 3) & ~3)
                self.assertFalse(any(payload[size:]))
                packets.append(bytes(payload[:size]))
                payload.clear()
            else:
                self.assertFalse(payload)
                size = {5: 1, 21: 2}[word & 255]
                packets.append((word >> 8).to_bytes(size, "little"))
            if packets[-1][0] in (1, 17, 41):
                self.assertEqual(
                    ops[i + 2],
                    (3, 0, 0, {1: 120000, 17: 80000, 41: 800000}[packets[-1][0]]),
                )
        self.assertFalse(payload)
        self.assertEqual(len(packets), 33)
        self.assertEqual(packets[-2:], [b"\x20", b"\x36\0"])
        # Length-prefixed explicit BSP bytes, excluding the software reset.
        content = b"".join(bytes([len(p)]) + p for p in packets[1:-2])
        self.assertEqual(
            sha256(content).hexdigest(),
            "8e0a3de544f769524bf0292ea549324869597e9b85b05bcc0978e9b33500e338",
        )

    def test_sequence(self):
        ops = dsi.init()
        registers = {}
        for op, addr, mask, value in ops:
            if op == 5:
                self.assertEqual((addr, mask, value), (0x501151C4, 0xF7800000, 20))
                op, value = 1, 0x97000000  # zero-trim fixture
            self.assertIn(op, (1, 2, 3))
            self.assertTrue(0 <= value <= 0xFFFFFFFF)
            if op == 3:
                self.assertEqual((addr, mask), (0, 0))
                continue
            self.assertEqual(addr % 4, 0)
            self.assertEqual(value & ~mask, 0)
            self.assertTrue(0 < mask <= 0xFFFFFFFF)
            if op == 1:
                registers[addr] = (registers.get(addr, 0) & ~mask) | value
        self.assertEqual(registers[0x501151C4], 0x97000000)
        self.assertEqual(registers[0x500E603C], 0x2A3)
        self.assertEqual(
            [v for op, a, _, v in ops if a == 0x500A00B8],
            [0x10044, 52, 0x10019, 48, 0x10017, 0, 0x10018, 15, 0x10018, 129],
        )
        self.assertEqual(
            [registers[a] for a in range(0x500A0048, 0x500A0064, 4)],
            [3, 60, 1203, 20, 24, 200, 1280],
        )
        self.assertEqual(registers[0x500A0830], (1280 << 16) | 1524)
        self.assertEqual(registers[0x500A0838], (720 << 16) | 802)
        self.assertEqual(registers[0x500A0868], 0x800000B4)
        self.assertEqual(registers[0x500A0888], 0x80)
        self.assertEqual(registers[0x50081124], 0x0A020001)
        status, done, restart = dsi.rearm()
        self.assertEqual((status, done), (0x50081188, 2))
        self.assertEqual(
            restart,
            [
                (2, 0x50081018, 1, 0),
                (1, 0x50081198, 0xFFFFFFFF, 2),
                (1, 0x50081128, 0xFFFFFFFF, 0x4FF28001),
                (1, 0x50081018, 0xFFFFFFFF, 0x101),
            ],
        )
        self.assertEqual(ops[-8:-4], restart)
        self.assertEqual(
            [(a, v) for _, a, _, v in ops[-4:]],
            [(0x500A0034, 0), (0x500A0094, 3), (0x500A0840, 11521), (0x500A0844, 1)],
        )
        self.assertLess(
            ops.index((2, 0x500A00B0, 0x94, 0x94)),
            next(i for i, row in enumerate(ops) if row[1] == 0x500A0070),
        )
