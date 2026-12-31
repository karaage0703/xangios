"""Check the compact MMA worker against independent signed integer sums."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_cuda_lanes import GPU


@unittest.skipUnless(GPU, "requires XOS_TEST_CUDA=1")
class Integer(unittest.TestCase):
    def test_steps(self):
        self.run_layout([])

    def test_tiles(self):
        self.run_layout(["-DXOS_PROPOSALS=1"])

    def run_layout(self, flags):
        tests = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "integer"
            subprocess.run(
                [
                    "nvcc",
                    *flags,
                    "-arch=native",
                    "-std=c++17",
                    "-O3",
                    "-I",
                    tests.parent / "tools/host/inference",
                    tests / "inference_integer.cu",
                    "-o",
                    exe,
                ],
                check=True,
            )
            result = subprocess.run([exe], timeout=30, check=False)
            if result.returncode == 77:
                self.skipTest("integer MMA requires SM 8.0")
            result.check_returncode()
