"""Exercise the CLI with real loopback requests and temporary app/state files."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from struct import pack, pack_into

from tools.host import ROOT
from tools.host.personal import App


class Personal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "sample"
        self.directory.mkdir()
        self.store = self.directory / "state"
        (self.directory / "program.bin").write_bytes(pack("<IHHH", 1, 21, 5, 1))
        (self.directory / "panel.bin").write_bytes(bytes(2560))
        (self.directory / "app.json").write_text("invalid")
        (self.directory / "index.html").write_text("hello")
        (self.directory / "app.js").write_text("start()")

    def start(self, *args):
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "tools.host.personal",
                self.directory,
                "--state-dir",
                self.store,
                *args,
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            text=True,
        )

        def stop():
            proc.terminate()
            proc.wait(timeout=5)
            proc.stdout.close()

        self.addCleanup(stop)
        line = proc.stdout.readline()
        self.assertRegex(line, r"^Open http://127\.0\.0\.1:[0-9]+/\n$")
        return int(line.split(":")[-1].strip("/\n")), proc

    def request(self, port, path="/api/state", body=None, **headers):
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            headers.setdefault("Origin", f"http://127.0.0.1:{port}")
        conn.request("GET" if body is None else "POST", path, body, headers)
        response = conn.getresponse()
        self.assertIn(
            "frame-ancestors 'none'", response.getheader("Content-Security-Policy")
        )
        data = response.read()
        if response.headers.get_content_type() == "application/json":
            data = json.loads(data)
        return response.status, data

    def key(self, port, state, action):
        return self.request(
            port,
            "/api/key",
            json.dumps({"action": action, "revision": state["revision"]}),
        )

    def test_raw_panel(self):
        from tools.program_table import body

        # Expose the frame unmodified, except for a copy of cell 21 in cell 5.
        raw = body(pack("<I6H", 2, 21, 23, 1, 23, 5, 2))
        (self.directory / "program.bin").write_bytes(raw)
        (self.directory / "panel.bin").write_bytes(bytes(2560))
        (self.directory / "app.json").unlink()
        port, _ = self.start("--panel")
        self.assertNotEqual(self.request(port, "/")[1], b"hello")
        self.assertEqual(self.request(port, "/panel.bin"), (200, bytes(2560)))
        _, state = self.request(port)
        for action in [
            0,
            [0, 0],
            [True, 0, 1],
            [0, 0, -2],
            [0, 0, 0x110000],
            [90, 0, 0],
            [0, 160, 0],
        ]:
            self.assertEqual(self.key(port, state, action)[0], 400)
        status, result = self.key(port, state, [89, 159, 0x10FFFF])
        self.assertEqual(status, 200)
        self.assertEqual(result["cells"][19:22], [89, 159, 0x10FFFF])
        self.assertEqual(result["cells"][5], 0x10FFFF)
        self.assertEqual(self.key(port, state, [0, 0, 0])[0], 409)

    def tile_program(self):
        # Copy each input to a draw slot via scratch cell 23 on every frame.
        ops = []
        for src, dst in ((19, 3), (20, 4), (21, 17)):
            ops.extend([(23, 23), (src, 23), (dst, dst), (23, dst)])
        code = b"".join(pack("<3H", a, b, i) for i, (a, b) in enumerate(ops, 1))
        (self.directory / "program.bin").write_bytes(pack("<I", len(ops)) + code)

        art = bytearray(2562)
        pack_into("<H", art, 2, 0xFFFF)
        art[-1] = 1
        # Overlapping pixels at the bottom right, then malformed entries.
        for tile in (1, 2, 3, 4, 5, 6, 7, 256):
            pack_into("<4BI", art, 512 + 8 * (tile - 1), 89, 159, 1, 1, 2560 + tile % 2)
        malformed = [
            (89, 159, 2, 1, 2560),
            (89, 159, 1, 2, 2560),
            (0, 0, 1, 1, 2559),
            (0, 0, 2, 1, 2561),
        ]
        for tile, rect in enumerate(malformed, 8):
            pack_into("<4BI", art, 512 + 8 * (tile - 1), *rect)
        (self.directory / "panel.bin").write_bytes(art)

    def test_tile_order_and_resume(self):
        self.tile_program()
        port, proc = self.start()
        _, state = self.request(port)
        self.assertEqual(state["tiles"], [])
        for action, expected in [
            ([1, 2, 1], [2, 1]),
            ([0, 2, 256], [1, 2, 256]),
            ([0, 0, 0], [1, 2, 256]),
        ]:
            status, state = self.key(port, state, action)
            self.assertEqual(status, 200)
            self.assertEqual(state["tiles"], expected)
        self.assertEqual([state["cells"][i] for i in (3, 4, 17)], [0, 0, 0])
        proc.terminate()
        proc.wait(timeout=5)
        other, _ = self.start("--cpu", "rv32i")
        self.assertEqual(self.request(other), (200, dict(state, cpu="rv32i")))

    def test_invalid_tile_does_not_commit(self):
        self.tile_program()
        app = App(self.directory, "arm64", self.store)
        state = app.update([1, 0, 0])
        saved = app.path.read_bytes()
        port, _ = self.start()
        for tile in (-1, 257, 8, 9, 10, 11, 12):
            with self.subTest(tile=tile):
                action = [2, 0, tile]
                with self.assertRaises(ValueError):
                    app.update(action, state["revision"])
                self.assertEqual(self.key(port, state, action)[0], 500)
                self.assertEqual(app.path.read_bytes(), saved)
                self.assertEqual(self.request(port), (200, state))

    def test_v1_tiles(self):
        self.tile_program()
        app = App(self.directory, "arm64", self.store)
        cells = app.update()["cells"]
        cells[3:5] = [1, 2]

        def write_v1(last):
            cells[13:18] = [3, 4, 5, 6, last]
            payload = bytes(16) + pack("<24i", *cells)
            raw = hashlib.sha256(app.identity + payload).digest() + payload
            app.path.write_bytes(raw)
            return raw

        legacy = write_v1(7)
        resumed = App(self.directory, "rv32i", self.store)
        state = resumed.update()
        self.assertEqual(state["tiles"], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(app.path.read_bytes(), legacy)
        # The sample clears slots 3, 4 and 17 but redraws slots 13 through 16.
        next_frame = resumed.update([0, 0, 0], state["revision"])
        self.assertEqual(next_frame["cells"][13:18], [3, 4, 5, 6, 0])
        self.assertEqual(app.update()["tiles"], [1, 2, 7, 3, 4, 5, 6])

        raw = write_v1(257)
        with self.assertRaises(ValueError):
            App(self.directory, "rv32i", self.store)
        self.assertEqual(app.path.read_bytes(), raw)

    def test_concurrent(self):
        with ThreadPoolExecutor(2) as pool:
            ports = [p for p, _ in pool.map(lambda _: self.start(), range(2))]
            _, state = self.request(ports[0])
            self.assertEqual(self.request(ports[1]), (200, state))
            results = dict(pool.map(lambda p: self.key(p, state, [0, 0, 6]), ports))
        self.assertEqual(set(results), {200, 409})
        self.assertNotIn("cells", results[409])
        self.assertEqual(results[200]["cells"][5], -6)
        for port in ports:
            self.assertEqual(self.request(port), (200, results[200]))

    def test_http(self):
        port, _ = self.start()
        for route, name in (
            ("/", "index.html"),
            ("/app.js", "app.js"),
            ("/style.css", "style.css"),
        ):
            self.assertEqual(
                self.request(port, route),
                (200, (ROOT / "tools/host/panel" / name).read_bytes()),
            )
        for path in (
            "/program.bin",
            "/app.json",
            "//app.js",
            "/../index.html",
            "/%2e%2e/app.js",
        ):
            self.assertEqual(self.request(port, path)[0], 404)
        _, state = self.request(port)
        body = json.dumps({"action": [1, 2, 3], "revision": state["revision"]})
        for headers, status in [
            ({"Host": "other"}, 403),
            ({"Origin": "null"}, 403),
            ({"Content-Type": "text/plain"}, 415),
        ]:
            self.assertEqual(self.request(port, "/api/key", body, **headers)[0], status)
        for action in (True, -1, 14, "0", 1.0, None):
            self.assertEqual(self.key(port, state, action)[0], 400)
        for raw in ("[]", "{", '{"action":1}', b"\xff"):
            self.assertEqual(self.request(port, "/api/key", raw)[0], 400)
        self.assertEqual(self.request(port, "/api/key", " " * 1025)[0], 413)
        self.assertEqual(self.request(port), (200, state))

    def test_storage(self):
        app = App(self.directory, "arm64", self.store)
        (self.directory / "panel.bin").write_bytes(bytes(2561))
        with self.assertRaisesRegex(ValueError, "different program"):
            App(self.directory, "arm64", self.store)
        (self.directory / "panel.bin").write_bytes(bytes(2560))
        raw = app.path.read_bytes()
        broken = raw[:-1] + bytes([raw[-1] ^ 1])
        app.path.write_bytes(broken)
        with self.assertRaises(ValueError):
            App(self.directory, "arm64", self.store)
        self.assertEqual(app.path.read_bytes(), broken)

    def test_local_program(self):
        # Cell 5 subtracts the action on every press, including initial action 0.
        code = self.directory / "program.bin"
        code.write_bytes(pack("<IHHH", 1, 21, 5, 1))
        port, _ = self.start()
        _, state = self.request(port)
        self.assertEqual(state["program"], "panel")
        _, state = self.key(port, state, [0, 0, 4])
        self.assertEqual(state["cells"][5], -4)
        other, _ = self.start("--cpu", "rv32i")
        _, state = self.key(other, state, [0, 0, 7])
        self.assertEqual(state["cells"][5], -11)
        self.assertEqual(self.request(port, "/program.bin")[0], 404)
        code.write_bytes(pack("<IHHH", 1, 21, 6, 1))
        with self.assertRaisesRegex(ValueError, "different program"):
            App(self.directory, "arm64", self.store)
        code.write_bytes(pack("<IHHH", 1, 21, 5, 0))
        with self.assertRaisesRegex(ValueError, "invalid instruction"):
            App(self.directory, "arm64", self.store)

    def test_cross_cpu_resume(self):
        first, proc = self.start()
        _, state = self.request(first)
        for key in [2, 3, 11]:
            _, state = self.key(first, state, [0, 0, key])
        proc.terminate()
        proc.wait(timeout=5)
        second, _ = self.start("--cpu", "rv32i")
        self.assertEqual(self.request(second), (200, dict(state, cpu="rv32i")))
        _, state = self.key(second, state, [0, 0, 8])
        self.assertEqual(state["cells"][5], -24)

    def test_paths(self):
        bad = self.directory.parent / "bad name"
        bad.mkdir()
        with self.assertRaises(ValueError):
            App(bad, "arm64", self.store)
        for name in ("program.bin", "panel.bin"):
            path = self.directory / name
            raw = path.read_bytes()
            path.unlink()
            path.symlink_to(self.directory / "app.json")
            with self.assertRaises(OSError):
                App(self.directory, "arm64", self.store)
            path.unlink()
            path.write_bytes(raw)

    def test_no_fallback(self):
        (self.directory / "program.bin").unlink()
        with self.assertRaises(FileNotFoundError):
            App(self.directory, "arm64", self.store)
        self.assertFalse(self.store.exists())
