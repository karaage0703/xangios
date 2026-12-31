"""Run the actual Tab5 wire codec and XSQT with the host reference loop."""

import ctypes as ct
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.xang import ai_panel as ai

ROOT = Path(__file__).resolve().parents[1]


class Reader(ct.Structure):
    _fields_ = [
        ("line", ct.c_char * 8208),
        ("used", ct.c_size_t),
        ("text", ct.c_char * 4097),
        ("id", ct.c_int),
        ("status", ct.c_int),
        ("length", ct.c_int),
    ]


class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            lib = Path(tmp) / "ai.so"
            subprocess.run(
                [
                    "cc",
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    "-shared",
                    "-fPIC",
                    "-Iadapters/arch",
                    "tools/tab5/ai.c",
                    "tools/tab5/ai.S",
                    "adapters/arch/transfer.c",
                    "tools/host/reference_loop.c",
                    "-o",
                    lib,
                ],
                cwd=ROOT,
                check=True,
            )
            cls.dll = ct.CDLL(str(lib))
        cells = ct.POINTER(ct.c_int32)
        cls.dll.ai_event.argtypes = [cells, *([ct.c_int] * 4)]
        cls.dll.ai_event.restype = ct.c_bool
        cls.dll.ai_request.argtypes = [ct.c_char_p, cells, ct.c_char_p, ct.c_int]
        cls.dll.ai_request.restype = ct.c_size_t
        cls.dll.ai_read.argtypes = [ct.POINTER(Reader), ct.c_ubyte]
        cls.dll.ai_read.restype = ct.c_bool

    def setUp(self):
        self.ram = (ct.c_int32 * 24)()
        self.reader = Reader()

    def event(self, kind, arg=0, value=0, length=0):
        return self.dll.ai_event(self.ram, kind, arg, value, length)

    def send(self, question=b"?", count=1):
        out = ct.create_string_buffer(1056)
        n = self.dll.ai_request(out, self.ram, question, count)
        return out.raw[:n]

    def read(self, data):
        r = self.reader
        results = []
        for byte in data:
            if self.dll.ai_read(ct.byref(r), byte):
                text = ct.string_at(ct.addressof(r) + Reader.text.offset, r.length)
                results.append((r.id, r.status, text))
        return results

    def test_conversation(self):
        self.assertFalse(self.send())
        for ident in (1, 2):
            self.assertTrue(self.event(ai.SELECT, ai.LLAMA))
            self.assertEqual(self.ram[ai.COUNT], 800)
            self.assertEqual(self.ram[ai.ACTION], 0)
            question = "日本語\n?".encode()
            wire = self.send(question, 128)
            self.assertEqual(wire, f"XAI1 {ident} 4 128 {question.hex()}\n".encode())
            self.assertEqual(self.ram[ai.STATE], ai.WAIT)
            self.assertFalse(self.send())
            self.assertFalse(self.event(ai.SELECT, ai.LLAMA))
            self.assertFalse(self.event(ai.RECEIVE, 99, 0, 1))
            self.assertEqual(self.ram[:3], [ai.WAIT, ai.LLAMA, ident])
            self.assertEqual(self.ram[ai.ACTION], 0)
            status = ident % 2
            reply = "答え🙂".encode()
            line = f"XAR1 {ident} {status} {reply.hex()}\n".encode()
            self.assertEqual(self.read(line[:-1]), [])
            self.assertEqual(self.read(b"\n"), [(ident, status, reply)])
            r = self.reader
            self.assertTrue(self.event(ai.RECEIVE, r.id, r.status, r.length))
            self.assertEqual(self.ram[ai.ACTION], ai.DISPLAY)
            self.assertEqual(self.ram[ai.STATE], ai.ERROR if status else ai.ANSWER)
            self.assertFalse(self.event(ai.RECEIVE, r.id, 0, 1))
            self.assertFalse(self.send())
            self.assertTrue(self.event(ai.RESET))

    def test_limits_and_recovery(self):
        for provider in (0, -1, 1, 2, 3, 5):
            self.assertFalse(self.event(ai.SELECT, provider))
        self.assertTrue(self.event(ai.SELECT, ai.LLAMA))
        for count in (0, -1, 1048577):
            self.assertFalse(self.send(count=count))
        for data in (b"", b"x" * 513, b"\xed\xa0\x80"):
            self.assertFalse(self.send(data))
        self.assertEqual(self.ram[ai.SERIAL], 0)
        self.ram[ai.SERIAL] = 999998
        self.assertEqual(
            self.send(b"z" * 512, 1048576),
            b"XAI1 999999 4 1048576 " + b"7a" * 512 + b"\n",
        )
        for status, length in ((-1, 1), (2, 1), (1, 0), (0, 4097)):
            self.assertFalse(self.event(ai.RECEIVE, 999999, status, length))
        self.assertTrue(self.event(ai.RESET))
        self.assertEqual(self.send(), b"XAI1 1 4 1 3f\n")
        self.assertFalse(self.event(ai.RECEIVE, 999999, 1, 1))
        self.assertTrue(self.event(ai.IO_ERROR))
        self.assertEqual(self.ram[ai.STATE], ai.ERROR)
        self.assertTrue(self.event(ai.RESET))
        self.assertTrue(self.send())
        self.assertTrue(self.event(ai.RECEIVE, 2, 0, 4096))

    def test_bridge(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(data["messages"][0]["content"])
                message = {"content": "東京", "role": "assistant"}
                body = json.dumps(
                    {
                        "model": data["model"],
                        "choices": [{"message": message, "finish_reason": "stop"}],
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.02,))
            thread.start()
            try:
                self.assertTrue(self.event(ai.SELECT, ai.LLAMA))
                request = self.send("日本の首都は？".encode(), 64)
                # Reject the suffix of an oversized line, then recover at LF.
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "tools.host.ai_bridge",
                        "--port",
                        str(server.server_port),
                    ],
                    cwd=ROOT,
                    input=b"log\n" + b"x" * 8192 + request + request,
                    capture_output=True,
                    timeout=10,
                    check=True,
                )
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(requests, ["日本の首都は？"])
        self.assertFalse(proc.stderr)
        self.assertEqual(self.read(proc.stdout), [(1, 0, "東京".encode())])
        self.assertTrue(self.event(ai.RECEIVE, 1, 0, self.reader.length))
        self.assertEqual(self.ram[ai.STATE], ai.ANSWER)

    def test_framing_and_utf8(self):
        for line in (
            b"XAR1 0 0 41",
            b"XAR1 1000000 0 41",
            b"XAR1 01 0 41",
            b"XAR1 1 2 41",
            b"XAR1 1  0 41",
            b"XAR1 1 0 41\r",
            b"log",
            b"XAR1 1 0 41\0",
            b"x" * 8300 + b"XAR1 1 0 41",
        ):
            self.assertEqual(self.read(line + b"\n"), [], line[:30])
        for payload in (
            b"",
            b"1",
            b"AA",
            b"gg",
            b"80",
            b"c080",
            b"eda080",
            b"e08080",
            b"f4908080",
            b"f0808080",
            b"e381",
            b"ff",
            b"00" * 4097,
        ):
            self.assertEqual(self.read(b"XAR1 1 0 " + payload + b"\n"), [])
        self.assertEqual(
            self.read(
                b"XAR1 999999 0 " + b"61" * 4096 + b"\nXAR1 1 1 00\nXAR1 1 1 42\n"
            ),
            [(999999, 0, b"a" * 4096), (1, 1, b"B")],
        )
