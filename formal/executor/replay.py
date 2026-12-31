"""Replay a Z3 witness on the original and mutated bytes with Unicorn."""

from struct import pack

import unicorn as u
from unicorn import arm64_const as arm
from unicorn import riscv_const as rv

CODE, SLOT, RAM = 0x10000, 0x20000, 0x90000


def observe(cpu, image, entry, witness):
    n, pc, a, b, target, ma, mb = witness
    if cpu == "arm64":
        vm = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
        head, done, reject = 4, 0x70, 0x90
        counter = arm.UC_ARM64_REG_X4
        ip = arm.UC_ARM64_REG_PC
        vm.reg_write(arm.UC_ARM64_REG_X8, SLOT + 4)
        vm.reg_write(arm.UC_ARM64_REG_X9, n)
        vm.reg_write(arm.UC_ARM64_REG_X10, RAM)
    else:
        vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
        head, done, reject = 0x18, 0x8C, 0x88
        counter = rv.UC_RISCV_REG_A3
        ip = rv.UC_RISCV_REG_PC
        vm.reg_write(rv.UC_RISCV_REG_A0, SLOT)
        vm.reg_write(rv.UC_RISCV_REG_A1, RAM)
        if not entry:
            vm.reg_write(rv.UC_RISCV_REG_A2, n)
            vm.reg_write(rv.UC_RISCV_REG_S5, 24)

    vm.mem_map(CODE, 4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
    vm.mem_map(SLOT, 0x60000, u.UC_PROT_READ)
    # Include guard space to observe an invalid access by a faulty instruction.
    vm.mem_map(RAM, 0x40000, u.UC_PROT_READ | u.UC_PROT_WRITE)
    vm.mem_write(CODE, bytes(image))
    vm.mem_write(SLOT, pack("<I", n))
    if not entry:
        vm.reg_write(counter, pc)
        # At the end test there is no instruction to install, even if the
        # last allocated page happens to have spare space.
        if pc < n:
            vm.mem_write(SLOT + 4 + 6 * pc, pack("<HHH", a, b, target))
            vm.mem_write(RAM + 4 * a, pack("<I", ma))
            vm.mem_write(RAM + 4 * b, pack("<I", mb))

    trace = []
    stop = None
    first = True

    def boundary(vm, address, size, data):
        nonlocal stop, first
        offset = address - CODE
        if not first and offset in (head, done, reject):
            stop = offset
            vm.emu_stop()
        first = False

    def access(vm, mode, address, size, value, data):
        trace.append((mode, address, size, value if mode == u.UC_MEM_WRITE else None))

    vm.hook_add(u.UC_HOOK_CODE, boundary)
    vm.hook_add(u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE, access)
    # The normal exit points past loop.bin. Stop before decoding that address.
    vm.emu_start(CODE if entry else CODE + head, CODE + done, count=40)
    if vm.reg_read(ip) == CODE + done:
        stop = done
    if stop is None:
        raise RuntimeError("did not reach an iteration boundary")
    return stop, vm.reg_read(counter) if stop == head else None, trace
