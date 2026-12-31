"""Run the bytes from both images with only firmware calls or EP1 registers mocked."""

import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from struct import pack, unpack_from

import unicorn as u
from unicorn import arm64_const as arm
from unicorn import riscv_const as rv

from tools import line_io, raw_tab5
from tools.host.emulate import Loop
from tools.raw import BOARDS, ROOT, build

KEYS = b"\x00/1z14:2539\xff01235468790142576#"
FRAMES = b""".........1
X........2
X........2
X..O.....1
XX.O.....2
XX.OO....1
XXXOO....X
XXXOO....X
.........1
X........2
XO.......1
XOX......2
XOX.O....1
XOXXO....2
XOXXOO...1
XOXXOO.X.2
XOXXOOOX.1
XOXXOOOXX=
.........1
X........2
X..O.....1
XX.O.....2
XX.OO....1
XX.OO.X..2
XX.OOOX..O
""".replace(b"\n", b"\r\n")
ERROR = (1 << 63) + 7


def observe(vm, entry, slots, cpu, trace):
    loop = (ROOT / f"adapters/arch/{cpu}/loop.bin").read_bytes()
    at = entry + bytes(vm.mem_read(entry, slots - entry)).index(loop)

    def capture(cpu_vm, pc, size, user):
        if cpu == "rv32i":
            src = cpu_vm.reg_read(rv.UC_RISCV_REG_A0)
            ram = cpu_vm.reg_read(rv.UC_RISCV_REG_A1)
        else:
            src = cpu_vm.reg_read(arm.UC_ARM64_REG_X8) - 4
            ram = cpu_vm.reg_read(arm.UC_ARM64_REG_X10)
        slot, offset = divmod(src - slots, 4096)
        if offset or not 0 <= slot < 3:
            raise ValueError("bad slot pointer")
        if slot != 2:  # port-specific calls and delays differ between boards
            trace.append((slot, unpack_from("<24i", cpu_vm.mem_read(ram, 96))))

    vm.hook_add(u.UC_HOOK_CODE, capture, begin=at, end=at)


class Raw(unittest.TestCase):
    def test_payloads(self):
        self.assertEqual(
            (ROOT / "samples/apps/lines_io.bin").read_bytes(), line_io.view()
        )
        self.assertEqual((BOARDS / "tab5/entry.bin").read_bytes(), raw_tab5.entry())
        for board in ("tab5", "uno-q"):
            port = (BOARDS / board / "port.bin").read_bytes()
            self.assertEqual(port, line_io.driver(board))
            data = build(board)
            for name in ("samples/apps/lines", "samples/apps/lines_io"):
                self.assertEqual(data.count((ROOT / f"{name}.bin").read_bytes()), 1)
            self.assertEqual(data.count(port), 1)
            self.assertEqual(data.count((BOARDS / board / "entry.bin").read_bytes()), 1)
        data = build("tab5")
        self.assertEqual(data[:2], b"\xe9\x01")
        self.assertEqual(data[12:14], b"\x12\x00")
        self.assertEqual(sha256(data[:-32]).digest(), data[-32:])
        checksum = 0xEF
        for value in data[32:-33]:
            checksum ^= value
        self.assertEqual(checksum, data[-33])

    def test_binary_inputs_only(self):
        # No compiler, SDK, assembler, debug sources or slot generators.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in (
                "tools/raw.py",
                "tools/raw_efi.py",
                "tools/raw_tab5.py",
                "samples/apps/lines.bin",
                "samples/apps/lines_io.bin",
                "adapters/boards/uno-q/entry.bin",
                "adapters/boards/uno-q/port.bin",
                "adapters/boards/tab5/entry.bin",
                "adapters/boards/tab5/port.bin",
            ):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                copyfile(ROOT / path, root / path)
            subprocess.run(
                [sys.executable, "-B", "-S", "-m", "tools.raw", "out"],
                cwd=root,
                env={"PATH": ""},
                check=True,
            )
            out = root / "out"
            self.assertEqual(
                {p.name: p.read_bytes() for p in out.iterdir()},
                {"BOOTAA64.EFI": build("uno-q"), "tab5-ram.bin": build("tab5")},
            )

    def test_usb_direction(self):
        port = Loop("rv32i", (BOARDS / "tab5/port.bin").read_bytes())
        for status in range(8):
            for tx in (0, ord("X")):
                cells = [0, -1, 1] + [0] * 21
                cells[18:21] = [6, status, tx]
                result = unpack_from("<24i", port.execute(pack("<24i", *cells)))
                ready = status & (2 if tx else 4)
                expected = (4 if tx else 3) if ready else 6
                self.assertEqual(result[18:21], (expected, status, tx))

    def tab5(self, patch=None):
        image = build("tab5")
        entry = unpack_from("<I", image, 4)[0]
        start, length = unpack_from("<II", image, 24)
        self.assertEqual((entry, start), (0x4FF00000, 0x4FF00000))
        vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
        vm.mem_map(start, (length + 4095) & -4096)
        vm.mem_write(start, image[32 : 32 + length])
        slots = start + length - 3 * 4096
        trace, keys, output = [], bytearray(KEYS), bytearray()
        observe(vm, entry, slots, "rv32i", trace)
        if patch:
            vm.mem_write(slots + patch[0], patch[1])
        # Alternate busy and ready. A byte appears on the wire only at WR_DONE.
        ready, pending = True, None

        def read(vm, offset, size, user):
            nonlocal ready
            self.assertEqual(size, 4)
            if offset == 4:
                ready = not ready
                return 6 if ready else 1
            self.assertEqual(offset, 0)
            self.assertTrue(ready)
            self.assertIsNone(pending)
            return keys.pop(0)

        def write(vm, offset, size, value, user):
            nonlocal pending
            self.assertEqual(size, 4)
            self.assertTrue(ready)
            if offset == 0:
                self.assertIsNone(pending)
                pending = value
            else:
                self.assertEqual((offset, value), (4, 1))
                output.append(pending)
                pending = None

        vm.mmio_map(0x500D2000, 4096, read, None, write, None)
        stop = start + image[32 : 32 + 512].index(pack("<I", 0x63))
        if patch:
            with self.assertRaises(u.UcError):
                vm.emu_start(entry, stop, count=100_000)
            self.assertFalse(output)
        else:
            vm.emu_start(entry, stop, count=15_000_000)
            self.assertEqual(vm.reg_read(rv.UC_RISCV_REG_PC), stop)
            self.assertFalse(keys)
            self.assertIsNone(pending)
            self.assertEqual(output, FRAMES)
        return trace

    def arm64(self, patch=None, fail=None):
        image = build("uno-q")
        vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
        vm.mem_map(0x10000, 0x50000)
        start = 0x22000
        vm.mem_write(start, image[512:])
        slots = start + len((BOARDS / "uno-q/entry.bin").read_bytes())
        trace, keys, output = [], bytearray(KEYS), bytearray()
        observe(vm, start, slots, "arm64", trace)
        if patch:
            vm.mem_write(slots + patch[0], patch[1])
        for offset, ptr in [
            (48, 0x11000),
            (64, 0x12000),
            (96, 0x13000),
            (0x1008, 0x14000),
            (0x2008, 0x15000),
            (0x3100, 0x16000),
        ]:
            vm.mem_write(0x10000 + offset, pack("<Q", ptr))
        vm.reg_write(arm.UC_ARM64_REG_X1, 0x10000)
        vm.reg_write(arm.UC_ARM64_REG_SP, 0x60000)
        vm.reg_write(arm.UC_ARM64_REG_LR, 0x18000)
        vm.mem_write(0x5FF80, bytes([0xAA]) * 128)
        ready = True

        def firmware(vm, pc, size, user):
            nonlocal ready
            buf = vm.reg_read(arm.UC_ARM64_REG_X1)
            status = 0
            if pc == fail:
                status = ERROR
            elif pc == 0x14000:
                ready = not ready
                if ready:
                    vm.mem_write(buf, pack("<HH", 0, keys.pop(0)))
                else:
                    status = ERROR - 1
            elif pc == 0x15000:
                self.assertEqual(vm.mem_read(buf + 1, 3), bytes(3))
                output.append(vm.mem_read(buf, 1)[0])
            else:
                self.assertEqual(pc, 0x16000)
            vm.reg_write(arm.UC_ARM64_REG_X0, status)
            vm.reg_write(arm.UC_ARM64_REG_PC, vm.reg_read(arm.UC_ARM64_REG_LR))

        vm.hook_add(u.UC_HOOK_CODE, firmware, begin=0x14000, end=0x16000)
        vm.emu_start(start, 0x18000, count=15_000_000)
        self.assertEqual(vm.reg_read(arm.UC_ARM64_REG_PC), 0x18000)
        self.assertEqual(vm.reg_read(arm.UC_ARM64_REG_SP), 0x60000)
        self.assertEqual(
            vm.reg_read(arm.UC_ARM64_REG_X0), ERROR if patch or fail else 0
        )
        if not patch and not fail:
            self.assertEqual(output, FRAMES)
            self.assertFalse(keys)
        elif patch:
            self.assertFalse(output)
        return trace

    def test_session(self):
        tab, uno = self.tab5(), self.arm64()
        self.assertEqual(tab[0], (0, (0, -1, 1) + (0,) * 21))
        self.assertEqual(tab[1][0], 1)
        self.assertEqual(tab, uno)  # all 24 cells at every shared slot

    def test_reject_before_first_frame(self):
        for offset, data in [
            (0, pack("<I", 0)),
            (4096, pack("<I", 683)),
            (2 * 4096, pack("<I", 0)),
            (4, pack("<H", 24)),
            (8, bytes(2)),
            # Force the UI to request an invalid operation (8).
            (
                4096,
                pack("<I", 8) + b"".join(pack("<HHH", 1, 18, i + 1) for i in range(8)),
            ),
        ]:
            with self.subTest(offset=offset):
                self.tab5((offset, data))
                self.arm64((offset, data))

    def test_firmware_errors(self):
        for service in (0x14000, 0x15000, 0x16000):
            self.arm64(fail=service)
