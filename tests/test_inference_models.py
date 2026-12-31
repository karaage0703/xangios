"""Check two independent model layouts without downloading any model files."""

import contextlib
import io
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.host.inference import pack, run
from tools.inference.cache import CacheLayout
from tools.inference.core import HERE, checked_kernels
from tools.inference.models import load_model
from tools.program_table import build


def snapshot(root, *, split=False, reverse=True):
    """A 3-symbol recurrence. ID 2 adds zero, making the prefix observable."""
    config = {
        "model_type": "xos_rnn",
        "hidden_size": 2,
        "vocab_size": 3,
        "max_position_embeddings": 65536,
    }
    (root / "config.json").write_text(json.dumps(config))
    payload = bytearray()
    tensors = {}
    for name, rows, values in [
        ("embedding", 3, [1, 0, 0, 1, 0, 0]),
        ("recurrent", 2, [0, 0.5, 0.5, 0]),
        ("lm_head", 3, [0, 1, 1, 0, 0, 0] if reverse else [1, 0, 0, 1, 0, 0]),
    ]:
        start = len(payload)
        for x in values:
            payload.extend(struct.pack("<f", x)[2:])
        tensors[name + ".weight"] = {
            "dtype": "BF16",
            "shape": [rows, 2],
            "data_offsets": [start, len(payload)],
        }
    header = json.dumps(tensors).encode()
    header += b" " * (-len(header) % 8)
    filename = "part-1.safetensors" if split else "model.safetensors"
    (root / filename).write_bytes(struct.pack("<Q", len(header)) + header + payload)
    if split:
        (root / "model.safetensors.index.json").write_text(
            json.dumps({"weight_map": dict.fromkeys(tensors, filename)})
        )


def reference(prompt, count):
    # Independent real-valued recurrence, exact for these short dyadic examples.
    x, y = 0.0, 0.0
    ids = list(prompt)
    results = []
    for pos in range(len(prompt) + count - 1):
        token = ids[pos]
        x, y = (token == 0) + y / 2, (token == 1) + x / 2
        if pos >= len(prompt) - 1:
            answer = int(x > y)
            ids.append(answer)
            results.append(answer)
    return [*results, round(max(x, y) * 65536)]


class Inference(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        snapshot(self.root)

    def infer(self, prompt, count, **options):
        with contextlib.redirect_stderr(io.StringIO()):
            return run.execute(self.root, prompt, count, **options)

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_recurrence_and_feedback(self):
        # Different prefixes ending with the same input must give different IDs.
        for prompt in ([0, 2], [1, 2], [2], [1, 0, 0]):
            self.assertEqual(
                self.infer(prompt, 6, backend="portable"), reference(prompt, 6)
            )
        snapshot(self.root, reverse=False)
        self.assertEqual(self.infer([0], 1), [0, 65536])

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_long_generation(self):
        # A simple recurrence makes every generated ID and the converged Q16 score checkable.
        self.assertEqual(
            self.infer([0, 2], 32000, context_length=65536, backend="portable"),
            [0, 1] * 16000 + [131072],
        )

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_select_and_load_shard(self):
        snapshot(self.root, split=True)
        self.assertEqual(self.infer([1, 2], 4, model="xos_rnn"), reference([1, 2], 4))
        with self.assertRaisesRegex(ValueError, "snapshot contains"):
            self.infer([0], 1, model="muse_glimmer", plan=True)
        for bad in ("other_model", None, "../../module", []):
            (self.root / "config.json").write_text(json.dumps({"model_type": bad}))
            with self.assertRaisesRegex(ValueError, "unsupported model_type"):
                load_model(self.root)

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_reject_invalid_embedding(self):
        # The first BF16 word is used by ID 0. A NaN must not silently
        # pass through ReLU or a zero multiplier as a valid activation.
        path = self.root / "model.safetensors"
        data = bytearray(path.read_bytes())
        start = 8 + struct.unpack_from("<Q", data)[0]
        struct.pack_into("<H", data, start, 0x7FC0)
        path.write_bytes(data)
        image = self.root / "image"
        image.mkdir()
        pack.install([self.root], image, backend="portable")
        result = subprocess.run(
            [image / "cpu", image, "ids", "1", "auto"],
            input=b"0",
            capture_output=True,
            check=False,
        )
        self.assertEqual((result.returncode, result.stdout), (3, b""))

    def test_context_precedence(self):
        from dataclasses import replace

        model = load_model(self.root)
        legacy = replace(model, context_env="MUSE_CONTEXT_LENGTH")
        with patch.dict(os.environ, {"MUSE_CONTEXT_LENGTH": "20"}, clear=True):
            self.assertEqual(run.resolve_context(model, None), 65536)
            self.assertEqual(run.resolve_context(legacy, None), 20)
            os.environ["XOS_CONTEXT_LENGTH"] = "30"
            self.assertEqual(run.resolve_context(legacy, None), 30)
            self.assertEqual(run.resolve_context(legacy, "40"), 40)
            self.assertEqual(run.resolve_context(legacy, "auto"), 65536)

    def test_plan_and_context(self):
        with (
            patch.object(pack, "compile_cpu") as build_cpu,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertIsNone(self.infer([0, 1], 65535, plan=True))
            self.assertIn("65536 positions", output.getvalue())
            for ids, count, limit in (
                ([0, 1], 65536, "auto"),
                ([0], 2, 1),
                ([], 1, 1),
                ([3], 1, 1),
                ([-1], 1, 1),
                ([0], 0, 1),
                ([0], 1, 65537),
                ([0], 1, "invalid"),
            ):
                with self.assertRaises(ValueError):
                    self.infer(ids, count, context_length=limit, plan=True)
            build_cpu.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_stdin_and_selection(self):
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "tools.host.inference.run",
            str(self.root),
            "-",
            "6",
        ]
        env = {**os.environ, "XOS_CONTEXT_LENGTH": "6", "MUSE_CONTEXT_LENGTH": "1"}
        rejected = subprocess.run(
            cmd, check=False, input="0,2", capture_output=True, text=True, env=env
        )
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("exceeds context 6", rejected.stderr)
        self.assertEqual(rejected.stdout, "")
        out = subprocess.run(
            [*cmd, "--context-length", "auto"],
            input="0,2\n",
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        self.assertEqual(list(map(int, out.stdout.split())), reference([0, 2], 6))

    def test_corrupt_metadata(self):
        with patch.object(pack, "compile_cpu") as build_cpu:
            weights = self.root / "model.safetensors"
            original = weights.read_bytes()
            for data in (original[:-1], original.replace(b"BF16", b"FP32"), b"short"):
                weights.write_bytes(data)
                with self.assertRaises(ValueError):
                    self.infer([0], 1)
            snapshot(self.root, split=True)
            index = self.root / "model.safetensors.index.json"
            index.write_text(index.read_text().replace("part-1", "../part-1"))
            with self.assertRaises(ValueError):
                self.infer([0], 1)
            build_cpu.assert_not_called()

    @unittest.skipUnless(
        platform.machine() in ("arm64", "aarch64"), "needs native Arm64"
    )
    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_same_arm64_and_portable(self):
        for backend in ("arm64", "portable"):
            self.assertEqual(
                self.infer([1, 0, 2], 7, backend=backend), reference([1, 0, 2], 7)
            )

    def test_shared_program_table(self):
        programs = checked_kernels()
        self.assertEqual(len(programs), 24)
        self.assertEqual(build(list(programs.values()))[:4], b"XSQT")
        self.assertEqual(
            set(HERE.iterdir()), {HERE / (name + ".bin") for name in programs}
        )

    def test_cache_regions(self):
        for flags in ((True,), (False,), (True, False, True, False, False)):
            for window in (1, 3, 5):
                layout = CacheLayout(flags, window, 8)
                for length in (1, 3, 7, 19):
                    seen = set()
                    for layer, local in enumerate(flags):
                        base, count, stride, ring = layout.region(length, layer)
                        self.assertEqual(ring, local and length > window)
                        for j in range(length - count, length):
                            for word in range(8):
                                addr = base + (j % count) * stride + word
                                self.assertNotIn(addr, seen)
                                seen.add(addr)
                    self.assertEqual(seen, set(range(layout.words(length))))
