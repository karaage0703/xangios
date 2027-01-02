import unittest
from itertools import permutations
from struct import pack, pack_into, unpack

from test_panel_ui import INITIAL, decode

from tools import panel_apps, panel_ui, program_table
from tools.host.emulate import Loop
from tools.host.reference import run


class Catalogue(unittest.TestCase):
    def test_permutations(self):
        for order in permutations(panel_apps.ORDER):
            with self.subTest(order=order):
                touch = Loop("rv32i", program_table.body(panel_ui.input_slot(order)))
                for i, name in enumerate(order):
                    m = list(INITIAL)
                    m[4], m[19], m[20] = 1, 45, 54 + i * 31
                    m = list(unpack("<24i", touch.execute(pack("<24i", *m))))
                    self.assertEqual(
                        (m[18], m[3]), (panel_apps.ORDER.index(name) + 1, 0)
                    )
                    out = run(decode(name), m)
                    self.assertEqual(out[:3], INITIAL[:3])

    def test_invalid_catalogue(self):
        for order in (
            (),
            panel_apps.ORDER[:-1],
            ("lights",) * len(panel_apps.ORDER),
            ("bogus",) + panel_apps.ORDER[1:],
        ):
            with self.assertRaises(ValueError):
                panel_ui.input_slot(order)

    def test_invalid_page(self):
        for page in (
            b"",
            bytes(4096),
            bytes.fromhex("01000000000000000100").ljust(4096, b"1"),
        ):
            with self.assertRaises(ValueError):
                program_table.body(page)
        for a, b, target in ((24, 0, 2), (0, 24, 2), (0, 0, 1), (0, 0, 3)):
            with self.subTest(a=a, b=b, target=target), self.assertRaises(ValueError):
                # Invalid instruction even when an earlier jump would skip it.
                data = bytearray(4096)
                pack_into("<IHHHHHH", data, 0, 2, 0, 0, 2, a, b, target)
                program_table.body(data)
