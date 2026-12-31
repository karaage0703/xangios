"""Replay the Tab5 application code, substituting ROM calls and LVGL I/O."""

import argparse
from pathlib import Path
from struct import pack, unpack

import unicorn as u
from elftools.elf.elffile import ELFFile
from unicorn import riscv_const as rv

from tools import check_arcade, program_table

STOP = 0x20010000


def replay_ai(vm, symbols):
    """Exercise the linked RV32I transport, SUBLEQ loop and AI application."""
    image = (Path(__file__).resolve().parents[1] / "apps/ai_panel.xsqt").read_bytes()
    addr = symbols["ai_image"]
    if symbols["ai_end"] - addr != len(image) or vm.mem_read(addr, len(image)) != image:
        raise ValueError("AI table mismatch")

    def rom(cpu, _pc, _size, name):
        a, b, n = (cpu.reg_read(rv.UC_RISCV_REG_A0 + j) for j in range(3))
        if name == "strlen":
            length = bytes(cpu.mem_read(a, 513)).index(0)
            cpu.reg_write(rv.UC_RISCV_REG_A0, length)
        elif name == "memcpy":
            cpu.mem_write(a, bytes(cpu.mem_read(b, n)))
        else:
            cpu.mem_write(a, bytes([b & 255]) * n)

    for name in ("memcpy", "memset", "strlen"):
        addr = symbols[name]
        vm.mem_write(addr, bytes.fromhex("67800000"))
        vm.hook_add(u.UC_HOOK_CODE, rom, name, begin=addr, end=addr)

    def call(name, *args):
        vm.reg_write(rv.UC_RISCV_REG_RA, STOP)
        vm.reg_write(rv.UC_RISCV_REG_SP, 0x2001F000)
        vm.reg_write(rv.UC_RISCV_REG_GP, symbols["__global_pointer$"])
        for j, arg in enumerate(args):
            vm.reg_write(rv.UC_RISCV_REG_A0 + j, arg)
        # Encoding a full Japanese sentence takes more RV32I steps than
        # the two-character probe. The firmware's SUBLEQ fuel is unchanged.
        limit = 180_000_000 if name == "ai_request" else 15_000_000
        vm.emu_start(symbols[name], STOP, count=limit)
        if vm.reg_read(rv.UC_RISCV_REG_PC) != STOP:
            raise ValueError(f"unfinished {name}")
        return vm.reg_read(rv.UC_RISCV_REG_A0)

    bank, prompt, wire, reader = 0x20000000, 0x20000100, 0x20000400, 0x20001000
    for ident, question, answer in (
        (1, "日本の首都はどこ？地名だけ答えて。", "東京"),
        (2, "東京", "大学"),
    ):
        vm.mem_write(prompt, question.encode() + b"\0")
        if not call("ai_event", bank, 1, 4, 0, 0):
            raise ValueError("selection failed")
        count = unpack("<i", vm.mem_read(bank + 12, 4))[0]
        if count != 800:
            raise ValueError("wrong initial token count")
        n = call("ai_request", wire, bank, prompt, count)
        expected = f"XAI1 {ident} 4 {count} {question.encode().hex()}\n".encode()
        if n != len(expected) or vm.mem_read(wire, n) != expected:
            raise ValueError("wrong request bytes")
        if call("ai_request", wire, bank, prompt, 1):
            raise ValueError("duplicate transmission")
        for c in f"XAR1 {ident} 0 {answer.encode().hex()}\n".encode():
            if call("ai_read", reader, c) != (c == 10):
                raise ValueError("wrong frame boundary")
        # ESP32-P4 uses 32-bit size_t. The payload follows line[8208] and used.
        if vm.mem_read(reader + 8212, 7) != answer.encode() + b"\0":
            raise ValueError("wrong answer bytes")
        fields = unpack("<3i", vm.mem_read(reader + 12312, 12))
        if fields != (ident, 0, 6) or not call("ai_event", bank, 3, *fields):
            raise ValueError("invalid reply")
        if unpack("<i", vm.mem_read(bank, 4))[0] != 2 or not call(
            "ai_event", bank, 4, 0, 0, 0
        ):
            raise ValueError("invalid state")
    return "Tab5 AI XSQT and RV32I OK (simulated replies)\n"


def replay(path, boot=False):
    vm = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV32)
    # ESP32-P4 flash mapping, ROM and SRAM, and a private stack.
    vm.mem_map(0x40000000, 0x800000)
    vm.mem_map(0x4FC00000, 0x400000)
    vm.mem_map(0x20000000, 0x20000)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = {
            item.name: item["st_value"]
            for item in elf.get_section_by_name(".symtab").iter_symbols()
        }
        for section in elf.iter_sections():
            if section.name in (".flash.text", ".flash.rodata", ".dram0.data"):
                vm.mem_write(section["sh_addr"], section.data())

    table = symbols["xos_table"]
    size = symbols["xos_end"] - table
    image = bytes(vm.mem_read(table, size))
    start, _ = program_table.lookup(image, 0)
    if (
        start != 20
        or program_table.run(image, 0, [3, 5, 1] + [0] * 21) != [4, -1, 0] + [0] * 21
    ):
        raise ValueError("expected a single boot self-test in the XSQT image")

    if "ai_image" in symbols:
        if boot:
            raise ValueError("use --boot for standard and shell firmware")
        return replay_ai(vm, symbols)
    expected = [table + start]
    arcade = "arcade_start" in symbols
    if arcade == boot:
        raise ValueError("use --boot for standard and shell firmware")
    for name, keys, _ in check_arcade.SCENARIOS:
        addr = symbols.get(f"app_{name}")
        if not arcade:
            if addr is not None:
                raise ValueError(f"default firmware contains {name}")
            continue
        source = check_arcade.APPS / f"{name}.bin"
        if vm.mem_read(addr, 4096) != source.read_bytes():
            raise ValueError(f"ELF contains a different {name} program")
        expected.extend([addr] * len(keys))

    output = []
    calls = []

    def capture(cpu, _pc, _size, _data):
        calls.append(cpu.reg_read(rv.UC_RISCV_REG_A0))

    addr = symbols["xos_run_checked"]
    vm.hook_add(u.UC_HOOK_CODE, capture, begin=addr, end=addr)

    def string(addr):
        return bytes(vm.mem_read(addr, 64)).split(b"\0")[0].decode("ascii")

    def external(cpu, _pc, _size, name):
        a, b, c = (cpu.reg_read(rv.UC_RISCV_REG_A0 + i) for i in range(3))
        if name == "memset":
            cpu.mem_write(a, bytes([b]) * c)
        elif name == "memcpy":
            cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
        elif name == "printf":
            fmt = string(a)
            if fmt == "arcade: %d %d":
                output.append(f"arcade: {b} {c}")
            elif fmt in (" %d", " %ld"):
                output.append(" " + str(unpack("<i", pack("<I", b))[0]))
            else:
                raise ValueError(f"unexpected format {fmt!r}")
        elif name == "putchar":
            output.append(chr(a))

    hooks = ["memset", "memcpy"]
    if arcade:
        hooks += ["printf", "putchar", "touch_start"]
    if "shell_start" in symbols:
        hooks.append("shell_start")  # real LCD, I2C and USB are tested separately
    for name in hooks:
        addr = symbols[name]
        vm.mem_write(addr, bytes.fromhex("67800000"))  # ret, in emulator memory only
        vm.hook_add(u.UC_HOOK_CODE, external, name, begin=addr, end=addr)

    vm.reg_write(rv.UC_RISCV_REG_RA, STOP)
    vm.reg_write(rv.UC_RISCV_REG_SP, 0x2001F000)
    vm.reg_write(rv.UC_RISCV_REG_GP, symbols["__global_pointer$"])
    vm.emu_start(symbols["app_main"], STOP, count=500000)
    if vm.reg_read(rv.UC_RISCV_REG_PC) != STOP:
        raise ValueError("app_main did not return")
    if calls != expected:
        raise ValueError(f"unexpected boot sequence: {calls}")
    if "shell_start" in symbols:
        # Run the firmware's actual RV32I layout and keyboard code.
        start = symbols["layout_start"]
        size = symbols["layout_end"] - start
        work = 0x20011000
        for op, top, a, b, ctrl, want in [
            (0, 445, 0, 0, 0, (0, 0, 0)),
            (1, 445, 75, 135, 0, (1, 75, 360)),
            (1, 445, 475, 135, 0, (1, 75, 135)),
            (2, 445, 43, 0, 0, (2, 9, 0)),
            (2, 445, 14, 107, 0, (2, -1, 107)),
            (2, 445, 40, 0, 0, (2, 13, 0)),
            (2, 445, 13, 106, 1, (2, 114, 0)),
            (2, 445, 15, 108, 1, (2, 113, 0)),
            (2, 445, 7, 100, 1, (3, 1, 0)),
            (2, 445, 24, 117, 1, (3, 2, 0)),
            (0, 660, 0, 0, 0, (0, 0, 0)),
            (1, 660, 720, 390, 0, (1, 360, 520)),
            (1, 660, 410, 180, 0, (0, 0, 0)),
            (1, 660, 340, 237, 0, (1, 340, 677)),
            (2, 660, 22, 115, 1, (4, 1, 0)),
            (0, 660, 0, 0, 0, (0, 0, 0)),
            (1, 660, 320, 390, 0, (1, 360, 520)),
            (1, 660, 10, 180, 0, (0, 0, 0)),
            (1, 660, 740, 237, 0, (1, 340, 677)),
            (2, 660, 22, 115, 1, (4, 0, 0)),
            (1, 660, 340, 237, 0, (1, 340, 677)),
        ]:
            vm.mem_write(work + 96, pack("<4i", op, top, a, b))
            vm.mem_write(work + 124, pack("<i", ctrl))
            for i, value in enumerate([start, size, work, 40, 5000]):
                vm.reg_write(rv.UC_RISCV_REG_A0 + i, value)
            vm.reg_write(rv.UC_RISCV_REG_RA, STOP)
            vm.emu_start(symbols["xos_transfer_work"], STOP, count=3000000)
            got = unpack("<3i", vm.mem_read(work + 112, 12))
            if (
                vm.reg_read(rv.UC_RISCV_REG_PC) != STOP
                or vm.reg_read(rv.UC_RISCV_REG_A0)
                or got != want
            ):
                raise ValueError(f"shell port {op}: {got} != {want}")
        return "Boot + Tab5 landscape tap and HID OK (emulated)\n"
    if boot:
        return "Boot OK: SUBLEQ self-test\n"
    trace = "".join(output)
    check_arcade.check(trace.splitlines())
    return "Arcade OK\n" + trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--boot", action="store_true", help="check the standard or shell build"
    )
    parser.add_argument("elf", type=Path)
    args = parser.parse_args()
    print(replay(args.elf, args.boot), end="")
