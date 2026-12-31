import platform
import sys
import unittest
from struct import pack
from unittest.mock import patch

from tools.host.native import Native


def program(*instructions):
    return pack("<I", len(instructions)) + b"".join(
        pack("<HHH", *row) for row in instructions
    )


class ValidationTests(unittest.TestCase):
    @patch("tools.host.native._load")
    def test_unsupported_before_loading(self, load):
        for system, cpu, order, width in (
            ("linux", "x86_64", "little", 8),
            ("darwin", "x86_64", "little", 8),
            ("win32", "arm64", "little", 8),
            ("linux", "aarch64", "big", 8),
            ("darwin", "arm64", "little", 4),
        ):
            with (
                self.subTest(system=system, cpu=cpu, order=order, width=width),
                patch("sys.platform", system),
                patch("platform.machine", return_value=cpu),
                patch("sys.byteorder", order),
                patch("ctypes.sizeof", return_value=width),
                self.assertRaises(NotImplementedError),
            ):
                Native(program((0, 0, 1)))
        load.assert_not_called()


@unittest.skipUnless(
    (sys.platform, platform.machine()) in (("linux", "aarch64"), ("darwin", "arm64"))
    and sys.byteorder == "little"
    and sys.maxsize > 2**32,
    "requires little-endian Linux aarch64 or Darwin arm64 (64-bit)",
)
class NativeTests(unittest.TestCase):
    def test_invalid_program_before_loading(self):
        raw = program((0, 0, 1))
        cases = [
            b"",
            bytes(4),
            pack("<I", 65536),
            raw[:-1],
            raw + b"\0",
            raw.ljust(4095, b"\0") + b"x",
            bytearray(raw),
            program((24, 0, 1)),
            program((0, 24, 1)),
            program((0, 0, 0)),
            program((0, 0, 2)),
            program((0, 0, 2), (0, 24, 2)),  # unreachable invalid instruction
        ]
        with patch("tools.host.native._load") as load:
            for index, data in enumerate(cases):
                with self.subTest(index=index), self.assertRaises(ValueError):
                    Native(data)
            load.assert_not_called()

    def test_cells_checked_before_call(self):
        with patch("tools.host.native._load") as load:
            runner = Native(program((0, 0, 1)))
            for cells in (b"", bytes(95), bytes(97), bytearray(96)):
                with self.assertRaises(ValueError):
                    runner.execute(cells)
            load.return_value.assert_not_called()

    def test_short_and_legacy_branch(self):
        raw = program((0, 23, 2), (1, 23, 2))
        for data in (raw, raw.ljust(4096, b"\0")):
            runner = Native(data)
            for value, result in [(1, -1), (2, 0), (3, 5)]:
                cells = pack("<24i", 2, -4, *range(2, 23), value)
                actual = runner.execute(cells)
                self.assertIs(type(actual), bytes)
                self.assertEqual(actual, cells[:-4] + pack("<i", result))

    def test_beyond_legacy_limit(self):
        data = program(*((0, 1, pc + 1) for pc in range(683)))
        cells = pack("<i", -1) + bytes(92)
        actual = Native(data).execute(cells)
        self.assertEqual(actual, pack("<ii", -1, 683) + bytes(88))

    def test_overflow_discards_partial_writes(self):
        runner = Native(program((0, 1, 1), (2, 3, 2)))
        for a, b in [(1, -(2**31)), (-1, 2**31 - 1)]:
            cells = pack("<4i", 1, 8, a, b) + bytes(80)
            with self.assertRaisesRegex(ValueError, "slot rejected"):
                runner.execute(cells)
            self.assertEqual(cells, pack("<4i", 1, 8, a, b) + bytes(80))
            good = pack("<4i", 1, 8, 0, b) + bytes(80)
            self.assertEqual(runner.execute(good), pack("<4i", 1, 7, 0, b) + bytes(80))
