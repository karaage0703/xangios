"""Exercise xos_transfer on both CPUs with fixtures and production-size images."""

import ctypes as ct
import subprocess
import unittest
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory

import unicorn as u
from unicorn import arm64_const as arm
from unicorn import riscv_const as rv

from tools import program_table
from tools.xang import IMAGES, kana, lexicon, pipeline, raster, romaji
from tools.host.xang_display import Display, firmware

ROOT = Path(__file__).resolve().parents[1]
CODE, STOP, DATA, RAM = 0x10000, 0x1FFF0, 0x20000, 0xA0000
SCRATCH = RAM + 0x100000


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
        start.write_text(f".text\n{jump} xos_transfer\n{jump} xos_chain_work\n")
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
                "adapters/arch/transfer.c",
                "-o",
                str(image),
            ],
            check=True,
            cwd=ROOT,
        )
        blob = image.read_bytes()
        self.vm.mem_map(CODE, DATA - CODE, u.UC_PROT_READ | u.UC_PROT_EXEC)
        self.vm.mem_write(CODE, blob)
        self.vm.mem_map(DATA, RAM - DATA, u.UC_PROT_READ)
        self.vm.mem_map(RAM, 0x210000, u.UC_PROT_READ | u.UC_PROT_WRITE)
        self.vm.reg_write(sp, RAM + 0x210000)
        self.vm.reg_write(lr, STOP)
        self.initial = self.vm.context_save()

    def transfer(self, image, ram, fuel):
        args = (DATA, len(image), RAM, SCRATCH, len(ram), fuel)
        return self.invoke(CODE, image, ram, args)

    def chain(self, root, ram, stages, fuel=256):
        data = bytearray(root)
        descriptors = bytearray()
        for img, offset, words, limit in stages:
            fields = (DATA + len(data), len(img), offset, words, limit)
            fmt = "<4QI4x" if self.cpu == "arm64" else "<5I12x"
            descriptors.extend(pack(fmt, *fields))
            data.extend(img)
        data.extend(bytes(-len(data) % 8))
        args = (DATA, len(root), RAM, len(ram), fuel, DATA + len(data), len(stages))
        return self.invoke(CODE + 4, bytes(data + descriptors), ram, args)

    def invoke(self, entry, image, ram, args):
        self.vm.context_restore(self.initial)
        fmt = f"<{len(ram)}i"
        self.vm.mem_write(DATA, image)
        self.vm.mem_write(RAM, pack(fmt, *ram))
        self.vm.mem_write(SCRATCH, b"\xa5" * (4 * len(ram)))
        for i, arg in enumerate(args):
            self.vm.reg_write(self.arg + i, arg)
        self.vm.emu_start(entry, STOP, count=12_000_000)
        if self.vm.reg_read(self.pc) != STOP:
            raise AssertionError("xos_transfer did not return")
        status = self.vm.reg_read(self.arg) & 0xFFFFFFFF
        return status, list(unpack(fmt, self.vm.mem_read(RAM, 4 * len(ram))))


def xsqt(*programs):
    header = pack("<4sII", b"XSQT", 1, len(programs))
    rows = bytearray()
    data = bytearray()
    for ops in programs:
        body = pack("<I", len(ops)) + b"".join(pack("<HHH", *op) for op in ops)
        rows.extend(pack("<II", 12 + 8 * len(programs) + len(data), len(body)))
        data.extend(body)
        data.extend(bytes(-len(body) % 4))
    return header + rows + data


def command(code, src=0, dst=0, length=0, value=0):
    # Cells 4..8 start at zero. Subtract -1 or +1 to set each argument.
    ops = []
    for cell, n in enumerate((code, src, dst, length, value), 4):
        ops.extend([(1 if n > 0 else 2, cell)] * abs(n))
    return ops


def control(*steps):
    # Copy persistent step number c3 to c10, then dispatch by decrementing it.
    ops = [(3, 9, 1), (9, 10, 2)]
    start = len(ops) + len(steps)
    end = start + sum(len(step) + 2 for step in steps)
    for i, step in enumerate(steps):
        ops.append((2 if i else 0, 10, start))
        start += len(step) + 2
    for step in steps:
        for a, b in step:
            ops.append((a, b, len(ops) + 1))
        ops.append((1, 3, len(ops) + 1))
        ops.append((0, 0, end))
    return ops


COMMIT = command(-1)
STORE = command(-4, dst=3, value=-7)
INITIAL = list(range(10, 38))


class TransferCPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            cls.adapters = [Adapter(cpu, Path(tmp)) for cpu in ("arm64", "rv32i")]

    def check(self, image, expected=None, *, ram=INITIAL, fuel=8):
        for adapter in self.adapters:
            with self.subTest(cpu=adapter.cpu):
                status, actual = adapter.transfer(image, ram, fuel)
                if expected is None:
                    self.assertNotEqual(status, 0)
                    self.assertEqual(actual, ram)
                else:
                    self.assertEqual(status, 0)
                    self.assertEqual(actual, expected)

    def test_framebuffer(self):
        display = Display([["fill", "#000000"], ["rect", -1, 5, 4, 1, "#112233"]])
        bus = (ct.c_int32 * 896)()
        bus[128], bus[136] = 1, 2
        ram = list(display.initial(bus))
        image = program_table.build([firmware()])
        expected = [1] * (raster.W * raster.H)
        expected[5 * raster.W : 5 * raster.W + 3] = [2] * 3
        results = []
        for adapter in self.adapters:
            status, cells = adapter.transfer(image, ram, raster.LIMIT)
            self.assertEqual(status, 0, adapter.cpu)
            self.assertEqual(cells[raster.FB : raster.ROM], expected)
            results.append(cells)
        self.assertEqual(results[0], results[1])

    def test_japanese(self):
        # Feed the same ROM and raw keys to both targets, then compare every word.
        text = "nihongohenkan"
        ram = [0] * romaji.WORDS
        ram[romaji.TABLE :] = unpack(f"<{len(romaji.ROM) // 4}i", romaji.ROM)
        ram[24:26] = [len(text), 1]
        ram[romaji.RAW : romaji.RAW + len(text)] = map(ord, text)
        keys = program_table.build([romaji.IMAGE_PATH.read_bytes()])
        words = program_table.build([kana.PATH.read_bytes()])
        with TemporaryDirectory() as tmp:
            terms, rom = Path(tmp) / "terms", Path(tmp) / "dictionary"
            terms.write_text("にほんご 日本語 10\nへんかん 変換 20\n", encoding="utf-8")
            lexicon.build(rom, terms=terms)
            raw = rom.read_bytes()
        results = []
        for adapter in self.adapters:
            status, out = adapter.transfer(keys, ram, romaji.FUEL)
            self.assertEqual(status, 0)
            reading = out[romaji.OUT : romaji.OUT + out[26]]
            self.assertEqual("".join(map(chr, reading)), "にほんごへんかん")
            scratch = list(unpack(f"<{len(raw) // 4}i", raw))
            scratch[24] = len(reading)
            scratch[kana.SRC : kana.SRC + len(reading)] = reading
            status, converted = adapter.transfer(words, scratch, kana.FUEL)
            self.assertEqual(status, 0)
            self.assertEqual(
                "".join(map(chr, converted[kana.OUT : kana.OUT + converted[30]])), "日本語変換"
            )
            results.append((out, converted))
        self.assertEqual(results[0], results[1])

        # Now give the root only the raw keys and both ROMs. No host
        # readback or intermediate write between the two stages.
        root = program_table.build([(IMAGES / "convert.bin").read_bytes()])
        memory = ram + [0] * (pipeline.DICT - len(ram)) + list(unpack(f"<{len(raw) // 4}i", raw))
        stages = [
            (program_table.build([(IMAGES / name).read_bytes()]), start, size, limit)
            for name, start, size, limit in pipeline.conversion(len(raw) // 4)
        ]
        for adapter in self.adapters:
            status, actual = adapter.chain(root, memory, stages)
            self.assertEqual(status, 0)
            self.assertEqual(actual[: romaji.WORDS], results[0][0])
            self.assertEqual(actual[pipeline.DICT :], results[0][1])

    def test_chain_boundaries(self):
        root = xsqt(control(command(1), COMMIT))
        write = xsqt(control(STORE, COMMIT))
        nested = xsqt(control(command(1), COMMIT), [(1, 2, 1)])
        outside = xsqt(control(command(-4, dst=24, value=1), COMMIT))
        for adapter in self.adapters:
            with self.subTest(cpu=adapter.cpu):

                def invoke(child, start=4, fuel=3, adapter=adapter):
                    return adapter.chain(root, INITIAL, [(child, start, 24, fuel)])

                self.assertEqual(invoke(write), (0, INITIAL[:7] + [-7] + INITIAL[8:]))
                self.assertEqual(invoke(nested), (0, INITIAL[:6] + [1] + INITIAL[7:]))
                self.assertEqual(invoke(root), (6, INITIAL))
                self.assertEqual(invoke(outside, 0), (5, INITIAL))
                self.assertEqual(invoke(write, 5), (1, INITIAL))
                self.assertEqual(invoke(write, fuel=1)[0], 7)
                self.assertEqual(adapter.chain(root, INITIAL, [])[0], 1)

    def test_store_load_store(self):
        # Load the pending write into c23, then publish it at the last word.
        save = command(-4, dst=27) + [(23, 11), (11, 8)]
        image = xsqt(control(STORE, command(-3, src=3, dst=11), save, COMMIT))
        expected = INITIAL.copy()
        expected[3] = expected[27] = -7
        self.check(image, expected, fuel=4)
        self.check(image, fuel=3)

    def test_overlap(self):
        for src, dst in ((22, 23), (23, 22)):
            with self.subTest(src=src, dst=dst):
                expected = INITIAL.copy()
                expected[dst : dst + 5] = INITIAL[src : src + 5]
                self.check(xsqt(control(command(0, src, dst, 5), COMMIT)), expected)

    def test_call(self):
        expected = INITIAL.copy()
        expected[23] -= expected[3]
        self.check(xsqt(control(command(1), COMMIT), [(3, 23, 1)]), expected)

    def test_reset(self):
        expected = [0, -1, 1] + [0] * 21 + INITIAL[24:]
        self.check(xsqt(control(command(-5), COMMIT)), expected)

    def test_rollback(self):
        for fault in (
            command(-2),
            command(-6),
            command(1),
            command(-3, src=28),
            command(-3, dst=12),
            command(-4, dst=28),
            command(-4, dst=-1),
            command(0, 27, 0, 2),
            command(0, 0, 27, 2),
            command(0, length=-1),
        ):
            with self.subTest(fault=fault):
                self.check(xsqt(control(STORE, fault, COMMIT)))

    def test_call_overflow_after_store(self):
        ram = INITIAL.copy()
        ram[23] = 2**31 - 1
        # The pending store makes ram[3] negative, so subtraction overflows.
        self.check(xsqt(control(STORE, command(1), COMMIT), [(3, 23, 1)]), ram=ram)

    def test_limits(self):
        image = xsqt([(2, 4, 1)])
        self.check(image, INITIAL[:24], ram=INITIAL[:24], fuel=1)
        self.check(image, ram=INITIAL[:23])
        self.check(image, fuel=0)

    def test_invalid_images(self):
        commit = [(2, 4, 1)]
        good = xsqt(commit)
        for blob in (
            b"",
            xsqt(),
            b"BAD!" + good[4:],
            good[:4] + pack("<I", 2) + good[8:],
            good[:-1],
            good + b"\0",
            good[:-1] + b"\1",
            good[:12] + pack("<I", 24) + good[16:],
            xsqt(commit, [(24, 0, 1)]),
            xsqt(commit, [(0, 0, 0)]),
        ):
            with self.subTest(image=blob):
                self.check(blob)
