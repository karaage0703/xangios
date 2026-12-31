"""Boot the raw three-slot image and play through UEFI console I/O."""

import os
import selectors
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tools.raw import build
from tools.raw_efi import LOOP, entry

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE = os.environ.get("XOS_EDK2", "/usr/share/qemu-efi-aarch64/QEMU_EFI.fd")


class RawEFI(unittest.TestCase):
    def test_entry(self):
        code = (ROOT / "adapters/boards/uno-q/entry.bin").read_bytes()
        self.assertEqual(code, entry())
        self.assertEqual(code.count(LOOP.read_bytes()), 1)
        self.assertEqual(build("uno-q").count(code), 1)

    def test_game(self):
        with tempfile.TemporaryDirectory() as temp:
            esp = Path(temp, "esp")
            boot = esp / "EFI" / "BOOT"
            boot.mkdir(parents=True)
            (boot / "BOOTAA64.EFI").write_bytes(build("uno-q"))
            with subprocess.Popen(
                [
                    "qemu-system-aarch64",
                    "-M",
                    "virt",
                    "-cpu",
                    "cortex-a53",
                    "-m",
                    "512M",
                    "-bios",
                    FIRMWARE,
                    "-nodefaults",
                    "-display",
                    "none",
                    "-serial",
                    "stdio",
                    "-monitor",
                    "none",
                    "-nic",
                    "none",
                    "-drive",
                    f"if=virtio,format=raw,file=fat:ro:{esp},readonly=on",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            ) as vm:
                try:
                    self.play(vm)
                finally:
                    vm.kill()

    def play(self, vm):
        deadline = time.monotonic() + 45
        buf = b""
        with selectors.DefaultSelector() as sel:
            sel.register(vm.stdout, selectors.EVENT_READ)

            def through(marker):
                nonlocal buf
                while marker not in buf:
                    if not sel.select(max(0, deadline - time.monotonic())):
                        self.fail(f"timeout waiting for {marker!r}: {buf[-400:]!r}")
                    data = os.read(vm.stdout.fileno(), 4096)
                    if not data:
                        self.fail(f"unexpected EOF: {buf[-400:]!r}")
                    buf += data
                before, _, buf = buf.partition(marker)
                return before

            through(b".........1\r\n")
            for keys, board in [
                (b"z1", b"X........2"),
                (b"1", b"X........2"),
                (b"4", b"X..O.....1"),
                (b"2", b"XX.O.....2"),
                (b"5", b"XX.OO....1"),
                (b"3", b"XXXOO....X"),
                (b"9", b"XXXOO....X"),
                (b"0", b".........1"),
                (b"1", b"X........2"),
                (b"2", b"XO.......1"),
                (b"3", b"XOX......2"),
                (b"5", b"XOX.O....1"),
                (b"4", b"XOXXO....2"),
                (b"6", b"XOXXOO...1"),
                (b"8", b"XOXXOO.X.2"),
                (b"7", b"XOXXOOOX.1"),
                (b"9", b"XOXXOOOXX="),
            ]:
                vm.stdin.write(keys)
                vm.stdin.flush()
                self.assertEqual(through(b"\r\n"), board, keys)
            vm.stdin.write(b"#")
            vm.stdin.flush()
