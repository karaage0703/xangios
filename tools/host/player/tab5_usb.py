# /// script
# requires-python = ">=3.11"
# dependencies = ["esptool==4.11.0"]
# ///
"""Replace just the Tab5 app library over the ESP32-P4 USB download port."""

import argparse
from hashlib import md5
from io import BytesIO
from pathlib import Path
from struct import pack, unpack_from
from types import SimpleNamespace

OFFSET = 0x210000
CAPACITY = 13 * 1024 * 1024
SECTOR = 4096


def check_table(table):
    # Check all entries, including the end marker. Never guess a free address on
    # an older player or another P4 board. ESP-IDF seals this table with MD5.
    entries = b"".join(
        pack("<HBBII16sI", 0x50AA, *entry)
        for entry in (
            (1, 2, 0x9000, 0x6000, b"nvs", 0),
            (1, 1, 0xF000, 0x1000, b"phy_init", 0),
            (0, 0, 0x10000, 0x200000, b"factory", 0),
            (1, 0x81, OFFSET, CAPACITY, b"apps", 2),
        )
    )
    seal = b"\xeb\xeb" + b"\xff" * 14 + md5(entries, usedforsecurity=False).digest()
    if table != (entries + seal).ljust(0xC00, b"\xff"):
        raise ValueError("Unexpected partition table. Install the Tab5 player with internal apps first.")


def check_volume(data):
    if not SECTOR <= len(data) <= CAPACITY or len(data) % SECTOR:
        raise ValueError("Invalid image length. Use microSD for larger libraries.")
    size = unpack_from("<H", data, 11)[0]
    count = unpack_from("<H", data, 19)[0] or unpack_from("<I", data, 32)[0]
    if (size not in (512, 4096) or not count or count * size > len(data)
            or data[510:512] != b"\x55\xaa" or not data[16]):
        raise ValueError("Expected a FAT volume made with library.mjs pack")


def replace(esptool, port, data):
    check_volume(data)
    with esptool.detect_chip(port=port) as chip:
        if chip.CHIP_NAME != "ESP32-P4" or chip.secure_download_mode:
            raise ValueError("Expected a development Tab5 (ESP32-P4)")
        try:
            if chip.get_secure_boot_enabled() or chip.get_flash_encryption_enabled():
                raise ValueError("Protected flash is unsupported")
            # Keep one connection from identification through verification.
            stub = chip.run_stub()
            stub.change_baud(921600)
            if esptool.detect_flash_size(stub) != "16MB":
                raise ValueError("Expected a 16 MiB Tab5")
            stub.flash_set_parameters(16 * 1024 * 1024)
            check_table(stub.read_flash(0x8000, 0xC00))
            image = BytesIO(data)
            image.name = "apps.fat"
            esptool.write_flash(stub, SimpleNamespace(
                addr_filename=[(OFFSET, image)], flash_size="16MB", compress=True,
                force=False, erase_all=False, encrypt=False, encrypt_files=None,
                no_stub=False, no_compress=False, ignore_flash_encryption_efuse_setting=False,
            ))
            if stub.flash_md5sum(OFFSET, len(data)) != md5(data, usedforsecurity=False).hexdigest():
                raise OSError("App volume verification failed. Repeat the USB sync.")
            print("Verified internal apps:", len(data), "bytes")
        finally:
            chip.hard_reset()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--port", required=True)
    parser.add_argument("--replace", action="store_true", required=True,
                        help="Replace all installed apps. Keep NVS and firmware.")
    args = parser.parse_args()
    import esptool

    with args.image.open("rb") as f:
        data = f.read(CAPACITY + 1)
    replace(esptool, args.port, data)


if __name__ == "__main__":
    main()
