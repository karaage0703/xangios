"""Exercise the actual SUBLEQ inbox and the optional local proposal interface."""

import importlib.util
import os
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tools.host.inference.pack import compile_cpu
from tools.host.inference.proposals import receive
from tools.inference.core import checked_kernels
from tools.inference.ports import HALT, RESULT, Assembler, Reg
from tools.inference.tree import Tree


class Proposals(unittest.TestCase):
    def test_socket(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b"abcdef")
            left.shutdown(socket.SHUT_WR)
            self.assertEqual(receive(right, 4), b"abcd")
            with self.assertRaises(EOFError):
                receive(right, 4)
            self.assertIsNone(receive(right, 4))

    @unittest.skipUnless(sys.platform == "linux", "Linux OpenMP host")
    def test_inbox(self):
        p = Assembler(checked_kernels())
        src, out = p.ram(0, 32), p.ram(0, 9)
        p.ram(0, 128)
        b = SimpleNamespace(
            p=p,
            ends=list(range(53)),
            width=6656,
            count=16,
            first=p.var(),
            last=p.var(),
            ram=p.ram(0, 64),
        )
        graph = SimpleNamespace(supports_draft=True, tokens=0)
        tree = Tree(b, graph, 20, 16, 128, None)
        tree.head = SimpleNamespace(p=p)
        tree.inbox = src
        p.set(b.first, 5)
        p.set(b.last, 20)
        end = p.label()
        tree.propose(None, end)
        p.mark(end)
        # Last position, depth and complete path for nodes 2 and 3.
        p.write(out, 0, b.last)
        word = p.var()
        for i, index in enumerate([34, 80, 81, 82, 35, 96, 97, 98], 1):
            p.read(word, p.tree, index)
            p.write(out, i, word)
        p.set(Reg(RESULT), 9)
        p.jump(HALT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p.save(root / "program.xsi", xsqt=True)
            compile_cpu(root / "cpu", "portable")

            def run(n=3, child=42, parent=1, rc=0):
                data = [n, 9, child, 4] + [0] * 14 + [parent, 1] + [0] * 12
                r = subprocess.run(
                    [root / "cpu", root, "ids", "0", "auto"],
                    input=",".join(map(str, data)),
                    text=True,
                    capture_output=True,
                    timeout=15,
                    check=False,
                    env=dict(os.environ, OMP_NUM_THREADS="2"),
                )
                self.assertEqual(r.returncode, rc, r.stderr)
                if rc:
                    self.assertFalse(r.stdout)
                return list(map(int, r.stdout.split()))

            self.assertEqual(run(), [8, 2, 0, 1, 2, 2, 0, 1, 3, 0])
            self.assertEqual(run(parent=0), [8, 1, 0, 2, 0, 2, 0, 1, 3, 0])
            self.assertEqual(run(n=0)[0], 5)
            self.assertEqual(run(n=2)[0], 5)
            for n in (-1, 16):
                run(n=n, rc=3)
            for tok in (-1, 128):
                run(child=tok, rc=3)
            for i in (-1, 2, 3):
                run(parent=i, rc=3)


@unittest.skipUnless(importlib.util.find_spec("torch"), "optional proposal model")
class Selector(unittest.TestCase):
    def test_bounds(self):
        from tools.host.inference.dflash import index

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.gguf"
            header = (
                struct.pack("<4sIQQQ", b"GGUF", 3, 1, 0, 1)
                + b"w"
                + struct.pack("<IQIQ", 1, 256, 12, 0)
            )
            path.write_bytes(header.ljust(64, b"\0") + bytes(143))
            with self.assertRaises(ValueError):
                index(path)
            path.write_bytes(path.read_bytes() + b"\0")
            self.assertEqual(index(path)[1]["w"], (path, (256,), 12, 64))

    def test_directory(self):
        from tools.host.inference.dflash import index

        def header(count, keys):
            return struct.pack("<4sIQQ", b"GGUF", 3, count, keys)

        key = struct.pack("<Q", 1) + b"x"
        item = key + struct.pack("<II", 4, 0)
        desc = key + struct.pack("<IQIQ", 1, 256, 12, 0)
        cases = (
            header(0, 1) + key + struct.pack("<IIQ", 9, 8, 2**20 + 1),
            header(0, 1) + key + struct.pack("<IIQ", 9, 9, 1),
            header(0, 1) + key + struct.pack("<IB", 7, 2),
            header(0, 2) + item * 2,
            header(2, 0) + desc * 2,
            header(1, 0) + desc[:-1],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "malformed.gguf"
            for i, data in enumerate(cases):
                with self.subTest(i=i), self.assertRaises(ValueError):
                    path.write_bytes(data)
                    index(path, {"output.weight"})

    def test_order(self):
        import torch

        from tools.host.inference.dflash import suggest

        ids = torch.arange(30).view(15, 2)
        scores = torch.tensor([[20.0, 0.0]] * 15)
        valid = torch.tensor(True)
        model = SimpleNamespace(
            candidates=lambda h, a: (ids, scores, torch.ones(15, 1), valid),
            w=lambda name: torch.zeros(32, 1),
        )
        tree = suggest(model, None, 31)
        self.assertEqual(tree[:15], list(range(0, 30, 2)))
        self.assertEqual(tree[15:], [0, *range(15)])
        valid.fill_(False)
        with self.assertRaises(ValueError):
            suggest(model, None, 31)
