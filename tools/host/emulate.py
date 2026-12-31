"""Run one unmodified SUBLEQ slot in a CPU emulator, without device emulation."""

from struct import unpack_from

import unicorn as u
from unicorn import arm64_const as arm
from unicorn import riscv_const as rv

from tools.host import ROOT
from tools.program_table import body

BASE, SLOT, RAM = 0x10000, 0x20000, 0x90000


class Loop:
    def __init__(self, cpu, data):
        data = body(data)
        (self.count,) = unpack_from("<I", data)
        self.start = BASE
        if cpu == "arm64":
            vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
            self.pc, self.end = arm.UC_ARM64_REG_PC, BASE + 0x70
            self.reject = BASE + 0x90
            vm.reg_write(arm.UC_ARM64_REG_X8, SLOT + 4)
            vm.reg_write(arm.UC_ARM64_REG_X9, self.count)
            vm.reg_write(arm.UC_ARM64_REG_X10, RAM)
        elif cpu == "rv32i":
            vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
            self.pc, self.end = rv.UC_RISCV_REG_PC, BASE + 0x8C
            self.reject = BASE + 0x88
            vm.reg_write(rv.UC_RISCV_REG_A0, SLOT)
            vm.reg_write(rv.UC_RISCV_REG_A1, RAM)
            if self.count > 682:
                # The body has been checked against its actual byte length.
                # Skip the old 4 KiB prologue and start at the loop test.
                self.start += 0x18
                vm.reg_write(rv.UC_RISCV_REG_A2, self.count)
                vm.reg_write(rv.UC_RISCV_REG_S5, 24)
        else:
            raise ValueError("unknown CPU")
        self.vm = vm
        vm.mem_map(BASE, 4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
        vm.mem_map(SLOT, (len(data) + 4095) & ~4095, u.UC_PROT_READ)
        vm.mem_map(RAM, 4096, u.UC_PROT_READ | u.UC_PROT_WRITE)
        vm.mem_write(BASE, (ROOT / "adapters" / "arch" / cpu / "loop.bin").read_bytes())
        vm.mem_write(SLOT, data)

    def execute(self, cells):
        if len(cells) != 96:
            raise ValueError("expected 24 cells")
        self.vm.mem_write(RAM, cells)
        try:
            if self.start != BASE:
                self.vm.reg_write(rv.UC_RISCV_REG_A3, 0)
            self.vm.emu_start(self.start, self.end, count=(self.count + 1) * 40)
        except u.UcError as exc:
            # The Arm64 error branch leaves the loop. RV32I traps at EBREAK.
            if self.vm.reg_read(self.pc) != self.reject:
                raise
            raise ValueError("slot rejected") from exc
        if self.vm.reg_read(self.pc) != self.end:
            raise ValueError("slot rejected")
        return bytes(self.vm.mem_read(RAM, 96))
