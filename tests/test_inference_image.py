"""Exercise the installed image without running a Python tokenizer or scheduler."""

import os
import platform
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.host.inference.pack import compile_cpu, compile_spark
from tools.inference import bpe, split
from tools.inference.boot import boot, select_model
from tools.inference.cache import CacheLayout
from tools.inference.core import POS, SLOT, Graph, checked_kernels, read, write
from tools.inference.ports import HALT, REQUEST, RESULT, SCORE, SIZE, Assembler, Reg
from tools.inference.predict import decimals, propose


class NextByte(Graph):
    """Each prediction is the successor of the most recent input byte."""

    scratch = 32

    def position(self):
        self.stage(
            "move",
            1,
            1,
            [read(17, POS), read(0, self.tokens, index=17, count=self.length)],
            [write(0, 16)],
        )

    def project(self):
        self.stage(
            "sum",
            1,
            1,
            [read(0, 16)],
            [
                write(1, self.tokens + 1, selector=POS, count=self.length),
                write(1, self.score),
            ],
            {1: 1},
        )


class RepeatByte(NextByte):
    """A causal model that changes its prediction at selected ring slots."""

    supports_draft = True
    cache = CacheLayout((True,), 39, 1)
    prefill_state = (16, 1)

    def position(self):
        super().position()
        self.prefill_ends = [len(self.stages)]
        self.stage(
            "sum",
            1,
            1,
            [read(17, SLOT), read(0, 16), read(1, 0, port=1, index=17, count=39)],
            [write(1, 16), self.bank(0).store(1, 0)],
        )
        self.prefill_ends.append(len(self.stages))

    def project(self):
        self.stage(
            "sum",
            1,
            1,
            [read(0, 16), read(1, POS)],
            [
                write(0, self.tokens + 1, selector=POS, count=self.length),
                write(1, self.score),
            ],
        )


def tiny_bpe():
    vocab = {c: i for i, c in enumerate(bpe._alphabet())}
    vocab.update(ab=256, bc=257, abc=258, abab=259)
    return {
        "model": {
            "vocab": vocab,
            "merges": [("b", "c"), ("a", "b"), ("ab", "ab")],
            "ignore_merges": True,
        },
        "added_tokens": [
            {
                "id": 260 + i,
                "content": s,
                "single_word": False,
                "lstrip": False,
                "rstrip": False,
                "normalized": False,
            }
            for i, s in enumerate(("<X>", "<X>!"))
        ],
    }


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class Image(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        cls.cpu = cls.root / "cpu"
        compile_cpu(cls.cpu, "portable")
        code = checked_kernels()
        p = Assembler(code, 4096)
        p.ram(1, 0)
        p.ram(1, 0)
        p.ram(0, 128)
        choices = [("word", p.label()), ("byte", p.label()), ("stop", p.label())]
        select_model(p, choices)
        # No external Unicode data or model assets in the offline suite.
        classes = bytearray([split.PUNCT]) * 0x110000
        classes[97:123] = bytes([split.LOW]) * 26
        classes[32] = split.SPACE
        with patch.object(split, "_classes", return_value=classes):
            for name, entry in choices:
                config = None if name == "word" else tiny_bpe()
                p.mark(entry)
                graph = NextByte({}, code).build(1, 1024)
                ports = [p.ram(0, graph.words)]
                stop = ord("d") if name == "stop" else None
                boot(p, graph, 262, ports, b"", config, text_stop=stop)
        cls.image = cls.root / "program.xsi"
        p.save(cls.image, xsqt=True)
        cls.banked = cls.image.read_bytes()
        p.save(cls.image)
        cls.original = cls.image.read_bytes()

    def invoke(
        self, raw, mode="encode", count=1, limit="auto", model="byte", *, error=False
    ):
        proc = subprocess.run(
            [self.cpu, self.root, mode, str(count), str(limit), model],
            env={"PATH": "", "OMP_NUM_THREADS": "1"},
            capture_output=True,
            check=False,
            input=raw,
            timeout=5,
        )
        if error:
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b"")
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_draft(self):
        self.addCleanup(self.image.write_bytes, self.original)
        code = checked_kernels()
        p = Assembler(code, 256)
        p.ram(1, 0)
        p.ram(1, 0)
        p.ram(0, 128)
        choices = [("serial", p.label()), ("draft", p.label())]
        select_model(p, choices)
        classes = bytearray([split.LOW]) * 0x110000
        # Five generated IDs enable a full block, then a miss and wrap.
        steps = [int(i in (21, 22, 38)) for i in range(39)]
        with patch.object(split, "_classes", return_value=classes):
            for name, entry in choices:
                p.mark(entry)
                graph = RepeatByte({}, code).build(1, 64)
                ports = [p.ram(0, graph.words), p.table(steps)]
                size = 16 if name == "draft" else 1
                boot(
                    p,
                    graph,
                    262,
                    ports,
                    b"",
                    tiny_bpe(),
                    text_stop=98,
                    batch_size=size,
                    draft_batch=size,
                )
        p.save(self.image, xsqt=True)
        for n, count in (
            (1, 1),
            (1, 17),
            (1, 64),
            (6, 24),
            (16, 20),  # immediate miss after five generated IDs
            (21, 5),
            (22, 20),
            (33, 10),
            (38, 7),
            (40, 25),
        ):
            with self.subTest(prompt=n, count=count):
                raw = b",".join([b"97"] * n)
                limit = n + count - 1
                expected = self.invoke(raw, "ids", count, limit, "serial")
                self.assertEqual(
                    self.invoke(raw, "ids", count, limit, "draft"), expected
                )
        self.assertEqual(self.invoke(b"a", "text", 48, 48, "draft"), b"a" * 21)
        self.invoke(b"97", "ids", 17, 16, "draft", error=True)

    def predictor(self, tok, vocab):
        # Input ID zero (by position) stands for the prompt. Expose the
        # proposed IDs directly, before any verification or projection.
        self.addCleanup(self.image.write_bytes, self.original)
        p = Assembler(checked_kernels(), 256)
        p.ram(1, 0)
        p.ram(1, 0)
        p.ram(0, 128)
        first, last = p.var(), p.var()
        p.sub(first, Reg(SIZE), 1)
        p.add(last, first, Reg(REQUEST))
        p.require(last, 255)
        propose(p, 0, 0, 1, first, last, vocab, tok)
        p.sub(Reg(RESULT), last, first)
        p.set(Reg(SCORE), 0)
        i, x = p.var(), p.var()
        loop, end = p.label(), p.label()
        p.set(i, 0)
        p.mark(loop)
        p.le(Reg(RESULT), i, end)
        p.add(x, Reg(SIZE), i)
        p.read(x, 0, x)
        p.write(1, i, x)
        p.add(i, i, 1)
        p.jump(loop)
        p.mark(end)
        p.jump(HALT)
        p.save(self.image, xsqt=True)

    def guesses(self, ids, count=5):
        raw = ",".join(map(str, ids)).encode()
        return list(map(int, self.invoke(raw, "ids", count).split()))[:-1]

    def test_proposals(self):
        tok = tiny_bpe()
        tok["model"]["vocab"].update({"10": 264, "12": 262, "14": 263, "01": 265})
        self.predictor(tok, 266)
        for sep in (32, 44, 10, 0):
            seq = [90, 52, sep, 54, sep, 56]
            self.assertEqual(self.guesses(seq), [sep, 264, sep, 262, sep])
            self.assertEqual(self.guesses(seq + [sep]), [264, sep, 262, sep, 263])
            self.assertEqual(self.guesses(seq + [sep, 264], 15), [sep, 262, sep, 263])
        self.assertEqual(self.guesses([0, 54, 44, 52, 44, 50]), [44, 48])
        self.assertEqual(self.guesses([0, 51, 32, 51, 32, 51], 3), [32, 51, 32])
        for seq in (
            [52, 32, 54, 32, 56],  # first number is prompt
            [0, 49, 32, 50, 44, 51],
            [0, 49, 32, 50, 32, 51, 44],
            [0, 49, 32, 50, 32, 52],
            [0, 50, 32, 49, 32, 48],
            [0, 265, 32, 50, 32, 51],
            [0, 53, 32, 55, 32, 57],  # 11 absent
            [0, 1, 2, 3, 4, 1, 2, 3],
        ):
            self.assertEqual(self.guesses(seq), [], seq)
        self.assertEqual(self.guesses([0, 1, 2, 3, 4, 8, 9, 1, 2, 3, 4]), [])
        suffix = list(range(1, 9))
        self.assertEqual(self.guesses([0, *suffix, 11, 12, *suffix]), [11, 12, 1, 2, 3])
        self.assertEqual(self.guesses([0, 7, 8, 7, 8, 7]), [])
        self.assertEqual(self.guesses([0, 8, 7, 8, 7, 8, 7]), [8, 7, 8, 7, 8])
        self.assertEqual(self.guesses([0] * 6, 15), [0] * 15)

    def test_decimal_dictionary(self):
        tok = tiny_bpe()
        tok["model"]["vocab"].update({"10": 262, "01": 263, "1000": 264})
        tok["added_tokens"][0]["content"] = "10"
        values, ids = decimals(tok, 265)
        self.assertEqual(ids[10], -1)
        self.assertEqual(values[262:], [-2, -2, -2])
        self.assertEqual(ids[0], 48)
        tok["model"]["ignore_merges"] = False
        self.assertIsNone(decimals(tok, 265))

    def test_invalid_draft(self):
        tok = tiny_bpe()
        tok["model"]["vocab"]["10"] = 262
        values, ids = decimals(tok, 263)
        ids[10] = 263  # Only the fifteenth candidate is invalid.
        with patch("tools.inference.predict.decimals", return_value=(values, ids)):
            self.predictor(tok, 263)
        raw = b"0,48,32,49,32,50,32"
        self.invoke(raw, "ids", 15, error=True)
        self.assertEqual(len(self.invoke(raw, "ids", 14).split()), 15)

    def test_text_stop(self):
        for image in (self.original, self.banked):
            self.image.write_bytes(image)
            try:
                # Prompt occurrences, stop at first/last step, exhausted
                # budget, and fixed count clients using the very same image.
                for raw, count, expected in (
                    (b"dxa", 9, b"bc"),
                    (b"xa", 3, b"bc"),
                    (b"c", 7, b""),
                    (b"a", 1, b"b"),
                    (b"d", 2, b"ef"),
                ):
                    self.assertEqual(
                        self.invoke(raw, "text", count, model="stop"), expected
                    )
                self.assertEqual(
                    self.invoke(b"98", "ids", 3, model="stop"), b"99 100 101 101\n"
                )
            finally:
                self.image.write_bytes(self.original)

    def test_dynamic_request(self):
        self.assertEqual(self.invoke(b"xa", "text", 3, 4), b"bcd")
        self.assertEqual(self.invoke(b"b", "text", 2, 2), b"cd")
        self.assertEqual(
            self.invoke(b"99,100", "ids", 3, 4, "word"), b"101 102 103 103\n"
        )
        self.assertEqual(self.invoke(b"100", "ids", 1, 1, "auto"), b"101 101\n")
        self.assertEqual(self.image.read_bytes(), self.original)
        for data, mode, count, limit, model in (
            (b"xa", "text", 3, 3, "byte"),
            (b"", "text", 1, 2, "byte"),
            (b"x", "text", 0, 2, "byte"),
            (b"x", "text", 1, 1025, "byte"),
            (b"x", "text", 1, 0, "byte"),
            (b"x", "text", 1, 2, "word"),
            (b"0", "ids", 1, 2, "bytex"),
            (b"0", "ids", 1, 2, "byt"),
            (b"262", "ids", 1, 2, "byte"),
            (b"261", "ids", 1, 2, "byte"),
            (b"-1", "decode", 1, 2, "byte"),
            (b"1,1,1", "ids", 2147483647, 1024, "word"),
        ):
            self.invoke(data, mode, count, limit, model, error=True)

    def test_rank_and_boundaries(self):
        for text, expected in [
            (b"abc", b"258\n"),
            (b"abca", b"97,257,97\n"),
            (b"<X>!<X>abc", b"261,260,258\n"),
            (b"", b"\n"),
            (b"ab" * 1024, b",".join([b"259"] * 512) + b"\n"),
        ]:
            self.assertEqual(self.invoke(text), expected)
        self.assertEqual(self.invoke(b"261,260,258", "decode"), b"<X>!<X>abc")

    def test_utf8(self):
        for text in ("東京", "🐈", "é", "\x00", "\U0010ffff"):
            raw = text.encode()
            csv = ",".join(map(str, raw)).encode()
            self.assertEqual(self.invoke(raw), csv + b"\n")
            self.assertEqual(self.invoke(csv, "decode"), raw)
        for raw in (
            b"\xff",
            b"\xc0\x80",
            b"\xe0\x90\x90",
            b"\xed\xa0\x80",
            b"\xf4\x90\x80\x80",
            b"\xe3\x81",
            b"\xe3\x81a",
            b"\xf0\x9f\x90\xe3\x81\x82",
        ):
            self.invoke(raw, error=True)
            csv = ",".join(map(str, raw)).encode()
            self.assertEqual(
                self.invoke(csv, "decode"), raw.decode(errors="replace").encode()
            )

    def test_banked_table(self):
        self.addCleanup(self.image.write_bytes, self.original)
        self.image.write_bytes(self.banked)
        self.assertEqual(self.banked[:4], b"XSI2")
        self.assertEqual(self.banked[28:32], b"XSQT")
        self.assertEqual(self.invoke(b"xa", "text", 3, 4), b"bcd")
        # Program count, byte count, table header, first offset, instruction cell.
        first = 28 + struct.unpack_from("<I", self.banked, 40)[0]
        for offset in (8, 24, 28, 40, first + 4):
            invalid = bytearray(self.banked)
            invalid[offset] ^= 0x80
            self.image.write_bytes(invalid)
            self.invoke(b"a", error=True)

    @unittest.skipUnless(
        platform.machine() == "aarch64" and os.access("/dev/kvm", os.R_OK | os.W_OK),
        "Arm KVM",
    )
    def test_spark_boot(self):
        self.addCleanup(self.image.write_bytes, self.original)
        compile_spark(self.root)

        def boot_request(cpus, name="byte", **env):
            return subprocess.run(
                [self.root / "spark", self.root, "text", "3", "4", name],
                check=False,
                input=b"xa",
                capture_output=True,
                timeout=15,
                env={"XOS_CPUS": str(cpus), "XOS_TIMEOUT": "5", "TRACE": "1", **env},
            )

        self.assertNotEqual(boot_request(1).returncode, 0)  # legacy host image
        self.image.write_bytes(self.banked)
        for n in (1, 4):
            result = boot_request(n)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"xangiOS core and XSQT completed", result.stderr)
            self.assertIn(b"text tokens 3, limit 3, stop limit", result.stderr)
            self.assertEqual(result.stdout, b"bcd")
        stopped = boot_request(1, "stop")
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertEqual(stopped.stdout, b"bc")
        self.assertIn(b"text tokens 2, limit 3, stop token", stopped.stderr)
        self.assertNotEqual(boot_request(21).returncode, 0)
        self.assertNotEqual(boot_request(1, XOS_WATCHDOG="1").returncode, 0)
        self.image.write_bytes(self.banked[:28] + b"oops" + self.banked[32:])
        result = boot_request(4)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"boot=1, no answer", result.stderr)

    def test_bad_image(self):
        self.addCleanup(self.image.write_bytes, self.original)
        for blob in [
            self.original[:-1],
            self.original + b"\x00",
            b"XSI1",
            b"bad!" + self.original[4:],
        ]:
            self.image.write_bytes(blob)
            self.invoke(b"a", error=True)
        # Change a straight wire to a literal back edge, or fetch PC from
        # the transport's request register instead of the executing program.
        cursor = 24
        for _ in range(struct.unpack_from("<I", self.original, 8)[0]):
            size = struct.unpack_from("<I", self.original, cursor)[0]
            cursor += 4 + ((size * 6 + 3) & ~3)
        for pc in (0, -3 - 51, -1):
            blob = bytearray(self.original)
            struct.pack_into("<i", blob, cursor + 8, pc)
            self.image.write_bytes(blob)
            self.invoke(b"a", error=True)
        for offset, value in [(28, 24), (30, 24), (32, 0)]:
            blob = bytearray(self.original)
            struct.pack_into("<H", blob, offset, value)
            self.image.write_bytes(blob)
            self.invoke(b"a", error=True)
