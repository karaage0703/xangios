"""Test the same running reduction with and without the one-fork lowering."""

import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from random import Random

from tools.host.inference.pack import compile_cpu, compile_cuda, generate
from tools.inference.cache import CacheLayout
from tools.inference.core import POS, SLOT, checked_kernels
from tools.inference.group import Vector
from tools.inference.history import emit
from tools.inference.lower import Linker
from tools.inference.models.muse import HEADS, MuseGraph, Q, U, constants
from tools.inference.output import Output
from tools.inference.ports import HALT, RESULT, Assembler, Reg
from tools.inference.prefill import Batch


def transfer(p, n, origin, offset, target, base):
    index, a, b, word = [p.var() for _ in range(4)]
    loop = p.label()
    p.set(index, 0)
    p.mark(loop)
    p.add(a, offset, index)
    p.add(b, base, index)
    p.read(word, origin, a)
    p.write(target, b, word)
    p.add(index, index, 1)
    p.le(index, n - 1, loop)


def image(tables, local, combined):
    offsets, rom = tables
    code = checked_kernels()
    g = MuseGraph(offsets, code)
    # A four-element ring makes the first overwrite practical to test in CI.
    g.cache = CacheLayout((local,), 4, 512)
    g.layout(9 if local else 1026)
    g.inputs = g.outputs = 1
    bank = g.bank(0)
    g.scan(0, bank)
    p = Assembler(code)
    # Keep the fixture sparse. The long case has keys and values both
    # before and after the 1024-position boundary.
    n = min(bank.count, 9) * 512
    src = p.ram(0, HEADS + n + 2)
    out = p.ram(0, HEADS)
    p.ram(0, 128)
    ram = p.ram(0, g.scratch)
    lut = p.bank(1, len(rom) // 4, rom)
    link = Linker(p, g, [ram, lut], rom)
    kv = link.memory(0, bank.base, bank.count, bank.stride)[0]
    # A read pair also exercises the generated two-block decoder.
    zero, pc = p.var(), Reg(26)
    p.set(zero, 0)
    p.set(pc, len(p.blocks) + 3)
    p.emit("move", [(24, src, zero.i)])
    p.emit("move", [(24, src, zero.i)], target=pc)
    transfer(p, 1, src, 0, ram, POS)
    transfer(p, 1, src, 1, ram, SLOT)
    transfer(p, HEADS, src, 2, ram, Q)
    transfer(p, n, src, HEADS + 2, kv, 0)
    if not local:
        transfer(p, 2 * 512, src, HEADS + 2, kv, 1024 * 512)
    if combined:
        start, end = p.label(), p.label()
        p.launch(start)
        p.jump(end)
        p.mark(start)
        emit(link, 0, bank, Q, U, round(3.87 / math.sqrt(128) * 2**18))
        p.mark(end)
    else:
        link.stages(0, 0)
    transfer(p, HEADS, ram, U, out, 0)
    p.set(Reg(RESULT), HEADS)
    p.jump(HALT)
    return p, zero


def compile_sequence(tables, local, length, prefix=0, serial=False, tree=False):
    offsets, rom = tables
    code = checked_kernels()
    g = MuseGraph(offsets, code)
    history = prefix + length
    g.cache = CacheLayout((local,), history, 512)
    g.layout(history + 1)
    g.inputs = g.outputs = 1
    bank = g.bank(0)
    p = Assembler(code)
    src = p.ram(0, 2 + length * HEADS + history * 512)
    out = p.ram(0, length * HEADS)
    p.ram(0, 128)
    ram = p.ram(0, g.scratch)
    lut = p.bank(1, len(rom) // 4, rom)
    link = Linker(p, g, [ram, lut], rom)
    kv = link.memory(0, bank.base, bank.count, bank.stride)[0]
    zero, pc = p.var(), Reg(26)
    p.set(zero, 0)
    p.set(pc, len(p.blocks) + 3)
    p.emit("move", [(24, src, zero.i)])
    p.emit("move", [(24, src, zero.i)], target=pc)
    q = p.ram(0, length * HEADS)
    begin = p.var()
    p.read(begin, src, 1)
    transfer(p, history * 512, src, 2 + length * HEADS, kv, 0)
    args = (link, 0, bank, Q, U, round(3.87 / math.sqrt(128) * 2**18))
    start, done = p.label(), p.label()
    if tree:
        p.tree = p.ram(0, 304)
        p.active = p.var()
        p.set(p.active, 1)
        p.hint = (
            -1,
            src,
            begin.i,
            begin.i,
            0,
            ram,
            p.active.i,
            p.tree,
            1024,
            *([q] * 5),
        )
        # Every row after the root is its direct child.
        for row in range(length):
            p.write(p.tree, 32 + row, int(row > 0))
            p.write(p.tree, 48 + 16 * row, 0)
            p.write(p.tree, 49 + 16 * row, row)
    if serial:
        pos, at, source = p.var(), p.var(), p.var()
        loop = p.label()
        p.set(pos, begin)
        p.set(at, 0)
        p.mark(loop)
        p.write(ram, POS, pos)
        p.write(ram, SLOT, pos)
        p.add(source, at, 2)
        transfer(p, HEADS, src, source, ram, Q)
        p.launch(start)
        p.jump(done)
        p.mark(start)
        emit(*args)
        p.mark(done)
        transfer(p, HEADS, ram, U, out, at)
        p.add(at, at, HEADS)
        p.add(pos, pos, 1)
        p.le(pos, history - 1, loop)
    else:
        transfer(p, 1, src, 0, ram, POS)
        transfer(p, length * HEADS, src, 2, q, 0)
        p.launch(start)
        p.jump(done)
        p.mark(start)
        emit(*args, sequence=(q, out, length, begin))
        p.mark(done)
    p.set(Reg(RESULT), length * HEADS)
    p.jump(HALT)
    return p


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class History(unittest.TestCase):
    def test_scan(self):
        tables = constants()
        rng = Random(123)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")

            def execute(binary, values, workers, watchdog=1 << 40):
                result = subprocess.run(
                    [binary, root, "ids", "0", "auto"],
                    input=",".join(map(str, values)),
                    text=True,
                    capture_output=True,
                    timeout=30,
                    check=False,
                    env=dict(
                        os.environ,
                        TRACE="1",
                        XOS_WATCHDOG=str(watchdog),
                        OMP_NUM_THREADS=str(workers),
                        XOS_GPU_LANES=str(workers),
                        OMP_WAIT_POLICY="PASSIVE",
                    ),
                )
                self.assertNotEqual(result.returncode, 2, result.stderr)
                if not result.returncode:
                    self.assertEqual(len(result.stdout.split()), HEADS + 1)
                else:
                    self.assertEqual(result.stdout, "")
                return result.returncode, result.stdout, result.stderr

            for local in (False, True):
                old, _ = image(tables, local, False)
                new, zero = image(tables, local, True)
                path = root / "program.xsi"
                examples = []
                for pos in (0, 1, 3, 4, 8):
                    data = [pos, pos % 4] + [
                        rng.randrange(-4000, 4001)
                        for _ in range(HEADS + 512 * (4 if local else 9))
                    ]
                    examples.append(data)
                bad = examples[1].copy()
                bad[2] = -(1 << 31)
                examples.append(bad)
                # The final value update must run even when no next score
                # remains. Force a difference overflow on that last step.
                late = examples[2].copy()
                offset = 2 + HEADS + 256
                for j in range(3):
                    late[offset + 512 * j] = 1
                late[offset + 512 * 3] = -(1 << 31)
                examples.append(late)
                old.save(path, xsqt=True)
                expected = [execute(cpu, values, 2)[:2] for values in examples]
                self.assertEqual([x[0] for x in expected], [0] * 5 + [3, 3])
                new.save(path, xsqt=True)
                for width in (1, 7):
                    for values, answer in zip(examples, expected, strict=True):
                        self.assertEqual(execute(cpu, values, width)[:2], answer)
                self.assertEqual(execute(cpu, examples[0], 1, 8)[0], 4)
                source = generate(new)
                self.assertIn("#define XOS_HISTORY 1", source)
                if os.environ.get("XOS_TEST_CUDA") != "1":
                    continue
                (root / "predecoded.h").write_text(source)
                compile_cuda(root, predecode=True)
                gpu = root / "gpu"
                for values, answer in zip(examples, expected, strict=True):
                    result = execute(gpu, values, 32)
                    self.assertEqual(result[:2], answer, result[2])
                    self.assertIn("1 history scans", result[2])
                if not local:
                    long_input = examples[2].copy()
                    long_input[0] = 1025
                    baseline = execute(cpu, long_input, 4)
                    self.assertEqual(baseline[0], 0, baseline[2])
                    result = execute(gpu, long_input, 32)
                    self.assertEqual(result[:2], baseline[:2], result[2])
                    self.assertIn("1 history scans", result[2])
                result = execute(gpu, examples[1], 7)
                self.assertEqual(result[:2], expected[1], result[2])
                # Change a wire to a read of the same value. It must miss
                # the fast path even though this input's output is unchanged.
                pc = next(iter(new.histories))
                inputs = new.blocks[pc][4]
                self.assertEqual(inputs[1], (47, -1, 0))
                inputs[1] = (47, -2, zero.i)
                new.save(path, xsqt=True)
                result = execute(gpu, examples[1], 32)
                self.assertEqual(result[:2], expected[1], result[2])
                self.assertIn("0 history scans", result[2])

    def test_causal_sequence(self):
        rng = Random(501)
        cuda = os.environ.get("XOS_TEST_CUDA") == "1"
        engines = ("cpu", "gpu") if cuda else ("cpu",)
        length = 8
        tables = constants()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compile_cpu(root / "cpu", "portable")

            def run(exe, data, width, expected=0, fast=None):
                r = subprocess.run(
                    [root / exe, root, "ids", "0", "auto"],
                    check=False,
                    input=",".join(map(str, data)),
                    text=True,
                    env=dict(
                        os.environ,
                        TRACE="1",
                        XOS_GPU_LANES=str(width),
                        OMP_NUM_THREADS="4",
                        OMP_WAIT_POLICY="PASSIVE",
                    ),
                    timeout=30,
                    capture_output=True,
                )
                self.assertEqual(r.returncode, expected, r.stderr)
                if fast is not None:
                    self.assertIn(f"{fast} history scans", r.stderr)
                if expected:
                    self.assertEqual(r.stdout, "")
                    return []
                words = r.stdout.split()
                self.assertEqual(len(words), HEADS * length + 1)
                self.assertEqual(words[-1], "0")
                return words[:-1]

            for local in (True, False):
                g = compile_sequence(tables, local, length)
                path = root / "program.xsi"
                g.save(path, xsqt=True)
                src = generate(g)
                self.assertIn("#define XOS_HISTORY 1", src)
                (root / "predecoded.h").write_text(src)
                if cuda:
                    compile_cuda(root, predecode=True)
                x = [length - 1, 0] + [
                    rng.randrange(-5000, 5001) for _ in range(length * (HEADS + 512))
                ]
                res = run("cpu", x, 4)
                if cuda:
                    self.assertEqual(res, run("gpu", x, 256, fast=1))
                    self.assertEqual(res, run("gpu", x, 31, fast=0))
                self.assertEqual(res[:HEADS], ["0"] * HEADS)
                for pos in (1, 2, 4, 6):
                    y = x.copy()
                    y[0] = pos
                    out = run("gpu", y, 256, fast=1) if cuda else run("cpu", y, 4)
                    end = HEADS * (pos + 1)
                    self.assertEqual(out[:end], res[:end])
                    self.assertEqual(out[end:], ["0"] * (HEADS * length - end))
                # Future keys, values and queries cannot affect earlier positions.
                alt = x.copy()
                alt[-512:] = [0] * 512
                alt[2 + (length - 1) * HEADS : 2 + length * HEADS] = [0] * HEADS
                other = run("gpu", alt, 256, fast=1) if cuda else run("cpu", alt, 4)
                self.assertEqual(other[:-HEADS], res[:-HEADS])
                self.assertNotEqual(other[-HEADS:], res[-HEADS:])
                for pos in (0, length):
                    y = x.copy()
                    y[0] = pos
                    for exe in engines:
                        run(exe, y, 256, 3)
                y = x.copy()
                y[2 + 2 * HEADS] = -2147483648
                for exe in engines:
                    run(exe, y, 256, 3)

            length, prefix = 16, 16
            for local in (False, True):
                x = [prefix + length - 1, prefix] + [
                    rng.randrange(-4000, 4001)
                    for _ in range(length * HEADS + (prefix + length) * 512)
                ]
                serial = compile_sequence(tables, local, length, prefix, serial=True)
                serial.save(path, xsqt=True)
                expected = run("cpu", x, 4)
                g = compile_sequence(tables, local, length, prefix)
                g.save(path, xsqt=True)
                self.assertEqual(run("cpu", x, 4), expected)
                self.assertNotEqual(expected[:HEADS], ["0"] * HEADS)
                src = generate(g)
                if cuda:
                    (root / "predecoded.h").write_text(src)
                    compile_cuda(root, predecode=True)
                    self.assertEqual(run("gpu", x, 512, fast=1), expected)
                    self.assertEqual(run("gpu", x, 511, fast=0), expected)
                for exe in engines:
                    alt = x.copy()
                    alt[-512:] = [0] * 512
                    other = run(exe, alt, 512, fast=1 if exe == "gpu" else None)
                    self.assertEqual(other[:-HEADS], expected[:-HEADS])
                    self.assertNotEqual(other[-HEADS:], expected[-HEADS:])
                    for begin in (-1, prefix - 1, x[0], x[0] + 1):
                        invalid = [x[0], begin, *x[2:]]
                        run(exe, invalid, 512, 3, 0 if exe == "gpu" else None)
                    bad = x.copy()
                    bad[2] = -(1 << 31)
                    run(exe, bad, 512, 3, 1 if exe == "gpu" else None)

                # A sibling's key and value cannot affect any other child.
                g = compile_sequence(tables, local, length, prefix, tree=True)
                g.save(path, xsqt=True)
                branch = run("cpu", x, 4)
                self.assertEqual(branch[: 2 * HEADS], expected[: 2 * HEADS])
                if cuda:
                    (root / "predecoded.h").write_text(generate(g))
                    compile_cuda(root, predecode=True)
                    self.assertEqual(run("gpu", x, 512, fast=1), branch)
                alt = x.copy()
                at = 2 + length * HEADS + (prefix + 1) * 512
                alt[at : at + 512] = [0] * 512
                for exe in engines:
                    other = run(exe, alt, 512, fast=1 if exe == "gpu" else None)
                    self.assertNotEqual(
                        other[HEADS : 2 * HEADS], branch[HEADS : 2 * HEADS]
                    )
                    self.assertEqual(other[2 * HEADS :], branch[2 * HEADS :])

            # Exercise the very last score cell with known constant values.
            # Position 1024 fits this fixture's KV bank but exceeds the batch cap.
            length = 64
            g = compile_sequence(tables, True, length, 961)
            g.save(path, xsqt=True)
            x = [1024, 961] + [0] * (length * HEADS) + ([0] * 256 + [7] * 256) * 1025
            run("cpu", x, 4, 3)
            if cuda:
                (root / "predecoded.h").write_text(generate(g))
                compile_cuda(root, predecode=True)
                run("gpu", x, 2048, 3, fast=0)
                x[:2] = [1023, 960]
                self.assertEqual(run("gpu", x, 2048, fast=1), ["7"] * (length * HEADS))

    def test_capture_bounds(self):
        # Execute the actual branch into Q capture or the serial worker.
        offsets, rom = constants()
        code = checked_kernels()
        g = MuseGraph(offsets, code)
        g.cache = CacheLayout((True,), 2048, 512)
        g.layout(2049)
        g.prefill_state, g.prefill_ends = (U, HEADS), [1]
        p = Assembler(code)
        src, out = p.ram(0, 3), p.ram(0, 1)
        p.ram(0, 128)
        ram = p.ram(0, g.scratch)
        link = Linker(p, g, [ram, p.bank(1, len(rom) // 4, rom)], rom)
        link.scalar_digits = True
        batch = Batch(p, g, ram, 0, 16)
        output = Output(Vector(link, batch, HEADS, HEADS))
        p.read(batch.first, src, 0)
        p.read(batch.last, src, 1)
        p.read(batch.slot, src, 2)
        p.write(ram, POS, batch.last)
        captured, done = p.label(), p.label()
        output.capture((0, g.bank(0), Q, U, 1), captured)
        p.write(out, 0, 0)
        p.jump(done)
        p.mark(captured)
        p.write(out, 0, 1)
        p.mark(done)
        p.set(Reg(RESULT), 1)
        p.jump(HALT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compile_cpu(root / "cpu", "portable")
            p.save(root / "program.xsi", xsqt=True)
            for data, expected in (
                ("0,15,0", 1),
                ("37,52,37", 1),
                ("496,511,496", 1),
                ("497,512,497", 1),
                ("37,52,36", 0),
                # Compact streams pad projection scratch at four live rows.
                # Only live queries enter the history worker.
                ("37,39,37", 0),
                ("37,40,37", 1),
                ("37,51,37", 1),
                ("1020,1023,1020", 1),
                ("1021,1024,1021", 0),
                ("37,53,37", 0),
                ("2040,2055,2040", 0),
            ):
                result = subprocess.run(
                    [root / "cpu", root, "ids", "0", "auto"],
                    input=data,
                    text=True,
                    capture_output=True,
                    check=True,
                    timeout=10,
                    env=dict(os.environ, OMP_NUM_THREADS="2"),
                )
                self.assertEqual(result.stdout.split(), [str(expected), "0"], data)
