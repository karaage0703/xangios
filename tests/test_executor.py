"""Exercise the unmodified CPU loops, including errors hidden by host validation."""

import unittest
from struct import pack, unpack

import unicorn as u

from tools.host.emulate import BASE, RAM, SLOT, Loop

CPUS = ("arm64", "rv32i")
MIN, MAX = -(1 << 31), (1 << 31) - 1
CELLS = [1, -1, MIN, MAX, *range(4, 24)]


def program(*ops):
    return pack("<I", len(ops)) + b"".join(pack("<3H", *op) for op in ops)


def jump_to_last(n):
    # A fall-through into the skipped region would clear cell 4.
    return program((5, 5, n - 1), *([(4, 4, n)] * (n - 2)), (0, 23, n))


class Executor(unittest.TestCase):
    def check_success(self, data, changes):
        expected = CELLS.copy()
        for index, value in changes.items():
            expected[index] = value
        for cpu in CPUS:
            with self.subTest(cpu=cpu):
                result = Loop(cpu, data).execute(pack("<24i", *CELLS))
                self.assertEqual(unpack("<24i", result), tuple(expected))

    def test_branches(self):
        # Positive falls through, zero and negative skip a visible write.
        self.check_success(
            program((0, 23, 5), (2, 2, 3), (4, 4, 3), (23, 6, 5), (7, 7, 5)),
            {23: 22, 2: 0, 6: -16},
        )

    def test_exact_limits(self):
        # Reach both signed limits without overflowing.
        self.check_success(program((2, 1, 1)), {1: MAX})
        self.check_success(program((3, 1, 1)), {1: MIN})

    def check_rejection(self, loop, *, after_first):
        writes = []

        def record(vm, access, address, size, value, user):
            writes.append((address, size))

        loop.vm.hook_add(u.UC_HOOK_MEM_WRITE, record)
        with self.assertRaisesRegex(ValueError, "slot rejected"):
            loop.execute(pack("<24i", *CELLS))
        self.assertEqual(loop.vm.reg_read(loop.pc), loop.reject)
        self.assertEqual(writes, [(RAM + 4 * 4, 4)] if after_first else [])
        expected = CELLS.copy()
        if after_first:
            expected[4] = 3
        self.assertEqual(unpack("<24i", loop.vm.mem_read(RAM, 96)), tuple(expected))

    def test_reject_before_store(self):
        for cpu in CPUS:
            for op in (
                (24, 5, 2),
                (0, 24, 2),
                (0, 5, 0),  # backward, even though the result would be positive
                (0, 5, 1),  # self
                (0, 5, 3),  # N + 1
                (0, 2, 2),  # MIN - 1
                (1, 3, 2),  # MAX - (-1)
            ):
                with self.subTest(cpu=cpu, op=op):
                    loop = Loop(cpu, program((0, 4, 1), (0, 5, 2)))
                    # Inject at pc=1 after body() has validated the placeholder.
                    loop.vm.mem_write(SLOT + 4 + 6, pack("<3H", *op))
                    self.check_rejection(loop, after_first=True)

    def test_maximum_jump(self):
        self.check_success(jump_to_last(65535), {5: 0, 23: 22})

    def test_rv32i_legacy_guard(self):
        loop = Loop("rv32i", jump_to_last(682))
        self.assertEqual(loop.start, BASE)
        expected = CELLS.copy()
        expected[5], expected[23] = 0, 22
        self.assertEqual(loop.execute(pack("<24i", *CELLS)), pack("<24i", *expected))

        for n in (0, 683):
            with self.subTest(n=n):
                loop = Loop("rv32i", jump_to_last(683))
                loop.vm.mem_write(SLOT, pack("<I", n))
                loop.start = BASE  # Force the original 4 KiB prologue.
                self.check_rejection(loop, after_first=False)
