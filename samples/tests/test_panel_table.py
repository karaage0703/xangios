import json
import unittest
from pathlib import Path
from struct import iter_unpack, pack, unpack_from

from tools import panel_apps
from tools import program_table as table
from tools.host import reference


class SampleTable(unittest.TestCase):
    def test_panel(self):
        root = Path(__file__).resolve().parents[2]
        manifest = root / "tools/host/shell/samples/programs.json"
        names = json.loads(manifest.read_text())["t_dispatch"]["slots"]
        self.assertEqual(
            names,
            [f"apps/{name}.bin" for name in panel_apps.ORDER[:3]]
            + [
                "apps/panel_input.bin",
                "apps/panel_view.bin",
                "apps/calc.bin",
                "apps/calc_input.bin",
                "apps/calc_view.bin",
            ],
        )
        slots = [(root / "samples" / name).read_bytes() for name in names]
        bodies = [table.body(slot) for slot in slots]
        image = table.build(bodies)
        # The program set grows as the menu gains apps. Check the layout
        # independently of the measurements for a particular release.
        size = 12 + 8 * len(slots) + sum((len(b) + 3) & ~3 for b in bodies)
        self.assertEqual(len(image), size)
        self.assertLess(size, sum(map(len, slots)))
        self.assertEqual(image[:12], pack("<4sII", b"XSQT", 1, len(slots)))
        for index, slot in enumerate(slots):
            with self.subTest(name=names[index]):
                (n,) = unpack_from("<I", slot)
                code = list(iter_unpack("<HHH", slot[4 : 4 + 6 * n]))
                start, size = table.lookup(image, index)
                self.assertEqual(start % 4, 0)
                self.assertEqual(size, 4 + 6 * n)
                self.assertEqual(image[start : start + size], slot[:size])
                for cells in (
                    [0] * 24,
                    [0, -1, 1] + [0] * 21,
                    list(range(24)),
                ):
                    before = cells.copy()
                    expected = reference.run(code, cells)
                    self.assertEqual(table.run(image, index, cells), expected)
                    self.assertEqual(cells, before)
