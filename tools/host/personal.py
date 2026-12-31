"""Serve one trusted local app on loopback for development on macOS."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from struct import Struct
from threading import Lock

from unicorn import UcError

from tools.host.emulate import Loop
from tools.program_table import body

CELLS = Struct("<24i")
TILE = Struct("<4BI")
TILE_COUNT = 256
PALETTE_SIZE = 512
PIXELS = PALETTE_SIZE + TILE_COUNT * TILE.size
STATE_SIZE = 32 + 16 + CELLS.size  # digest, nonce, cells; optional tile order follows
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


def read_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"not a regular file: {path.name}")
        data = src.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"oversized file: {path.name}")
        return data


def valid_tiles(art):
    """Unused atlas entries may be empty. Check the same bounds as panel/app.js."""
    if len(art) < PIXELS:
        raise ValueError("truncated panel")
    valid = set()
    for index in range(TILE_COUNT):
        x, y, w, h, start = TILE.unpack_from(art, PALETTE_SIZE + index * TILE.size)
        fits = w > 0 and h > 0 and x + w <= 90 and y + h <= 160
        if fits and PIXELS <= start <= len(art) - w * h:
            valid.add(index + 1)
    return valid


class Conflict(Exception):
    pass


class App:
    def __init__(self, directory, cpu, state_dir):
        if directory.is_symlink() or state_dir.is_symlink():
            raise ValueError("expected real directories")
        name = directory.resolve().name
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,95}", name):
            raise ValueError("invalid app id")
        self.cpu = cpu
        self.code = body(read_file(directory / "program.bin", 4 + 6 * 65535))
        art = read_file(directory / "panel.bin", 1024 * 1024)
        self.valid_tiles = valid_tiles(art)
        identity = hashlib.sha256(f"v1:{name}:panel:".encode() + self.code).digest()
        self.identity = hashlib.sha256(identity + art).digest()
        self.assets = {"/panel.bin": ("application/octet-stream", art)}
        monitor = Path(__file__).parent / "panel"
        for route, (filename, mime) in ASSETS.items():
            self.assets[route] = mime, read_file(monitor / filename, 1024 * 1024)
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = state_dir / (name + ".state")
        self.lock = Lock()
        self.update(initialize=True)

    def accepts(self, action):
        return (
            isinstance(action, list)
            and len(action) == 3
            and all(type(v) is int for v in action)
            and 0 <= action[0] < 90
            and 0 <= action[1] < 160
            and -1 <= action[2] <= 0x10FFFF
        )

    def tile_order(self, previous, cells):
        # Tiles are fixed, opaque rectangles. The last copy of a tile covers
        # every pixel of its earlier copies, even when other tiles overlap it.
        order = dict.fromkeys(previous)
        for index in (3, 4, 13, 14, 15, 16, 17):
            tile = cells[index]
            if tile == 0:
                continue
            if tile not in self.valid_tiles:
                raise ValueError("invalid panel tile")
            order.pop(tile, None)
            order[tile] = None
        return list(order)

    def update(self, action=None, revision=None, *, initialize=False):
        # Serialize threads locally, then lock a stable inode across processes.
        fd = os.open(
            self.path.with_suffix(".lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        with os.fdopen(fd, "rb+") as lock, self.lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = read_file(self.path, STATE_SIZE + TILE_COUNT)
            except FileNotFoundError:
                if not initialize:
                    raise
                cells = [0, -1, 1] + [0] * 21
                tiles = []
                action = [0, 0, 0]
            else:
                # The checksum covers the nonce, cells and any saved tile order.
                digest = hashlib.sha256(self.identity + data[32:]).digest()
                if len(data) < STATE_SIZE or data[:32] != digest:
                    raise ValueError(
                        "damaged state or different program; check --state-dir"
                    )
                if revision is not None and revision != digest.hex():
                    raise Conflict
                cells = list(CELLS.unpack_from(data, 48))
                tiles = [b + 1 for b in data[STATE_SIZE:]]
                if tiles:
                    unique = set(tiles)
                    if len(unique) != len(tiles) or not unique <= self.valid_tiles:
                        raise ValueError("invalid saved panel")
                else:
                    # Legacy files only contain the last frame's seven outputs.
                    tiles = self.tile_order([], cells)
            if action is not None:
                if not self.accepts(action):
                    raise ValueError("invalid input")
                cells[19:22] = action
                result = Loop(self.cpu, self.code).execute(CELLS.pack(*cells))
                cells = list(CELLS.unpack(result))
                tiles = self.tile_order(tiles, cells)
                payload = os.urandom(16) + result + bytes(tile - 1 for tile in tiles)
                digest = hashlib.sha256(self.identity + payload).digest()
                self.save(digest + payload)
            return {
                "cells": cells,
                "tiles": tiles,
                "revision": digest.hex(),
                "cpu": self.cpu,
                "program": "panel",
            }

    def save(self, data):
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def reply(self, status, value, mime="application/json"):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; "
            "style-src 'self'; connect-src 'self'; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        host = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get_all("Origin")
        if self.headers.get_all("Host") != [host] or (
            (self.command == "POST" or origin is not None)
            and origin != ["http://" + host]
        ):
            return self.reply(403, {"error": "origin denied"})
        if self.requestline.split()[1] != self.path:
            return self.reply(404, {"error": "unknown route"})
        app = self.server.app
        args = {}
        if self.command == "POST":
            if self.path != "/api/key":
                return self.reply(404, {"error": "unknown route"})
            if (
                len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"
            ):
                return self.reply(415, {"error": "expected application/json"})
            lengths = self.headers.get_all("Content-Length", [])
            if (
                "Transfer-Encoding" in self.headers
                or len(lengths) != 1
                or not re.fullmatch("[0-9]{1,9}", lengths[0])
            ):
                return self.reply(400, {"error": "invalid length"})
            size = int(lengths[0])
            if size > 1024:
                return self.reply(413, {"error": "body too large"})
            try:
                raw = self.rfile.read(size)
                args = json.loads(raw.decode())
                if (
                    len(raw) != size
                    or not isinstance(args, dict)
                    or args.keys() != {"action", "revision"}
                    or not app.accepts(args["action"])
                    or not isinstance(args["revision"], str)
                    or not args["revision"]
                ):
                    raise ValueError
            except (ValueError, RecursionError):
                return self.reply(400, {"error": "invalid key request"})
        elif self.path in app.assets:
            mime, data = app.assets[self.path]
            return self.reply(200, data, mime)
        elif self.path != "/api/state":
            return self.reply(404, {"error": "unknown route"})
        try:
            state = app.update(**args)
        except Conflict:
            return self.reply(409, {"error": "reload state"})
        except (ValueError, OSError, UcError):
            return self.reply(500, {"error": "cannot load or update state"})
        self.reply(200, state)

    do_GET = do_POST = dispatch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("appdir", type=Path)
    parser.add_argument("--panel", action="store_true", help="raw panel mode (default)")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--cpu", choices=("arm64", "rv32i"), default="arm64")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".xangios")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("invalid port")
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.app = App(args.appdir, args.cpu, args.state_dir)
            url = f"http://127.0.0.1:{server.server_port}/"
            print("Open", url, flush=True)
            if args.open:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, UcError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
