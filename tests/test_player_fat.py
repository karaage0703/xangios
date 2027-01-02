"""Host-only tests. Set IDF_PATH for the FatFs build and readback tests."""

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from tools.host.player import pack_fat


def package(pages=1):
    # The packer checks the XAZ4 envelope. The WASM loader checks the app.
    page = zlib.compress(bytes(65536), level=0)
    first = 24 + 4 * pages
    return (
        struct.pack("<4s4I", b"XAZ4", pages * 65536, 1280, 720, 28)
        + b"".join(struct.pack("<I", first + i * len(page)) for i in range(pages + 1))
        + page * pages
    )


class PlayerFat(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.apps = self.root / "apps"
        self.apps.mkdir()
        self.output = self.root / "apps.fat"
        self.app = self.apps / "Demo.bin"
        self.data = package()

    def reject(self, pattern):
        self.output.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, pattern):
            pack_fat.pack(self.apps, self.output)
        self.assertEqual(self.output.read_bytes(), b"previous")

    def test_names(self):
        for name in (
            "CON.bin",
            "PrN.bin",
            "aux.BIN",
            "nul.bin",
            "CoM0.bin",
            "LPT9.bin",
            "a" * 33 + ".bin",
            "_x.bin",
            "-1.bin",
            "日本.bin",
            "A.B.bin",
            "x.bin\n",
            "x.txt",
            ".bin",
        ):
            with self.subTest(name=name):
                path = self.apps / name
                path.write_bytes(self.data)
                self.reject("invalid app name")
                path.unlink()
        self.app.write_bytes(self.data)
        other = self.apps / "DEMO.BIN"
        if not other.exists():
            other.write_bytes(self.data)
            self.reject("ambiguous")

    def test_links_and_directories(self):
        source = self.root / "source"
        source.write_bytes(self.data)
        self.app.symlink_to(source)
        self.reject("without links")
        self.app.unlink()
        os.link(source, self.app)
        self.reject("without links")
        self.app.unlink()
        self.app.mkdir()
        self.reject("regular file")
        link = self.root / "link"
        link.symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "without links"):
            pack_fat.pack(link / "apps", self.output)

    def test_output(self):
        self.app.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "outside"):
            pack_fat.pack(self.apps, self.app)
        self.output.symlink_to(self.app)
        with self.assertRaisesRegex(ValueError, "without links"):
            pack_fat.pack(self.apps, self.output)
        self.assertEqual(self.app.read_bytes(), self.data)

    def test_empty_bad_and_oversize(self):
        self.reject("empty")
        for data in (
            b"",
            b"XAZ4",
            b"XAZ3" + self.data[4:],
            self.data[:-1],
            self.data[:20] + bytes(4) + self.data[24:],
        ):
            self.app.write_bytes(data)
            self.reject("invalid XAZ4")
        with self.app.open("wb") as stream:
            stream.truncate(pack_fat.LIMIT + 1)
        self.reject("too large")
        self.app.write_bytes(package(104))
        (self.apps / "Other.bin").write_bytes(self.app.read_bytes())
        self.reject("too large")

    @unittest.skipUnless(os.getenv("IDF_PATH"), "needs ESP-IDF FatFs")
    def test_roundtrip(self):
        self.app.write_bytes(self.data)
        pack_fat.pack(self.apps, self.output)
        small = self.output.stat().st_size
        for name in (
            "A.BIN",
            "abc.bin",
            "0-Mixed_1.BiN",
            "A" * 32 + ".bin",
            "LongNameOne.bin",
            "LongNameTwo.bin",
        ):
            (self.apps / name).write_bytes(package(2))
        pack_fat.pack(self.apps, self.output)
        image = self.output.read_bytes()
        self.assertGreater(len(image), small)
        self.assertLessEqual(len(image), pack_fat.LIMIT)
        self.assertEqual(len(image) % 4096, 0)
        self.assertEqual(image[510:512], b"\x55\xaa")
        reserved, copies, entries, sectors = struct.unpack_from("<HBHH", image, 14)
        fat_size = struct.unpack_from("<H", image, 22)[0]
        clusters = (sectors - reserved - copies * fat_size - entries // 16) // image[13]
        self.assertTrue(0 < clusters < 4085)
        self.assertEqual(struct.unpack_from("<H", image, 11)[0], 512)
        self.assertEqual(sectors * 512, len(image))
        self.assertIn("0-Mixed_1.BiN".encode("utf-16le")[:10], image)
        if shutil.which("fsck.fat"):
            subprocess.run(
                ["fsck.fat", "-n", self.output], check=True, capture_output=True
            )

    @unittest.skipUnless(os.getenv("IDF_PATH"), "needs ESP-IDF FatFs")
    def test_capacity_includes_metadata(self):
        large = package(207)
        self.app.write_bytes(large)
        free = (pack_fat.LIMIT - len(large)) // 4096 - 5
        payload = zlib.compress(bytes(28))
        for i in range(free):
            (self.apps / f"A{i}.bin").write_bytes(
                struct.pack("<4s6I", b"XAZ4", 28, 720, 1280, 28, 28, 28 + len(payload))
                + payload
            )
        pack_fat.pack(self.apps, self.output)
        self.assertEqual(self.output.stat().st_size, pack_fat.LIMIT)
        (self.apps / "Extra.bin").write_bytes((self.apps / "A0.bin").read_bytes())
        self.reject("cannot pack")

    @unittest.skipUnless(os.getenv("IDF_PATH"), "needs ESP-IDF FatFs")
    def test_root_capacity(self):
        for i in range(57):  # 3 LFN entries plus a short entry per name
            (self.apps / f"{i:032}.bin").write_bytes(self.data)
        self.reject("cannot pack")
