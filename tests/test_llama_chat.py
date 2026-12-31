"""Exercise the xangiOS chat controller and loopback-only llama.cpp worker."""

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tools.host import llama_chat as chat
from tools.program_table import build
from tools.xang import ai_panel as ai
from tools.xang import emitter

ROOT = Path(__file__).resolve().parents[1]
MODEL = "muse-glimmer-1.5-30b"
PROMPT = "日本の首都は？"
REQUEST = f"XAI1 7 4 800 {PROMPT.encode().hex()}\n".encode()
ERROR = b"XAR1 7 1 6572726f72\n"
OK = f"XAR1 7 0 {'東京'.encode().hex()}\n".encode()


def result(text="東京", model=MODEL, finish="stop", **kwargs):
    message = dict(role="assistant", content=text, reasoning_content="secret", **kwargs)
    return json.dumps(
        {"model": model, "choices": [{"finish_reason": finish, "message": message}]}
    ).encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers, body))
        status, reply = self.server.replies.pop(0)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        if status == 307:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        if reply == b"delay":
            time.sleep(2)
            return
        try:
            self.wfile.write(reply)
        except OSError:
            pass  # The receiver may stop after MAX_HTTP bytes.


class LlamaChatTest(unittest.TestCase):
    def setUp(self):
        server = self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.requests, server.replies = [], []
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        self.args = Namespace(
            port=server.server_port, model=MODEL, timeout=5, max_tokens=800
        )

    def test_assembly(self):
        controller = ai.program()
        body = emitter.execute_assembler(controller, emitter.PATH.read_bytes())
        self.assertEqual(body, controller.binary())
        self.assertEqual(build([body]), (ROOT / "apps/ai_panel.xsqt").read_bytes())

    def test_chat(self):
        self.server.replies.append((200, result()))
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "tools.host.llama_chat",
                "--port",
                str(self.args.port),
            ],
            cwd=ROOT,
            env=dict(
                os.environ, OPENAI_API_KEY="secret", HTTP_PROXY="http://127.0.0.1:1"
            ),
            input=PROMPT.encode(),
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertFalse(proc.stderr)
        self.assertEqual(proc.stdout, "東京\n".encode())
        ((path, headers, body),) = self.server.requests
        self.assertEqual(path, "/v1/chat/completions")
        self.assertNotIn("Authorization", headers)
        self.assertEqual(body["messages"], [{"role": "user", "content": PROMPT}])
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(body["max_tokens"], 800)
        self.assertEqual(body["temperature"], 0)
        self.assertFalse(body["stream"])
        self.assertFalse(body["chat_template_kwargs"]["enable_thinking"])

    def test_boundaries(self):
        self.args.model = "local"
        self.args.max_tokens = 1048576
        self.server.replies.append((200, result("x" * 4096, model="local")))
        self.assertEqual(chat.ask(self.args, b"x" * 512), b"x" * 4096)
        ((_, _, body),) = self.server.requests
        self.assertEqual((body["max_tokens"], body["model"]), (1048576, "local"))

    def test_question_and_frame_rejection(self):
        for question in (b"", b"a" * 513, b"a\0", b"\xed\xa0\x80", b"\xff"):
            with self.assertRaises(ValueError):
                chat.ask(self.args, question)
        for count in (0, 1048577):
            self.args.max_tokens = count
            with self.assertRaises(ValueError):
                chat.ask(self.args, b"?")
        for invalid in (b" 3 800 ", b" 4 0 ", b" 4 1048577 "):
            self.assertNotIn(
                b" 0 ", chat.respond(self.args, REQUEST.replace(b" 4 800 ", invalid))
            )
        self.assertFalse(self.server.requests)

    def test_reject_stale_invalid_or_failed_reply(self):
        for reply in (
            OK,
            ERROR.replace(b"7", b"1", 1),
            b"XAR1 1 0 ffff\n",
            b"XAR1 1 0 00\n",
        ):
            with (
                patch.object(chat, "respond", return_value=reply),
                self.assertRaises(ValueError),
            ):
                chat.ask(self.args, b"?")

    def test_refusal_and_recovery(self):
        bad = [
            (307, b"secret"),
            (503, b"secret"),
            (200, b"{"),
            (200, b"[]"),
            (200, b" " * 131072 + result()),
            (200, result("x" * 4097)),
            (200, result(model="other")),
            (200, result(finish="length")),
            (200, result(tool_calls=[{}])),
            (200, result(" ")),
            (200, result(None)),
            (200, result("a\0b")),
        ]
        self.server.replies.extend([*bad, (200, result())])
        for _ in bad:
            self.assertEqual(chat.respond(self.args, REQUEST), ERROR)
        self.assertEqual(chat.respond(self.args, REQUEST), OK)
        self.assertEqual(len(self.server.requests), len(bad) + 1)

    def test_deadline(self):
        self.server.replies.extend([(200, b"delay"), (200, result())])
        self.args.timeout = 1
        self.assertEqual(chat.respond(self.args, REQUEST), ERROR)
        self.assertEqual(chat.respond(self.args, REQUEST), OK)


if __name__ == "__main__":
    unittest.main()
