"""Use a real Spark guest for each request in a single GPU process."""

import os
import subprocess
import unittest
from array import array
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory

from tests.test_cuda_lanes import KVM
from tests.test_inference_group_gpu import GROUP, ROWS, WIDTH, build
from tools.host.inference.pack import compile_cpu, compile_cuda, compile_spark, generate


def frame(data):
    return pack("<I", len(data)) + data


@unittest.skipUnless(KVM, "requires Arm64 KVM and XOS_TEST_CUDA=1")
class Resident(unittest.TestCase):
    def test_sessions(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = generate(build(False))
            (root / "predecoded.h").write_text(header)
            compile_cpu(root / "cpu", "portable")
            compile_spark(root, ["-DXOS_PREDECODE", "-iquote", root])
            compile_cuda(root, spark=True, predecode=True)
            w = array("H", ((i * 19 + 7) % 65535 for i in range(ROWS * WIDTH)))
            w[:4] = array("H", [128] * 4)
            source = root / "source-0"
            prompts = [bytes(range(256)) * (WIDTH * GROUP // 256), b"z", b"\x00\xff"]
            env = dict(os.environ, OMP_NUM_THREADS="4", XOS_GPU_LANES="128", TRACE="1")

            for key in (
                "XOS_PACK_BITS",
                "XOS_PIN_MIB",
                "XOS_RESIDENT_MIB",
                "XOS_DEVICE_MIB",
            ):
                env.pop(key, None)

            def run(data, session=True, budget="1", **settings):
                cmd = [
                    root / ("spark-gpu" if session else "cpu"),
                    root,
                    "text",
                    "1",
                    "auto",
                ]
                return subprocess.run(
                    cmd,
                    check=False,
                    input=data,
                    capture_output=True,
                    timeout=20,
                    env=dict(env, XOS_RESIDENT_MIB=budget, **settings)
                    if session
                    else env,
                )

            def install(**opts):
                opts.setdefault("compact", True)
                build(**opts).save(root / "program.xsi", [0], xsqt=True)

            big = (1 << 24) - 1
            # All 1,023 ordinary codes occur often. Add rare words at packet,
            # chunk and row boundaries, including both ends of one GPU section.
            few = array("H", ((i * 19 + 7) % 1023 for i in range(ROWS * WIDTH)))
            # Opposite near-limit activations must cancel in *each* row
            # in the valid replay case. Two positive ones must still fault.
            for row in range(ROWS):
                few[row * WIDTH : row * WIDTH + 4] = array("H", [128] * 4)
            sparse = few[:]
            for i in (15, 16, 127, 128, 255, 256, WIDTH - 1, -1):
                sparse[i] = 2048
            for row in (1, 32):
                sparse[row * WIDTH : row * WIDTH + 4] = array("H", [2048] * 4)
            wide = b"CUDA: 0 ten-bit media, 0 listed cells"
            for words, store, layout in [
                (w, {}, wide),
                (few, {}, b"CUDA: 1 ten-bit media, 0 listed cells"),
                (
                    sparse,
                    {"XOS_PACK_BITS": "10"},
                    b"CUDA: 1 ten-bit media, 16 listed cells",
                ),
                (sparse, {"XOS_PACK_BITS": "12"}, wide),
            ]:
                source.write_bytes(words.tobytes())
                for options, fast, retry in [
                    ({"change": False}, 3, 0),
                    ({"change": False, "workers": 1}, 3, 0),
                    ({"change": False, "compact": False}, 0, 0),
                    ({"change": True}, 3, 3),
                    ({"change": False, "initial": (big, -big, big, -big)}, 3, 3),
                ]:
                    with self.subTest(options=options, store=store, layout=layout):
                        install(**options)
                        # A short second request exposes any stale RAM from the first.
                        expected = b"XSR1"
                        for prompt in prompts:
                            result = run(prompt, False)
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(len(result.stdout), GROUP * ROWS * 2)
                            expected += frame(result.stdout)
                        got = run(b"".join(map(frame, [*prompts, b""])), **store)
                        self.assertEqual(got.returncode, 0, got.stderr)
                        self.assertEqual(got.stdout, expected)
                        self.assertIn(
                            f"{fast} resident scans, {retry} replays".encode(),
                            got.stderr,
                        )
                        if fast:
                            self.assertIn(layout, got.stderr)
            # A scalar scan must see new activations on every request. Check
            # both encodings with device storage and with the budget disabled.
            install(change=False, workers=1)
            source.write_bytes(sparse.tobytes())
            expected = b"XSR1" + b"".join(
                frame(run(prompt, False).stdout) for prompt in prompts
            )
            for bits in (10, 12):
                for budget in (0, 1):
                    with self.subTest(bits=bits, device_mib=budget):
                        result = run(
                            b"".join(map(frame, [*prompts, b""])),
                            XOS_PACK_BITS=str(bits),
                            XOS_DEVICE_MIB=str(budget),
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, expected)
                        used = ROWS * WIDTH * bits // 8 if budget else 0
                        self.assertIn(
                            f"CUDA: {used} device weight bytes".encode(), result.stderr
                        )
            for key, values in [
                (
                    "XOS_DEVICE_MIB",
                    ("", "1junk", "-1", "39001", "999999999999999999999"),
                ),
                ("XOS_PIN_MIB", ("1junk", "-1", "39001")),
                ("XOS_PACK_BITS", ("", "8", "10junk", "-12")),
            ]:
                for value in values:
                    with self.subTest(key=key, value=value):
                        bad = run(frame(b""), **{key: value})
                        self.assertNotEqual(bad.returncode, 0)
                        self.assertIn(key.encode(), bad.stderr)
            for invalid in (b"\x01", frame(b"abc")[:-1], pack("<I", 0xFFFFFFFF)):
                self.assertNotEqual(run(invalid).returncode, 0)
            for bad_index in [False, True]:
                if bad_index:
                    sparse[-1] = 65535
                    source.write_bytes(sparse.tobytes())
                    install(change=False)
                else:
                    # The second subtraction overflows and the final sum would fit.
                    install(change=False, initial=(big, big, -big, -big))
                self.assertNotEqual(run(b"x", False).returncode, 0)
                for bits in ("10", "12"):
                    with self.subTest(bad_index=bad_index, bits=bits):
                        got = run(frame(b"x") + frame(b""), XOS_PACK_BITS=bits)
                        self.assertNotEqual(got.returncode, 0)
                        self.assertEqual(got.stdout, b"XSR1")
                        if bits == "10":
                            self.assertIn(b"CUDA: 1 ten-bit media", got.stderr)

            # The first 2 MiB select ten bits. A different tail can exhaust the
            # list limit: repack in twelve bits only if the remaining budget fits.
            rows = 1600
            install(change=False, rows=rows)
            prefix = array("H", [0]) * (1 << 20)
            for tail, budget, media, stored, narrow in [
                (0, "2", 1, rows * WIDTH * 5 // 4 + (rows + 1) * 4, 1),
                (2048, "2", 0, 0, 0),
                (2048, "3", 1, rows * WIDTH * 3 // 2, 0),
            ]:
                with self.subTest(tail=tail, budget=budget):
                    words = prefix + array("H", [tail]) * (rows * WIDTH - len(prefix))
                    source.write_bytes(words.tobytes())
                    # The repacked size, including any change from ten
                    # to twelve bits, determines device eligibility.
                    got = run(frame(b""), budget=budget, XOS_DEVICE_MIB="2")
                    expected_bytes = rows * WIDTH * 10 // 8 if narrow else 0
                    self.assertIn(
                        f"CUDA: {expected_bytes} device weight bytes".encode(),
                        got.stderr,
                    )
                    self.assertEqual(got.returncode, 0, got.stderr)
                    self.assertEqual(got.stdout, b"XSR1")
                    self.assertIn(
                        f"CUDA: {media} resident media, {stored} packed bytes".encode(),
                        got.stderr,
                    )
                    self.assertIn(f"CUDA: {narrow} ten-bit media".encode(), got.stderr)
