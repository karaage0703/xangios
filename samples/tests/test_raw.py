"""Run the bytes from the UNO Q image with only firmware calls mocked."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copyfile
from struct import pack, unpack_from

import unicorn as u
from unicorn import arm64_const as arm

from tools import line_io, program_table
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


def observe(vm, entry, slots, trace):
    loop = (ROOT / "adapters/arch/arm64/loop.bin").read_bytes()
    at = entry + bytes(vm.mem_read(entry, slots - entry)).index(loop)

    def capture(cpu_vm, pc, size, user):
        src = cpu_vm.reg_read(arm.UC_ARM64_REG_X8) - 4
        ram = cpu_vm.reg_read(arm.UC_ARM64_REG_X10)
        slot, offset = divmod(src - slots, 4096)
        if offset or not 0 <= slot < 3:
            raise ValueError("bad slot pointer")
        if slot != 2:
            trace.append((slot, unpack_from("<24i", cpu_vm.mem_read(ram, 96))))

    vm.hook_add(u.UC_HOOK_CODE, capture, begin=at, end=at)


class Raw(unittest.TestCase):
    def test_payloads(self):
        self.assertEqual(
            (ROOT / "samples/apps/lines_io.bin").read_bytes(), line_io.view()
        )
        target = BOARDS / "uno-q"
        port = (target / "port.bin").read_bytes()
        self.assertEqual(port, line_io.driver("uno-q"))
        data = build("uno-q")
        for name in ("samples/apps/lines", "samples/apps/lines_io"):
            self.assertEqual(data.count((ROOT / f"{name}.bin").read_bytes()), 1)
        self.assertEqual(data.count(port), 1)
        self.assertEqual(data.count((target / "entry.bin").read_bytes()), 1)

    def test_unsupported_board(self):
        for make in (build, line_io.driver):
            with self.assertRaises(ValueError):
                make("tab5")

    def test_binary_inputs_only(self):
        # No compiler, SDK, assembler, debug sources or slot generators.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in (
                "tools/raw.py",
                "tools/raw_efi.py",
                "samples/apps/lines.bin",
                "samples/apps/lines_io.bin",
                "adapters/boards/uno-q/entry.bin",
                "adapters/boards/uno-q/port.bin",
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
                {"BOOTAA64.EFI": build("uno-q")},
            )

    def arm64(self, patch=None, fail=None):
        image = build("uno-q")
        vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
        vm.mem_map(0x10000, 0x50000)
        start = 0x22000
        vm.mem_write(start, image[512:])
        slots = start + len((BOARDS / "uno-q/entry.bin").read_bytes())
        trace, keys, output = [], bytearray(KEYS), bytearray()
        observe(vm, start, slots, trace)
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
        # Compare every game and view call with the portable SUBLEQ loop.
        slots = [
            ROOT / "samples/apps/lines.bin",
            ROOT / "samples/apps/lines_io.bin",
            BOARDS / "uno-q/port.bin",
        ]
        programs = program_table.build(
            [program_table.body(p.read_bytes()) for p in slots]
        )
        cells = [0, -1, 1] + [0] * 21
        expected = []
        keys = iter(KEYS)
        ready = True
        op = line_io.GAME
        for _ in range(4096):
            if op == line_io.STOP:
                break
            if op == line_io.READ:
                ready = not ready
                cells[line_io.RX] = next(keys) if ready else -1
                op = line_io.PORT
            elif op == line_io.WRITE:
                cells[line_io.RX] = 1  # OutputString succeeded.
                op = line_io.PORT
            if op != line_io.PORT:
                expected.append((op, tuple(cells)))
            cells = program_table.run(programs, op, cells)
            op = line_io.VIEW if op == line_io.GAME else cells[line_io.OP]
        else:
            self.fail("reference game did not stop")
        self.assertEqual(self.arm64(), expected)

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
                self.arm64((offset, data))

    def test_firmware_errors(self):
        for service in (0x14000, 0x15000, 0x16000):
            self.arm64(fail=service)
