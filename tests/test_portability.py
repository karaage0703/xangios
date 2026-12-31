"""Compare the shipped bytes on two CPU emulators and a directly booted QEMU virt."""

import unittest
from pathlib import Path
from struct import Struct, pack

from tools.host.emulate import Loop
from tools.host.probe import page
from tools.host.qemu import PAGE, boot

ROOT = Path(__file__).resolve().parents[1]
ARCH = ROOT / "adapters" / "arch"
CELLS = Struct("<24i")
CPUS = ("arm64", "rv32i")


class Portability(unittest.TestCase):
    def test_binary_boundary(self):
        self.assertEqual(PAGE, page())
        rv = ARCH / "rv32i/loop.bin"
        text = rv.with_suffix(".hex").read_text().splitlines()
        self.assertEqual(
            rv.read_bytes(), bytes.fromhex("".join(row.split("#")[0] for row in text))
        )

    def test_subtraction_on_both_cpus_and_qemu(self):
        slot = pack("<IHHH", 1, 0, 1, 1).ljust(4096, b"\0")
        cells = CELLS.pack(2, 5, *range(2, 24))
        expected = CELLS.pack(2, 3, *range(2, 24))
        for cpu in CPUS:
            self.assertEqual(Loop(cpu, slot).execute(cells), expected)
        self.assertEqual(boot(slot, cells), expected)

    def test_rejects_invalid_slots(self):
        cells = CELLS.pack(-1, 2**31 - 1, *([0] * 22))
        # Last case subtracts -1 from INT_MAX. No failed operation may return cells.
        for n, a, b, t in [
            (0, 0, 0, 0),
            (683, 0, 0, 1),
            (1, 24, 0, 1),
            (1, 0, 24, 1),
            (1, 0, 0, 0),
            (1, 0, 0, 2),
            (1, 0, 1, 1),
        ]:
            slot = pack("<IHHH", n, a, b, t).ljust(4096, b"\0")
            with self.subTest(slot=(n, a, b, t)):
                for cpu in CPUS:
                    with self.assertRaises(ValueError):
                        Loop(cpu, slot).execute(cells)
                self.assertEqual(boot(slot, cells), b"")
