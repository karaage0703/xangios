"""Tab5 USB bridge tests, without a board or live inference."""

import importlib.util
import json
import os
import select
import subprocess
import sys
import time
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import Mock, patch

from PIL import Image

from tools.host.tab5_shell import Shell, commands, game, input_event, pack, run


class Tab5Shell(unittest.TestCase):
    def test_host_controls(self):
        read, send = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, send)
        control = commands(read)
        os.write(send, b"app ../X\ntap -1 0\nhold 0 1280\nstop 1\n@ACT1 1\ndrag 1 2 ")
        self.assertIsNone(next(control))
        for _ in range(5):
            self.assertIsNone(next(control))
        os.write(send, b"3 4\n")
        self.assertEqual(next(control), ("drag", [1, 2, 3, 4]))

    @patch("tools.host.tab5_shell.lines")
    @patch("tools.host.tab5_shell.Thread")
    def test_host_launch_switch_and_return(self, thread, usb):
        shell = Mock(pending=False, suggest=None, launch=None, provider="muse")
        shell.frame.return_value = None
        thread.side_effect = lambda target, daemon: Mock(start=target)
        sent = []
        control = iter([
            ("app", "Touch"), ("tap", [1, 2]), ("hold", [30, 40]),
            ("drag", [5, 6, 7, 8]), ("app", "Factory"), ("shell", ""),
        ])
        usb.return_value = iter([
            b"XT1 alive 0 1 0", b"XT1 app 1 0 0", None, b"@APP1 0123abcd Touch",
            None, None, None, b"XT1 app 0 0 0", b"XT1 app 1 0 0",
            b"@APP1 00000000 Factory", b"XT1 app 0 0 0",
        ])
        with self.assertRaises(StopIteration):
            run(shell, 0, sent.append, control)
        self.assertEqual(sent, [
            b"PING\n", b"XO1 Touch\n", b"@PC1 0123abcd 1 1 2 0 0\n",
            b"@PC1 0123abcd 5 30 40 0 0\n", b"@PC1 0123abcd 4 7 8 5 6\n",
            b"@PC1 0123abcd 3 0 0 0 0\n", b"XO1 Factory\n", b"@PC1 00000000 3 0 0 0 0\n",
        ])
        shell.post.assert_not_called()

    @patch("tools.host.tab5_shell.Thread")
    def test_pc_can_start_and_cancel_ai_without_a_gesture(self, thread):
        shell = Mock(token="s", launch="0123abcd", provider="codex")
        sent = []
        control = iter([("app", "Touch"), ("ai", "赤を押す"), None, ("stop", "")])
        first = b"@XOS1 0123abcd 51 1 3 abcdef00 01"

        def incoming():
            yield b"@MENU1"
            yield b"@APP1 0123abcd Touch"
            yield first
            replies = thread.call_args.kwargs["args"][1]
            yield None
            replies.append(b"@ACT1 51 1 1 1 2 0 0\n")
            yield None
            yield b"@END1 51"
            yield b"XT1 app 0 0 0"

        game(shell, incoming(), sent.append, local=True, control=control)
        self.assertEqual(sent, [
            b"XO1 Touch\n", b"@PC1 0123abcd 8 0 0 0 0\n", b"@PC1 0123abcd 9 0 0 0 0\n"
        ])
        self.assertEqual(shell.post.call_args_list[0].args[1],
                         {"line": first.decode(), "token": "s", "goal": "赤を押す"})
        self.assertNotIn("goal", shell.post.call_args.args[1])
        for provider, crc in (("none", "0123abcd"), ("codex", "11111111")):
            shell.provider, shell.launch = provider, crc
            sent.clear()
            game(shell, [b"@APP1 0123abcd Touch", None], sent.append, local=True,
                 control=iter([("ai", ""), ("tap", [4, 2])]))
            self.assertEqual(sent, [b"@PC1 0123abcd 1 4 2 0 0\n"])

    def test_pixels(self):
        image = Image.new("RGB", (400, 740))
        for x, color in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            image.putpixel((x, 0), color)
        raw = BytesIO()
        image.save(raw, "PNG")
        data = zlib.decompress(pack(raw.getvalue()))
        self.assertEqual(len(data), 400 * 740 * 2)
        self.assertEqual(data[:6], bytes.fromhex("00 f8 e0 07 1f 00"))
        raw = BytesIO()
        image.crop((0, 0, 1, 1)).save(raw, "PNG")
        with self.assertRaises(ValueError):
            pack(raw.getvalue())

    def test_ports(self):
        self.assertEqual(input_event(b"tap", 399, 739, 9, 9), ["tap", 399, 739])
        self.assertIsNone(input_event(b"tap", 20, 30, 8, 9))
        self.assertIsNone(input_event(b"tap", 400, 30, 9, 9))
        self.assertEqual(input_event(b"key", -1, 65, 1, 0), ["key", -1, "A", True])
        self.assertEqual(input_event(b"draft", 2, 0, 0, 9), ["key", -5, "/undo", False])
        self.assertIn("DOS", input_event(b"draft", 1, 0, 0, 9)[2])
        self.assertIsNone(input_event(b"draft", 3, 0, 0, 9))
        self.assertIsNone(input_event(b"key", 115, 0, 0, 9))

    @patch("tools.host.tab5_shell.http.client.HTTPConnection")
    def test_suggest_and_resume(self, connection):
        with TemporaryDirectory() as root:
            saved = Path(root) / "revision"
            shell = Shell(19070, saved)
            frame = Mock(status=200)
            frame.read.return_value = b"data"
            frame.getheader.side_effect = {
                "X-Terminal": "session",
                "X-Revision": "revision",
                "X-Pending": "0",
                "X-Suggest": "wait",
                "X-Input-Rect": "16,445,368,64",
            }.get
            pending = Mock(status=204)
            pending.getheader.return_value = "poll"
            con = connection.return_value
            con.getresponse.side_effect = [frame, pending, Mock(status=404), frame]
            self.assertEqual(shell.frame(["draw"]), (445, b"data"))
            self.assertIsNotNone(shell.suggest)
            self.assertEqual(saved.read_text(), "revision")
            self.assertIsNone(shell.frame(["suggest"]))
            self.assertIsNotNone(shell.suggest)
            # A lost session can safely redraw but must never replay Enter.
            shell.frame(["key", 13, "", False])
            self.assertIn('["draw"]', con.request.call_args.args[2])
            self.assertIn('"provider": "muse"', con.request.call_args.args[2])
            self.assertEqual(Shell(19070, saved).revision, "revision")

    @patch("tools.host.tab5_shell.http.client.HTTPConnection")
    def test_follow_shell_on_first_boot(self, connection):
        con = connection.return_value
        frame = Mock(status=200)
        frame.read.return_value = b"data"
        frame.getheader.side_effect = {
            "X-Terminal": "selected",
            "X-Revision": "factory",
            "X-Shell-Model": "claude",
            "X-Input-Rect": "0,445,0,0",
        }.get
        with TemporaryDirectory() as root:
            shell = Shell(49170, Path(root) / "revision")
            con.getresponse.return_value = frame
            shell.frame(["draw"])
            self.assertTrue(json.loads(con.request.call_args.args[2])["followShell"])
            self.assertEqual(shell.provider, "claude")
            shell.frame(["play"])
            self.assertEqual(json.loads(con.request.call_args.args[2]),
                             {"event": ["play"], "token": "selected"})

    @patch("tools.host.tab5_shell.http.client.HTTPConnection")
    def test_switch_sessions(self, connection):
        def frame(name, switch="0"):
            reply = Mock(status=200)
            reply.read.return_value = b"data"
            reply.getheader.side_effect = {
                "X-Terminal": name,
                "X-Revision": name + "-revision",
                "X-Switch": switch,
                "X-Input-Rect": "0,445,0,0",
                "X-Launch": "deadBEEF",
            }.get
            return reply

        con = connection.return_value
        with TemporaryDirectory() as root:
            saved = Path(root) / "version"
            shell = Shell(19070, saved)
            con.getresponse.return_value = frame("first")
            shell.frame(["draw"])
            self.assertIsNone(shell.launch)
            for name in ("claude", "muse-cloud", "codex", "first"):
                con.getresponse.side_effect = [frame("ignored", "1"), frame(name)]
                shell.frame(["key", 13, "", False])
                body = json.loads(con.request.call_args.args[2])
                if name == "first":
                    self.assertEqual(body, {"token": "first", "event": ["poll"]})
                else:
                    self.assertEqual(body["provider"], name)
                    self.assertEqual(body["token"], "")
                    self.assertEqual(body["event"], ["draw"])
            self.assertEqual(saved.read_text(), "first-revision")
            con.getresponse.side_effect = [
                frame("ignored", "1"),
                Mock(status=404),
                frame("fresh"),
            ]
            shell.frame(["tap", 5, 5])
            self.assertEqual(shell.provider, "claude")
            self.assertEqual(shell.token, "fresh")
            self.assertEqual(
                json.loads(con.request.call_args.args[2])["event"], ["draw"]
            )

    @patch("tools.host.tab5_shell.Thread")
    def test_local_selection_discards_late_actions(self, thread):
        shell = Mock(token="same", launch="0123abcd")
        write = Mock()

        def incoming():
            yield b"@APP1 0123abcd Demo1"
            yield b"@XOS1 0123abcd 50 1 1 abcdef00 01"
            thread.assert_called_once()
            old = thread.call_args.kwargs["args"][1]
            yield b"@APP1 0123abcd Demo1"
            old.append(b"@ACT1 50 1 2 0 0 0 0\n")
            yield None
            yield b"@XOS1 deadbeef 51 1 1 abcdef00 01"
            yield b"XT1 app 0 0 0"

        game(shell, incoming(), write, local=True)
        self.assertEqual(shell.frame.call_count, 2)
        shell.post.assert_called_once()
        write.assert_not_called()

    def test_local_bind_failure_keeps_manual_play(self):
        select_app = b"@APP1 0123abcd Demo1"
        for selection, launch, error in [
            (select_app, "deadbeef", None),
            (select_app, None, None),
            (select_app, "0123abcd", ValueError("no AI")),
            (select_app, None, TimeoutError()),
            (b"@APP1 0123ABCD Demo1", "0123abcd", None),
            (select_app + b".xaz", "0123abcd", None),
            (select_app + b"x" * 28, "0123abcd", None),
        ]:
            with self.subTest(selection=selection, launch=launch, error=error):
                shell = Mock(launch="0123abcd")
                write = Mock()

                incoming = iter([
                    selection, b"@XOS1 0123abcd 50 1 1 abcdef00 01",
                    b"@END1 50", b"XT1 app 0 0 0", b"after",
                ])

                def selections(shell, launch, error, incoming):
                    yield select_app
                    shell.launch = launch
                    shell.frame.side_effect = error
                    yield from incoming

                game(shell, selections(shell, launch, error, incoming), write, local=True)
                self.assertEqual(next(incoming), b"after")
                self.assertEqual(shell.frame.call_count, 2 if selection == select_app else 1)
                shell.post.assert_not_called()
                write.assert_not_called()

    def test_stdio_game(self):
        raw = BytesIO()
        Image.new("RGB", (400, 740)).save(raw, "PNG")
        requests = []
        ended = Event()
        release = Event()
        ack = b"@ACT1 50 1 8 0 0 0 0\n"
        action = b"@ACT1 50 1 2 0 0 0 0\n"

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers["Origin"], body))
                self.send_response(200)
                if self.path == "/frame":
                    self.send_header("X-Terminal", "same")
                    self.send_header("X-Revision", "v1")
                    self.send_header("X-Input-Rect", "0,445,0,0")
                    if body["event"] in (["play"], ["bind", "Demo1", "0123abcd"]):
                        self.send_header("X-Launch", "0123abcd")
                        self.send_header("X-App-Name", "Demo1")
                    self.send_header("Content-Length", str(raw.tell()))
                    self.end_headers()
                    self.wfile.write(raw.getvalue())
                elif body["line"].startswith("@END1 "):
                    ended.set()
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for data in (ack, action):
                        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
                        if data == ack:
                            release.wait(4)
                    self.wfile.write(b"0\r\n\r\n")

        with (
            ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
            TemporaryDirectory() as root,
        ):
            Thread(target=server.serve_forever, daemon=True).start()
            port = server.server_port
            cmd = [
                sys.executable,
                "tools/host/tab5_shell.py",
                "--stdio",
                "--port",
                str(port),
                "--version-file",
                str(Path(root) / "version"),
            ]
            with subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
            ) as proc:

                def receive(size=None):
                    data = bytearray()
                    while len(data) < size if size else not data.endswith(b"\n"):
                        self.assertTrue(
                            select.select([proc.stdout], [], [], 3)[0], data[:80]
                        )
                        block = proc.stdout.read(size - len(data) if size else 1)
                        self.assertTrue(block)
                        data.extend(block)
                    return bytes(data)

                def display(seq):
                    self.assertEqual(receive(), b"\n")
                    header = receive().split()
                    self.assertEqual(header[:2], [b"XP1", str(seq).encode()])
                    self.assertEqual(
                        len(zlib.decompress(receive(int(header[2])))), 592000
                    )
                    proc.stdin.write(f"XT1 ack {seq} 0 0\n".encode())

                try:
                    proc.stdin.write(b"@XOS1 stale\nXT1 alive 0 1 0\n")
                    self.assertEqual(receive(), b"PING\n")
                    display(1)
                    proc.stdin.write(b"XT1 play 0 0 0\n")
                    self.assertEqual(receive(), b"XO1 Demo1\n")
                    proc.stdin.write(b"XT1 app -1 0 0\n")
                    display(2)
                    proc.stdin.write(b"XT1 play 0 0 0\n")
                    self.assertEqual(receive(), b"XO1 Demo1\n")
                    proc.stdin.write(
                        b"XT1 app 1 0 0\nXT1 alive 0 0 0\nXT1 play 0 0 0\n"
                        b"@APP1 0123abcd Demo1\n"
                    )
                    line = b"@XOS1 0123abcd 50 1 1 abcdef00 " + b"01" * 65000
                    proc.stdin.write(line + b"\r\n")
                    self.assertEqual(receive(), ack)
                    release.set()
                    self.assertEqual(receive(), action)
                    release.clear()
                    proc.stdin.write(b"@XOS1 0123abcd second\n")
                    self.assertEqual(receive(), ack)
                    proc.stdin.write(b"@END1 50\nXT1 app 0 0 0\n")
                    self.assertTrue(ended.wait(2))
                    display(3)
                    proc.stdin.write(b"XT1 local 0 0 0\n")
                    self.assertEqual(receive(), b"XAL1\n")
                    proc.stdin.write(b"XT1 app 1 0 0\n@XOS1 manual\nXT1 app 0 0 0\n")
                    display(4)
                    proc.stdin.write(b"XT1 local 0 0 0\n")
                    self.assertEqual(receive(), b"XAL1\n")
                    ended.clear()
                    proc.stdin.write(b"XT1 app 1 0 0\n@APP1 0123abcd Demo1\n" + line + b"\n")
                    self.assertEqual(receive(), ack)
                    proc.stdin.write(b"@END1 50\nXT1 app 0 0 0\n")
                    self.assertTrue(ended.wait(2))
                    display(5)
                    release.set()
                    proc.stdin.write(b"@END1 stale\nXT1 alive 3 1 0\n")
                    self.assertEqual(receive(), b"PING\n")
                    self.assertFalse(select.select([proc.stdout], [], [], 0.15)[0])
                    proc.stdin.close()
                    self.assertEqual(proc.wait(2), 0)
                finally:
                    release.set()
                    if proc.poll() is None:
                        proc.kill()
                    server.shutdown()
            self.assertEqual(requests[0][2]["provider"], "muse")
            for _, origin, body in requests[1:]:
                self.assertEqual(origin, f"http://127.0.0.1:{port}")
                self.assertEqual(body["token"], "same")
            self.assertEqual(
                [b["line"] for path, _, b in requests if path == "/usb"],
                [line.decode(), "@XOS1 0123abcd second", "@END1 50", line.decode(), "@END1 50"],
            )
            self.assertEqual(
                [b["event"] for path, _, b in requests if path == "/frame"],
                [["draw"], ["play"], ["draw"], ["play"], ["draw"], ["draw"],
                 ["bind", "Demo1", "0123abcd"], ["draw"]],
            )

    @unittest.skipUnless(importlib.util.find_spec("serial"), "requires pyserial")
    def test_serial_bridge_raw(self):
        # A binary child greeting proves that the port is open before writing.
        command = [
            sys.executable,
            "tools/host/player/serial_bridge.py",
            None,
            sys.executable,
            "-c",
            (
                "import sys; sys.stdout.buffer.write(b'\\x00ready'); sys.stdout.flush(); "
                "data=sys.stdin.buffer.read(131072); sys.stdout.buffer.write(data)"
            ),
        ]
        master, slave = os.openpty()
        command[2] = os.ttyname(slave)
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as proc:
            try:
                os.set_blocking(master, False)

                def read(size):
                    result = bytearray()
                    while len(result) < size:
                        self.assertTrue(select.select([master], [], [], 3)[0])
                        result.extend(os.read(master, size - len(result)))
                    return bytes(result)

                self.assertEqual(read(6), b"\0ready")
                payload = bytes(range(256)) * 512
                left = memoryview(payload)
                while left:
                    self.assertTrue(select.select([], [master], [], 3)[1])
                    left = left[os.write(master, left) :]
                self.assertEqual(read(len(payload)), payload)
                self.assertEqual(proc.wait(3), 1)
                self.assertIn(b"Host disconnected", proc.stderr.read())
                self.assertEqual(proc.stdout.read(), b"")
            finally:
                if proc.poll() is None:
                    proc.kill()

    @unittest.skipUnless(importlib.util.find_spec("serial"), "requires pyserial")
    def test_mac_terminal_controls_without_server(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)
        command = [sys.executable, "tools/host/tab5_shell.py", "--serial", os.ttyname(slave)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            def expect(data):
                received = b""
                while len(received) < len(data):
                    self.assertTrue(select.select([master], [], [], 3)[0], received)
                    received += os.read(master, len(data) - len(received))
                self.assertEqual(received, data)

            try:
                expect(b"PING\n")
                # Reconnect to an already running app. Never reset the board.
                os.write(master, b"@APP1 0123abcd Touch\n")
                proc.stdin.write(b"tap 20 40\napp Factory\nhold 81 20\n")
                proc.stdin.flush()
                expect(b"@PC1 0123abcd 1 20 40 0 0\n@PC1 0123abcd 3 0 0 0 0\n")
                os.write(master, b"XT1 app 0 0 0\n")
                expect(b"XO1 Factory\n")
                os.write(master, b"XT1 app 1 0 0\n@APP1 12345678 Factory\n")
                expect(b"@PC1 12345678 5 81 20 0 0\n")
                proc.stdin.write(b"shell\n")
                proc.stdin.flush()
                expect(b"@PC1 12345678 3 0 0 0 0\n")
                os.write(master, b"XT1 app 0 0 0\nXT1 alive 0 0 0\n")
                expect(b"PING\n")
                proc.stdin.write(b"app Touch\n")
                proc.stdin.flush()
                expect(b"XO1 Touch\n")
            finally:
                proc.terminate()

    @unittest.skipUnless(importlib.util.find_spec("serial"), "requires pyserial")
    def test_serial_disconnect_and_reopen(self):
        import termios

        with TemporaryDirectory() as root:
            for _ in range(2):
                master, slave = os.openpty()
                self.addCleanup(os.close, slave)
                command = [
                    sys.executable,
                    "tools/host/tab5_shell.py",
                    "--serial",
                    os.ttyname(slave),
                    "--port",
                    "1",
                    "--version-file",
                    str(Path(root) / "version"),
                ]
                with subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                ) as proc:
                    try:
                        deadline = time.monotonic() + 3
                        while termios.tcgetattr(slave)[3] & termios.ICANON:
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(0.01)
                        self.assertTrue(select.select([master], [], [], 2)[0])
                        self.assertEqual(os.read(master, 5), b"PING\n")
                        os.write(master, b"@XOS1 old\n")
                        self.assertFalse(select.select([master], [], [], 0.1)[0])
                        os.close(master)
                        self.assertEqual(proc.wait(2), 1)
                        self.assertIn(b"Tab5 connection stopped", proc.stderr.read())
                        self.assertEqual(proc.stdout.read(), b"")
                    finally:
                        if proc.poll() is None:
                            proc.kill()
