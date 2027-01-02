"""Exercise the USB replacement path without opening a serial port."""

import csv
import hashlib
import struct
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from tools.host.player import tab5_usb as usb


def digest(data):
    return hashlib.md5(data, usedforsecurity=False).digest()


def partition_table():
    path = Path(__file__).resolve().parents[1] / "tools/tab5/player/partitions.csv"
    entries = bytearray()
    subtype = {"nvs": 2, "phy": 1, "factory": 0, "fat": 0x81}
    for row in csv.reader(path.read_text().splitlines()):
        if not row or row[0].startswith("#"):
            continue
        name, kind, sub, start, size, flags = row
        entries += struct.pack(
            "<HBBII16sI", 0x50AA, {"data": 1, "app": 0}[kind], subtype[sub],
            int(start, 0), int(size, 0), name.encode(), {"": 0, "readonly": 2}[flags],
        )
    return (entries + b"\xeb\xeb" + b"\xff" * 14 + digest(entries)).ljust(0xC00, b"\xff")


class TestTab5USB(unittest.TestCase):
    def setUp(self):
        self.tool = MagicMock()
        self.chip = self.tool.detect_chip.return_value.__enter__.return_value
        self.chip.CHIP_NAME = "ESP32-P4"
        self.chip.secure_download_mode = False
        self.chip.get_secure_boot_enabled.return_value = False
        self.chip.get_flash_encryption_enabled.return_value = False
        self.tool.detect_flash_size.return_value = "16MB"
        self.stub = self.chip.run_stub.return_value
        self.table = partition_table()
        self.stub.read_flash.return_value = self.table
        image = bytearray(4096)
        struct.pack_into("<H", image, 11, 512)
        image[16] = 2
        image[19] = 8
        image[510:512] = b"\x55\xaa"
        self.image = bytes(image)
        self.stub.flash_md5sum.return_value = digest(self.image).hex()

    def test_only_the_apps_partition_is_written(self):
        usb.replace(self.tool, "test", self.image)
        self.tool.detect_chip.assert_called_once_with(port="test")
        self.stub.read_flash.assert_called_once_with(0x8000, 0xC00)
        self.tool.write_flash.assert_called_once()
        stub, args = self.tool.write_flash.call_args.args
        self.assertIs(stub, self.stub)
        self.assertFalse(args.force or args.erase_all)
        ((at, stream),) = args.addr_filename
        self.assertEqual((at, stream.getvalue()), (0x210000, self.image))
        self.stub.flash_md5sum.assert_called_once_with(at, len(self.image))
        self.chip.hard_reset.assert_called_once()

    def test_reject_invalid_volume_before_connecting(self):
        for data in (b"", self.image[:-1], bytes(4096), self.image * (usb.CAPACITY // 4096 + 1)):
            with self.assertRaises(ValueError):
                usb.replace(self.tool, "test", data)
        self.tool.detect_chip.assert_not_called()

    def test_refuse_wrong_or_protected_target(self):
        for option in ("get_secure_boot_enabled", "get_flash_encryption_enabled"):
            check = getattr(self.chip, option)
            check.return_value = True
            with self.assertRaises(ValueError):
                usb.replace(self.tool, "test", self.image)
            check.return_value = False
        self.tool.detect_flash_size.return_value = "8MB"
        with self.assertRaises(ValueError):
            usb.replace(self.tool, "test", self.image)
        self.chip.CHIP_NAME = "ESP32-S3"
        with self.assertRaises(ValueError):
            usb.replace(self.tool, "test", self.image)
        self.tool.write_flash.assert_not_called()

    def test_refuse_legacy_overlapping_and_corrupt_tables(self):
        for offset in (0x48, 0x60, 0x64, 0x68, 0x7C, 0x91, 0xB0):
            other = self.table.copy()
            other[offset] ^= 1
            if offset < 128:
                other[144:160] = digest(other[:128])
            self.stub.read_flash.return_value = other
            with self.assertRaises(ValueError):
                usb.replace(self.tool, "test", self.image)
        self.tool.write_flash.assert_not_called()

    def test_verification_failure_is_reported(self):
        self.stub.flash_md5sum.return_value = "0" * 32
        with self.assertRaises(OSError):
            usb.replace(self.tool, "test", self.image)
        self.chip.hard_reset.assert_called_once()
