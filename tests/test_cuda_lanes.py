"""Exercise XSQT workers on the portable CPU and optionally XOS_TEST_CUDA."""

import os
import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from struct import pack

from tools.host.inference.pack import compile_cpu, compile_cuda, compile_spark
from tools.inference.kernels import kernels
from tools.inference.ports import HALT, LANE, LANES, RESULT, SCORE, Assembler, Reg

WIDTH = 7
GPU = os.getenv("XOS_TEST_CUDA") == "1"
KVM = (
    GPU and platform.machine() == "aarch64" and os.access("/dev/kvm", os.R_OK | os.W_OK)
)


def build(case):
    code = kernels()
    p = Assembler({k: code[k] for k in ("move", "sum", "difference", "branch")})
    data = p.ram(0, WIDTH)
    output = p.ram(0, WIDTH)
    p.ram(0, 4)  # CLI model name
    worker, store, done = p.label(), p.label(), p.label()
    lane, width, value = Reg(LANE), Reg(LANES), p.var()

    p.launch(worker)
    p.set(Reg(RESULT), WIDTH)
    p.read(Reg(SCORE), output, WIDTH - 1)
    p.jump(HALT)

    p.mark(worker)
    p.read(value, data, lane)
    p.add(value, value, width)
    p.le(lane, WIDTH - 2, store)
    # Only the last lane takes six blocks. All others halt after five.
    if case == "spin":
        spin = p.label()
        p.mark(spin)
        p.jump(spin)
    elif case == "overflow":
        p.add(value, value, (1 << 31) - 1)
    elif case == "read":
        p.read(value, data, width)
    elif case == "write":
        p.write(output, width, value)
    elif case == "nested":
        p.launch(done)
    else:
        p.sub(value, value, 20)
    p.mark(store)
    p.write(output, lane, value)
    p.mark(done)
    p.jump(HALT)
    return p


def media(root):
    # Force a wrap past the first slice, a hit in the second slice, then
    # one worker needing both an evicted slice and a retained slice.
    p = Assembler(kernels())
    p.ram(0, WIDTH)
    out = p.ram(0, WIDTH)
    p.ram(0, 4)
    first = p.bank(2, WIDTH, offset=2)
    second = p.bank(2, WIDTH + 1, offset=2 * (WIDTH + 1))
    third = p.bank(2, WIDTH, offset=2 * (2 * WIDTH + 1))
    p.bank(2, 3 * WIDTH, offset=2)  # Capacity, never read.
    (root / "source-0").write_bytes(pack("<22H", 65535, *range(1, 22)))
    a, b = p.var(), p.var()
    for ports in ((first,), (second,), (third,), (second,), (first, second)):
        worker, done = p.label(), p.label()
        p.launch(worker)
        p.jump(done)
        p.mark(worker)
        p.read(b, out, Reg(LANE))
        for port in ports:
            p.read(a, port, Reg(LANE))
            p.add(b, a, b)
        p.write(out, Reg(LANE), b)
        p.jump(HALT)
        p.mark(done)
    p.set(Reg(RESULT), WIDTH)
    p.read(Reg(SCORE), out, WIDTH - 1)
    p.jump(HALT)
    p.save(root / "program.xsi", [0], xsqt=True)


def run_cli(binary, root, limit, **env):
    result = subprocess.run(
        [binary, root, "ids", "0", "auto"],
        check=False,
        input="1,-2,3,-4,5,-6,7",
        text=True,
        capture_output=True,
        timeout=10,
        env={**os.environ, "XOS_WATCHDOG": str(limit), **env},
    )
    return result.returncode, result.stdout, result.stderr


@unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
class ParallelLanes(unittest.TestCase):
    def test_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cpu = root / "cpu"
            compile_cpu(cpu, "portable")
            if GPU:
                if KVM:
                    compile_spark(root)
                compile_cuda(root, spark=KVM)
            env = {"XOS_GPU_LANES": str(WIDTH), "XOS_CPUS": "1", "TRACE": "1"}
            for case, limit, status in (
                ("normal", 6, 0),
                ("normal", 5, 4),
                ("overflow", 6, 3),
                ("read", 6, 3),
                ("write", 6, 3),
                ("nested", 6, 3),
            ):
                with self.subTest(case=case, limit=limit):
                    build(case).save(root / "program.xsi", xsqt=True)
                    expected = "8 5 10 3 12 1 -6 -6\n" if status == 0 else ""
                    ref = run_cli(
                        cpu,
                        root,
                        limit,
                        OMP_NUM_THREADS=str(WIDTH),
                        OMP_DYNAMIC="FALSE",
                    )
                    self.assertEqual(ref[:2], (status, expected), ref[2])
                    if GPU:
                        got = run_cli(root / "gpu", root, limit, **env)
                        self.assertEqual(got[:2], ref[:2], got[2])
                        self.assertIn("CUDA: 1 SUBLEQ dispatches, 7 lanes", got[2])
                    if KVM:
                        vm = run_cli(root / "spark-gpu", root, limit, **env)
                        self.assertEqual(vm[:2], (3 if status else 0, expected), vm[2])
                        if not status:
                            self.assertIn("CUDA: 1 SUBLEQ dispatches, 7 lanes", vm[2])
            media(root)
            ref = run_cli(
                cpu, root, 16, OMP_NUM_THREADS=str(WIDTH), OMP_DYNAMIC="FALSE"
            )
            self.assertEqual(ref[:2], (0, "41 47 53 59 65 71 77 77\n"), ref[2])
            for binary in ("gpu", "spark-gpu"):
                if not GPU or (binary == "spark-gpu" and not KVM):
                    continue
                test = run_cli(root / binary, root, 16, **env)
                self.assertEqual(test[:2], ref[:2], test[2])
                self.assertIn("CUDA: 5 SUBLEQ dispatches, 7 lanes", test[2])
                self.assertIn("CUDA: 37 medium words copied, 8 reused", test[2])
                for size in ("0", "65537"):
                    bad = run_cli(root / binary, root, 16, XOS_GPU_LANES=size)
                    self.assertNotEqual(bad[0], 0)
                    self.assertFalse(bad[1])
            if KVM:
                build("spin").save(root / "program.xsi", xsqt=True)
                vm = run_cli(root / "spark-gpu", root, 2**60, XOS_TIMEOUT="1", **env)
                self.assertEqual(vm[:2], (3, ""), vm[2])
                self.assertIn("KVM wait (1 s)", vm[2])


if __name__ == "__main__":
    unittest.main()
