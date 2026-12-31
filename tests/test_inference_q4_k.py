"""Small synthetic Muse GGUF. No tokenizer package, model files or GPU."""

import contextlib
import io
import os
import platform
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_inference_image import tiny_bpe
from tests.test_inference_models import snapshot
from tools.host.inference import pack, q4_k
from tools.inference import split
from tools.inference.core import POS, Graph, read, write
from tools.inference.fixed import fixed_tables
from tools.inference.model import Model

KVM = platform.machine() == "aarch64" and os.access("/dev/kvm", os.R_OK | os.W_OK)


def string(s):
    return struct.pack("<Q", len(s)) + s.encode()


def block(delta=2**-13, offset=2**-13, code=2):
    return (
        struct.pack("<ee", delta, offset)
        + bytes([1, 1, 1, 1, 32, 32, 32, 32, 1, 1, 1, 1])
        + bytes([code]) * 128
    )


def fixture():
    # First output is -30 in Q13. Its low digit is 98 ('b').
    tensors = [("output.weight", (256, 1), 12, block())]
    for i in range(52):
        for axis, gain in (("q", 3.87), ("k", 1.0)):
            tensors.append(
                (
                    f"blk.{i}.attn_{axis}_norm.weight",
                    (128,),
                    0,
                    struct.pack("<f", gain) * 128,
                )
            )
    header = bytearray(struct.pack("<4sIQQ", b"GGUF", 3, len(tensors), len(q4_k.META)))
    for key, (kind, value) in q4_k.META.items():
        header += string(key) + struct.pack("<I", kind)
        if kind == 9:
            header += struct.pack("<IQ", 7, len(value)) + value
        elif kind == 8:
            header += string(value)
        else:
            header += struct.pack("<I" if kind == 4 else "<f", value)
    data = bytearray()
    for name, dims, kind, raw in tensors:
        data += bytes(-len(data) % 32)
        header += string(name) + struct.pack("<I", len(dims))
        header += struct.pack("<" + "Q" * len(dims), *dims) + struct.pack(
            "<IQ", kind, len(data)
        )
        data += raw
    return header + bytes(-len(header) % 32) + data


class Digit(Graph):
    scratch = 32

    def position(self):
        port = self.tensor("lm_head", 1, 256)
        self.stage(
            "move",
            1,
            1,
            [
                read(1, 0, port=port),
                read(0, self.rom["low", 13], port=1, index=1, count=65536),
            ],
            [write(0, 16)],
        )

    def project(self):
        self.stage(
            "move",
            1,
            1,
            [read(0, 16)],
            [
                write(0, self.tokens + 1, selector=POS, count=self.length),
                write(0, self.score),
            ],
        )


def constants():
    offsets, data = fixed_tables((13, 15))
    return offsets, data.tobytes()


class Import(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "input.gguf"
        self.source.write_bytes(fixture())
        self.out = self.root / "image"
        self.argv = [
            "pack",
            str(self.root),
            "--muse-q4-k",
            str(self.source),
            "--out",
            str(self.out),
            "--cpu",
            "portable",
        ]

    def test_header(self):
        data = fixture()

        def check(raw):
            self.source.write_bytes(raw)
            with self.source.open("rb") as f:
                q4_k.inspect(f, [("lm_head.weight", (1, 256))])

        check(data)
        dims = data.index(b"output.weight") + len("output.weight")
        for pos in (
            0,
            4,
            8,
            16,
            24,
            data.index(b"muse-glimmer"),
            dims,
            dims + 4,
            dims + 20,
            dims + 24,
            -1,
            -513,
        ):
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                broken = data.copy()
                broken[pos] ^= 1
                check(broken)
        for bad in (
            data[:-1],
            data + b"x",
            data[:24] + b"\xff" * 8,
            data.replace(b"blk.51.attn_q", b"blk.50.attn_q"),
        ):
            with self.assertRaises(ValueError):
                check(bad)
        with self.assertRaises(ValueError):
            q4_k.Header(io.BytesIO(struct.pack("<IQ", 8, 2**63))).value(9)

    def test_words(self):
        project = q4_k.converter(self.root)

        def convert(raw, name="blk.1.attn_v", shape=(1, 256)):
            dst = io.BytesIO()
            q4_k.convert(io.BytesIO(raw), dst, project, name + ".weight", shape)
            return dst.getvalue()

        # Both nibbles, packed upper scale bits and midpoint tie to even.
        raw = (
            struct.pack("<ee", 2**-16, 2**-15)
            + bytes([0x41] * 4 + [0x81] * 4 + [0x23] * 4)
            + bytes([0x73]) * 128
        )
        values = struct.unpack("<256h", convert(raw))
        self.assertEqual(values[::32], (3, 3, 3, 3, -8, 32, -8, 32))
        for axis in ("q", "k"):
            rows = b"".join(block((i + 1) * 2**-15, 0, 1) for i in range(256))
            words = struct.unpack(
                "<65536h", convert(rows, f"blk.51.attn_{axis}", (256, 256))
            )
            self.assertEqual(
                words[::256],
                tuple(
                    i + 1
                    for h in (0, 128)
                    for p in (0, 1)
                    for i in range(h + p, h + 128, 2)
                ),
            )
        self.assertEqual(
            convert(block(), "token_embd")[:2], struct.pack("<f", -30 / 8192)[2:]
        )
        self.assertEqual(
            convert(struct.pack("<f", 1.5), "blk.1.ffn_norm", (1,)), b"\x00?"
        )
        self.assertEqual(convert(block(0, 1 / 32))[:2], b"\x00\x80")
        for bad in (
            block(float("nan")),
            block(0, -1),
            block(0, 1),
            block(32640 / 32768, 0, 1),
            block()[:-1],
        ):
            with self.assertRaises(ValueError):
                convert(bad)

    def test_rom(self):
        offsets, rom = constants()
        direct = q4_k.direct_rom(offsets, rom)
        for bits in (13, 15):
            for w in (-32768, -129, -128, 0, 32639, 32640):
                hi, lo = [
                    struct.unpack_from(
                        "<i", direct, 4 * (offsets[k, bits] + (w & 65535))
                    )[0]
                    for k in ("high", "low")
                ]
                self.assertEqual((hi - 128) * 256 + lo - 128, w)
                self.assertEqual(hi >= 256, w == 32640)
        start = 4 * offsets["gain", False]
        self.assertEqual(rom[start:], direct[start:])

    def test_cli_rejections(self):
        snapshot(self.root)
        for extra, message in (
            ([], "a Muse text snapshot"),
            (["--ids-only"], "one Muse text snapshot"),
            ([str(self.root)], "one Muse text snapshot"),
            (["--muse-q4-k", str(self.source)], "only once"),
        ):
            with (
                patch.object(sys, "argv", self.argv[:1] + extra + self.argv[1:]),
                contextlib.redirect_stderr(io.StringIO()) as log,
                self.assertRaises(SystemExit) as error,
            ):
                pack.main()
            self.assertIn(message, log.getvalue())
            self.assertEqual(error.exception.code, 2)
            self.assertFalse(self.out.exists())

    def build(self, spark=False):
        model = Model(
            "muse_glimmer", 4, 262, constants, Digit, tokenizer=lambda _: tiny_bpe()
        )
        classes = bytearray([split.PUNCT]) * 0x110000
        with (
            patch.object(pack, "load_model", return_value=model),
            patch.object(split, "_classes", return_value=classes),
            patch.object(sys, "argv", self.argv + (["--spark"] if spark else [])),
        ):
            pack.main()

    def test_reject_before_compile(self):
        self.source.write_bytes(b"GGUF")
        with (
            patch.object(pack, "compile_cpu") as cc,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            self.build()
        cc.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_changed_source(self):
        bank = q4_k.prepare(self.source, [("lm_head.weight", (1, 256))])
        self.source.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "changed"):
            bank.write(self.out)
        self.assertFalse(self.out.exists())

    def test_interrupt(self):
        with (
            patch.object(pack, "compile_cpu"),
            patch.object(q4_k.os, "fsync", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.build()
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_image(self):
        self.build(KVM)
        self.source.unlink()
        self.assertEqual((self.out / "source-0").stat().st_size, 512)
        for exe in ["cpu", "spark"] if KVM else ["cpu"]:
            result = subprocess.run(
                [self.out / exe, self.out, "text", "1", "4", "auto"],
                check=False,
                input=b"a",
                capture_output=True,
                timeout=15,
                env={"OMP_NUM_THREADS": "4", "XOS_CPUS": "4", "XOS_TIMEOUT": "5"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b"b")
