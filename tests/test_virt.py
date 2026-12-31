"""Boot the standard image through QEMU virt and verify its failure indicator."""

import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools import program_table

ROOT = Path(__file__).resolve().parents[1]


class VirtBoot(unittest.TestCase):
    def boot(self, image):
        return subprocess.check_output(
            [
                "qemu-system-aarch64",
                "-M",
                "virt",
                "-cpu",
                "cortex-a53",
                "-nodefaults",
                "-display",
                "none",
                "-serial",
                "stdio",
                "-monitor",
                "none",
                "-nic",
                "none",
                "-kernel",
                image,
            ],
            stdin=subprocess.DEVNULL,
            timeout=10,
        )

    def test_self_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "boot.elf"
            subprocess.run(["sh", "tools/build-virt.sh", image], cwd=ROOT, check=True)
            data = image.read_bytes()
            self.assertEqual(self.boot(image), b"")
            start = data.index(b"XSQT" + struct.pack("<II", 1, 1))
            table = data[start : start + 60]
            self.assertEqual(program_table.lookup(table, 0), (20, 40))
            self.assertEqual(
                program_table.run(table, 0, [3, 5, 1] + [0] * 21),
                [4, -1, 0] + [0] * 21,
            )
            # A missing self-check would also look silent. Detect malformed
            # tables and valid programs that compute the wrong result.
            for offset, value in ((0, 0), (24, 24), (54, 0)):
                with self.subTest(offset=offset):
                    bad = bytearray(data)
                    bad[start + offset] = value
                    image.write_bytes(bad)
                    self.assertEqual(self.boot(image), b"!")
