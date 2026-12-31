"""Link both boot adapters and exercise their actual table interfaces in Unicorn."""

import subprocess
import unittest
from pathlib import Path
from struct import Struct, pack, pack_into
from tempfile import TemporaryDirectory

import unicorn as u
from unicorn import arm64_const as arm
from unicorn import riscv_const as rv

from tools import program_table as table
from tools.host.emulate import Loop
from tools.host.reference import run

ROOT = Path(__file__).resolve().parents[1]
CODE, STOP, DATA, RAM = 0x10000, 0x1FFF0, 0x20000, 0xA0000
CELLS = Struct("<24i")


class Adapter:
    def __init__(self, cpu, folder):
        self.cpu = cpu
        if cpu == "arm64":
            flags = ["--target=aarch64-none-elf", "-mgeneral-regs-only"]
            self.vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
            self.arg, self.pc = arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_PC
            sp, lr, jump = arm.UC_ARM64_REG_SP, arm.UC_ARM64_REG_LR, "b"
        else:
            flags = ["--target=riscv32-none-elf", "-march=rv32i", "-mabi=ilp32"]
            self.vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
            self.arg, self.pc = rv.UC_RISCV_REG_A0, rv.UC_RISCV_REG_PC
            sp, lr, jump = rv.UC_RISCV_REG_SP, rv.UC_RISCV_REG_RA, "j"
        start = folder / "entry.S"
        start.write_text(f".text\n{jump} xos_run_table\n{jump} xos_start\n")
        # Keep file offsets equal to runtime addresses relative to CODE on
        # both targets, including absolute RV32I references to xos_table.
        layout = folder / "layout.ld"
        layout.write_text(
            f"SECTIONS {{ . = {CODE}; .text : {{ *(.text*) }} .rodata : {{ *(.rodata*) }} }}"
        )
        image = folder / "adapter.bin"
        subprocess.run(
            [
                "clang",
                *flags,
                "-O2",
                "-ffreestanding",
                "-fno-stack-protector",
                "-nostdlib",
                "-fuse-ld=lld",
                f"-Wl,-T,{layout},--oformat=binary",
                str(start),
                f"adapters/arch/{cpu}/run.S",
                "adapters/arch/table.c",
                "tools/programs.S",
                "-o",
                str(image),
            ],
            check=True,
            cwd=ROOT,
        )
        blob = image.read_bytes()
        self.embedded = CODE + blob.index(b"XSQT" + pack("<II", 1, 1))
        self.vm.mem_map(CODE, DATA - CODE, u.UC_PROT_READ | u.UC_PROT_EXEC)
        self.vm.mem_write(CODE, blob)
        self.vm.mem_map(DATA, RAM - DATA, u.UC_PROT_READ)
        self.vm.mem_map(RAM, 0x10000, u.UC_PROT_READ | u.UC_PROT_WRITE)
        self.vm.reg_write(sp, RAM + 0x10000)
        self.vm.reg_write(lr, STOP)
        self.initial = self.vm.context_save()

    def call(self, address, *args):
        self.vm.context_restore(self.initial)
        for i, arg in enumerate(args):
            self.vm.reg_write(self.arg + i, arg)
        self.vm.emu_start(address, STOP, count=12_000_000)
        if self.vm.reg_read(self.pc) != STOP:
            raise AssertionError("adapter did not return")
        return self.vm.reg_read(self.arg) & 0xFFFFFFFF

    def execute(self, image, index, cells, size=None):
        self.vm.mem_write(DATA, image)
        self.vm.mem_write(RAM, CELLS.pack(*cells))
        status = self.call(CODE, DATA, len(image) if size is None else size, index, RAM)
        return status, list(CELLS.unpack(self.vm.mem_read(RAM, 96)))


class NativeTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            cls.adapters = [Adapter(cpu, Path(tmp)) for cpu in ("arm64", "rv32i")]

    def test_boundaries(self):
        cells = list(range(1, 25))
        code = []
        for n in (682, 683, 65535):
            while len(code) < n:
                code.append((0, 23, len(code) + 1))
            raw = pack("<I", n) + b"".join(pack("<HHH", *op) for op in code)
            image = table.build(
                [table.body(pack("<IHHH", 1, 0, 0, 1)), table.body(raw)]
            )
            expected = run(code, cells)
            self.assertEqual(expected[-1], 24 - n)
            self.assertEqual(expected, table.run(image, 1, cells))
            for adapter in self.adapters:
                with self.subTest(n=n, cpu=adapter.cpu):
                    self.assertEqual(adapter.execute(image, 1, cells), (0, expected))
                    loop = Loop(adapter.cpu, raw)
                    for _ in range(2):
                        self.assertEqual(
                            loop.execute(CELLS.pack(*cells)), CELLS.pack(*expected)
                        )
        with self.assertRaises(ValueError):
            table.body(pack("<I", 65536) + raw[4:] + bytes(6))

    def test_bad_images(self):
        one = pack("<IHHH", 1, 0, 1, 1)
        image = table.build([one, one])
        cells = list(range(1, 25))
        bad = [(image, 2, None), (image, 0, 0xFFFFFFFF), (image + b"\0", 0, None)]
        bad.extend((image, 0, size) for size in range(len(image)))
        for offset, fmt, value in (
            (0, "I", 0),
            (4, "I", 2),
            (8, "I", 0x80000002),
            (12, "I", 0xFFFFFFFC),
            (16, "I", 0xFFFFFFFF),
            (20, "I", 28),
            (28, "I", 65536),
            (38, "B", 1),
            (44, "H", 24),
            (46, "H", 24),
            (48, "H", 0),
            (48, "H", 2),
        ):
            corrupt = bytearray(image)
            pack_into("<" + fmt, corrupt, offset, value)
            bad.append((bytes(corrupt), 0, None))
        for adapter in self.adapters:
            for i, (blob, index, size) in enumerate(bad):
                with self.subTest(cpu=adapter.cpu, case=i):
                    self.assertEqual(
                        adapter.execute(blob, index, cells, size), (0xFFFFFFFF, cells)
                    )

    def test_power_on(self):
        for adapter in self.adapters:
            with self.subTest(cpu=adapter.cpu):
                vm = adapter.vm
                slot = adapter.embedded
                self.assertEqual(adapter.call(CODE + 4), 0)
                # Keep the instruction valid but change the last subtraction.
                original = bytes(vm.mem_read(slot, 60))
                try:
                    vm.mem_write(slot + 54, pack("<H", 0))
                    self.assertEqual(adapter.call(CODE + 4), 0xFFFFFFFF)
                    vm.mem_write(slot, b"XXXX" + original[4:])
                    self.assertEqual(adapter.call(CODE + 4), 0xFFFFFFFF)
                finally:
                    vm.mem_write(slot, original)
                self.assertEqual(adapter.call(CODE + 4), 0)
