import unittest
from struct import iter_unpack, pack, unpack_from

from tools import panel
from tools import program_table as table
from tools.host import reference


class SampleTable(unittest.TestCase):
    def test_panel(self):
        slots = [(panel.ROOT / f"{name}.bin").read_bytes() for name in panel.SLOTS]
        bodies = [table.body(slot) for slot in slots]
        image = table.build(bodies)
        # The program set grows as the menu gains apps. Check the layout
        # independently of the measurements for a particular release.
        size = 12 + 8 * len(slots) + sum((len(b) + 3) & ~3 for b in bodies)
        self.assertEqual(len(image), size)
        self.assertLess(size, sum(map(len, slots)))
        self.assertEqual(image[:12], pack("<4sII", b"XSQT", 1, len(slots)))
        for index, slot in enumerate(slots):
            with self.subTest(name=panel.SLOTS[index]):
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
