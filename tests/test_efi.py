"""Build the Arm64 EFI without applications and execute its entry point."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from struct import unpack_from

import unicorn as u
from unicorn import arm64_const as arm

ROOT = Path(__file__).resolve().parents[1]


def boot(image):
    # The no-console entry uses no firmware services or imported functions.
    # Load its PE32+ sections at the preferred address, with a private stack.
    pe = unpack_from("<I", image, 0x3C)[0]
    count = unpack_from("<H", image, pe + 6)[0]
    optional = unpack_from("<H", image, pe + 20)[0]
    entry = unpack_from("<I", image, pe + 40)[0]
    base = unpack_from("<Q", image, pe + 48)[0]
    size = unpack_from("<I", image, pe + 80)[0]
    vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
    vm.mem_map(base, size)
    for index in range(count):
        addr, length, offset = unpack_from(
            "<III", image, pe + 24 + optional + 40 * index + 12
        )
        vm.mem_write(base + addr, image[offset : offset + length])
    stop = base + size
    vm.mem_map(stop, 0x4000)
    vm.reg_write(arm.UC_ARM64_REG_SP, stop + 0x4000)
    vm.reg_write(arm.UC_ARM64_REG_LR, stop)
    vm.emu_start(base + entry, stop, count=100000)
    if vm.reg_read(arm.UC_ARM64_REG_PC) != stop:
        raise AssertionError("EFI entry did not return")
    return vm.reg_read(arm.UC_ARM64_REG_X0)


class Arm64EFI(unittest.TestCase):
    def test_default_build_without_apps(self):
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp)
            shutil.copytree(ROOT / "adapters/arch", src / "adapters/arch")
            for name in (
                "adapters/boards/uno-q/efi.c",
                "tools/build-efi.sh",
                "tools/build-arm64.sh",
                "tools/programs.S",
            ):
                (src / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, src / name)
            image = src / "boot.efi"
            subprocess.run(["sh", "tools/build-efi.sh", image], cwd=src, check=True)
            data = image.read_bytes()
            self.assertEqual(boot(data), 0)
            start = data.index(b"XSQT\x01\x00\x00\x00")
            self.assertEqual(
                boot(data[:start] + b"XXXX" + data[start + 4 :]), 2**63 + 7
            )
