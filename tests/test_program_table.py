import unittest
from struct import iter_unpack, pack

from tools import program_table as table
from tools.host import reference


def program(*instructions):
    return pack("<I", len(instructions)) + b"".join(
        pack("<HHH", *op) for op in instructions
    )


def replace(image, offset, fmt, *values):
    field = pack("<" + fmt, *values)
    return image[:offset] + field + image[offset + len(field) :]


class ProgramTable(unittest.TestCase):
    def test_boundaries(self):
        cells = [1] + [0] * 23
        for n in (682, 683, 65535):
            with self.subTest(n=n):
                body = program(*((0, 23, pc + 1) for pc in range(n)))
                image = table.build([body])
                self.assertEqual(table.lookup(image, 0), (20, 4 + 6 * n))
                self.assertEqual(table.run(image, 0, cells), cells[:23] + [-n])
                if n == 682:
                    self.assertEqual(table.from_slot(body), body)
                    self.assertEqual(
                        table.run(image, 0, cells),
                        reference.run(list(iter_unpack("<HHH", body[4:])), cells),
                    )
                else:
                    with self.assertRaises(ValueError):
                        table.from_slot(body[:4096])

    def test_legacy(self):
        body = program((0, 0, 1))
        slot = body.ljust(4096, b"\0")
        self.assertEqual(table.from_slot(slot), body)
        for bad in (slot[:-1], slot + b"\0", bytes(4096), slot[:-1] + b"x"):
            with self.assertRaises(ValueError):
                table.from_slot(bad)
        self.reject(slot)
        with self.assertRaises(ValueError):
            table.build([])

    def reject(self, image, index=0, **options):
        cells = list(range(24))
        with self.assertRaises(ValueError):
            table.run(image, index, cells, **options)
        self.assertEqual(cells, list(range(24)))

    def test_ranges(self):
        body = program((1, 2, 1))
        image = table.build([body, body])
        self.assertEqual(table.lookup(image, 0), (28, 10))
        self.assertEqual(table.lookup(image, 1), (40, 10))
        self.assertEqual(table.run(image, 1, [0] * 24, capacity=52), [0] * 24)
        self.reject(image, capacity=51)
        self.reject(bytearray(image))
        for index in (-1, 2, True):
            self.reject(image, index)
        for cut in range(len(image)):
            with self.subTest(cut=cut):
                self.reject(image[:cut])
        self.reject(image + bytes(4))
        for offset, values in (
            (0, [0]),
            (4, [0, 2]),
            (8, [0, 1, 3, 0xFFFFFFFF]),
            (12, [0, 24, 29, 0xFFFFFFFC]),
            (16, [0, 3, 9, 11, 12, 0xFFFFFFFF]),
            (20, [28, 32, 39, 44, 52, 0xFFFFFFFC]),
            (24, [13, 0xFFFFFFFF]),
            (28, [0, 2, 65536, 0x80000001, 0xFFFFFFFF]),
        ):
            for value in values:
                with self.subTest(offset=offset, value=value):
                    self.reject(replace(image, offset, "I", value))
        for offset in (38, 51):
            self.reject(replace(image, offset, "B", 1))
        self.reject(replace(image, 44, "H", 24))  # unselected program

    def test_forward_only(self):
        image = table.build([program((0, 1, 2), (0, 2, 2))])
        for value in (-1, 0, 1):
            cells = [1, value + 1, 3] + [0] * 21
            self.assertEqual(
                table.run(image, 0, cells)[1:3], [value, 3 - int(value > 0)]
            )
        for op in ((24, 0, 2), (0, 24, 2), (0, 0, 0), (0, 0, 1), (0, 0, 3)):
            self.reject(replace(image, 30, "HHH", *op))  # skipped last instruction

    def test_atomic_failure(self):
        image = table.build([program((0, 1, 1), (0, 2, 2))])
        for cells in (
            [0] * 23,
            [0] * 25,
            [True] * 24,
            [2**31] * 24,
            [-(2**31) - 1] * 24,
        ):
            with self.assertRaises(ValueError):
                table.run(image, 0, cells)
        for a, b in ((1, -(2**31)), (-1, 2**31 - 1)):
            cells = [a, 5, b] + [0] * 21
            before = cells.copy()
            with self.assertRaises(OverflowError):
                table.run(image, 0, cells)
            self.assertEqual(cells, before)
