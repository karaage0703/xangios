import unittest
from dataclasses import replace
from itertools import permutations
from pathlib import Path
from struct import pack, pack_into, unpack
from unittest.mock import patch

from test_panel_ui import INITIAL, decode

from tools import panel, panel_apps, panel_ui, program_table
from tools.host.emulate import Loop
from tools.host.reference import run


class Catalogue(unittest.TestCase):
    def test_permutations(self):
        default = panel.build(ram=True)
        self.assertEqual(default, panel.build(ram=True, order=panel_apps.ORDER))
        for order in permutations(panel_apps.ORDER):
            with self.subTest(order=order):
                image = panel.build(ram=True, order=order)
                # The board entry, device routines and application pages stay put.
                start = 32 + panel.PAGES - panel.BASE
                self.assertEqual(image[:start], default[:start])
                xsqt = panel.layout()
                for i, name in enumerate(panel.SLOTS):
                    relative, length = program_table.lookup(xsqt, i)
                    offset = start + relative
                    end = offset + length
                    page = image[offset:end]
                    if name == "samples/apps/panel_input":
                        touch = Loop("rv32i", page)
                    else:
                        self.assertEqual(page, default[offset:end])
                for i, name in enumerate(order):
                    m = list(INITIAL)
                    m[4], m[19], m[20] = 1, 45, 54 + i * 31
                    m = list(unpack("<24i", touch.execute(pack("<24i", *m))))
                    self.assertEqual(
                        (m[18], m[3]), (panel_apps.ORDER.index(name) + 1, 0)
                    )
                    action = panel.APPS[m[18]][0]
                    self.assertEqual(action, name)
                    out = run(decode(action), m)
                    self.assertEqual(out[:3], INITIAL[:3])

    def test_add_fourth_app(self):
        calc = (
            "samples/apps/calc",
            "samples/apps/calc_input",
            "samples/apps/calc_view",
        )
        read = Path.read_bytes

        def without_calc(path):
            if path.stem.startswith("calc"):
                raise FileNotFoundError(path)
            return read(path)

        with patch.object(Path, "read_bytes", without_calc):
            games = panel.build(ram=True, games_only=True)
        full = panel.build(ram=True)
        with self.assertRaisesRegex(ValueError, "each app"):
            panel.build(games_only=True, order=("rise", "calc", "lights"))
        # RV32I stays put; only the fourth route and XSQT bounds change.
        route = 32 + panel.ROUTES - panel.BASE + 4 * 16
        pages = 32 + panel.PAGES - panel.BASE
        bounds = 32 + panel.LAYOUT - panel.BASE
        self.assertEqual(games[32:route], full[32:route])
        self.assertEqual(games[route : route + 16], bytes(16))
        self.assertEqual(games[route + 16 : bounds], full[route + 16 : bounds])
        self.assertEqual(games[bounds + 8 : pages], full[bounds + 8 : pages])
        self.assertEqual(
            full[route : route + 16],
            pack("<3I4x", *(panel.SLOTS.index(name) for name in calc)),
        )
        data = (panel.DIR / "panel_data.bin").read_bytes()
        for image, count in ((games, 9), (full, 12)):
            end, n = unpack("<2I", image[bounds : bounds + 8])
            self.assertEqual(n, count)
            end = 32 + end - panel.BASE
            xsqt = image[pages:end]
            for i, name in enumerate(panel.SLOTS[:count]):
                offset, size = program_table.lookup(xsqt, i)
                if name != "samples/apps/panel_input":
                    page = (panel.ROOT / f"{name}.bin").read_bytes()
                    self.assertEqual(
                        xsqt[offset : offset + size], program_table.body(page)
                    )
            self.assertEqual(image[end : end + len(data)], data)

    def test_reject_stale_routes_and_offsets(self):
        for address in (panel.ROUTES + 16, panel.ROUTES + 64, panel.LAYOUT + 4):
            entry = bytearray((panel.DIR / "panel_entry.bin").read_bytes())
            entry[address - panel.BASE] ^= 4
            for games_only in (False, True):
                with self.assertRaisesRegex(ValueError, "regenerate"):
                    panel.assemble(bytes(entry), ram=True, games_only=games_only)

    def test_invalid_catalogue(self):
        apps = panel_apps.APPS
        for order in (
            (),
            panel_apps.ORDER[:-1],
            ("lights",) * len(apps),
            ("bogus",) + panel_apps.ORDER[1:],
        ):
            with self.assertRaises(ValueError):
                panel_ui.input_slot(order)
        for bad in (
            {"name": apps[1].name},
            {"name": "panel_input"},
            {"name": "../samples/apps/lines"},
            {"name": "unavailable"},
            {"version": 2},
            {"requires": ("camera",)},
            {"touch": "panel_view"},
            {"view": "lines"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                panel_apps.routes((replace(apps[0], **bad), *apps[1:]), panel.SLOTS)

    def test_invalid_page(self):
        for page in (
            b"",
            bytes(4096),
            bytes.fromhex("01000000000000000100").ljust(4096, b"1"),
        ):
            with self.assertRaises(ValueError):
                panel_apps.check_page(page)
        for a, b, target in ((24, 0, 2), (0, 24, 2), (0, 0, 1), (0, 0, 3)):
            with self.subTest(a=a, b=b, target=target), self.assertRaises(ValueError):
                # Invalid instruction even when an earlier jump would skip it.
                data = bytearray(4096)
                pack_into("<IHHHHHH", data, 0, 2, 0, 0, 2, a, b, target)
                panel_apps.check_page(data)
