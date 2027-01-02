# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=11","pyserial==3.5"]
# ///
"""Physical input and RGB565 display adapter for a local development shell."""

import argparse
import http.client
import json
import os
import re
import select
import sys
import time
import zlib
from collections import deque
from concurrent.futures import Future
from io import BytesIO
from itertools import chain
from pathlib import Path
from threading import Thread

from PIL import Image, ImageChops


def pack(data):
    with Image.open(BytesIO(data)) as im:
        if im.size != (400, 740) or im.mode != "RGB":
            raise ValueError("unexpected shell image")
        r, g, b = im.split()
        lo = ImageChops.add(
            g.point([(int(x) & 28) << 3 for x in range(256)]),
            b.point([int(x) >> 3 for x in range(256)]),
        )
        hi = ImageChops.add(
            r.point([int(x) & 248 for x in range(256)]),
            g.point([int(x) >> 5 for x in range(256)]),
        )
        return zlib.compress(Image.merge("LA", (lo, hi)).tobytes(), 2)


PROVIDERS = ("codex", "muse", "claude", "muse-cloud")


def log(*args):
    print(*args, file=sys.stderr, flush=True)


class Shell:
    def __init__(self, port, saved):
        self.port, self.saved = port, saved
        self.follow_shell = True
        self.provider = self.boot_provider = "muse"  # For older shell servers.
        self.sessions = {}
        self.launch = None
        self.token = ""
        self.revision = saved.read_text().strip() if saved and saved.exists() else "factory"
        self.pending = False
        self.suggest = None

    def post(self, path, body, timeout):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            con.request(
                "POST",
                path,
                json.dumps(body),
                {
                    "Content-Type": "application/json",
                    "Origin": f"http://127.0.0.1:{self.port}",
                },
            )
            return con
        except Exception:
            con.close()
            raise

    def switch(self):
        previous = self.provider
        self.sessions[self.provider] = self.token, self.revision
        if self.provider != "none":
            self.provider = PROVIDERS[
                (PROVIDERS.index(self.provider) + 1) % len(PROVIDERS)
            ]
        self.token, self.revision = self.sessions.get(self.provider, ("", "factory"))
        try:
            return self.frame(["poll" if self.token else "draw"], switching=True)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            log("model switch failed", exc)
            self.provider = previous
            self.token, self.revision = self.sessions[previous]
            return self.frame(["draw"], switching=True)

    def frame(self, event, switching=False):
        self.launch = self.app_name = None
        if self.port is None:
            return None
        body = {"token": self.token, "event": event}
        if not self.token:
            body.update(provider=self.provider, search="off", revision=self.revision)
            if self.follow_shell:
                body["followShell"] = True
        # Loading the matching archive may take several seconds for large apps.
        con = self.post("/frame", body, 30 if event[0] == "bind" else 360)
        try:
            reply = con.getresponse()
            payload = reply.read(2000001)
            self.suggest = None
            if reply.status == 404 and self.token:
                self.token = ""
                return self.frame(["draw"], switching)
            if reply.status == 204:
                if reply.getheader("X-Suggest") == "poll":
                    self.suggest = time.monotonic() + 0.22
                return None
            if reply.status != 200 or len(payload) > 2000000:
                raise ValueError(f"frame HTTP {reply.status}")
            if self.follow_shell:
                selected = reply.getheader("X-Shell-Model")
                if selected in (*PROVIDERS, "none"):
                    self.provider = self.boot_provider = selected
                self.follow_shell = False
            if reply.getheader("X-Switch") == "1":
                if switching:
                    raise ValueError("Repeated model switch")
                return self.switch()
            crc = reply.getheader("X-Launch")
            if crc and re.fullmatch("[0-9a-f]{8}", crc):
                self.launch = crc
                self.app_name = reply.getheader("X-App-Name")
            self.token = reply.getheader("X-Terminal")
            revision = reply.getheader("X-Revision")
            if revision != self.revision:
                if self.saved and self.provider == self.boot_provider:
                    self.saved.write_text(revision)
                self.revision = revision
                log("version", revision)
            self.pending = reply.getheader("X-Pending") == "1"
            if reply.getheader("X-Suggest") == "wait":
                self.suggest = time.monotonic() + 0.36
            top = int(reply.getheader("X-Input-Rect").split(",")[1])
            return top, payload
        finally:
            con.close()


DRAFTS = {1: "この画面を DOS 風にして。", 2: "/undo"}


def input_event(kind, a, b, c, seq):
    if kind == b"play" and (a, b, c) == (0, 0, 0):
        return ["play"]
    if kind == b"key" and -1 <= a <= 114 and 0 <= b <= 126:
        return ["key", a, chr(b) if b else "", bool(c)]
    if kind == b"draft" and a in DRAFTS:
        return ["key", -5, DRAFTS[a], False]
    if kind == b"tap" and c == seq and 0 <= a < 400 and 0 <= b < 740:
        return ["tap", a, b]
    if kind == b"wheel":
        return ["wheel", max(-740, min(a, 740))]
    return None


def lines(fd, timeout=0.035):
    """Yield complete USB lines or None so timers and HTTP replies can advance."""
    pending = bytearray()
    discard = False
    while True:
        if not select.select([fd], [], [], timeout)[0]:
            yield None
            continue
        block = os.read(fd, 8192)
        if not block:
            raise EOFError
        parts = block.split(b"\n")
        for part in parts[:-1]:
            if not discard:
                pending.extend(part)
                line = bytes(pending).removesuffix(b"\r")
                if len(line) <= 134000:
                    yield line
            pending.clear()
            discard = False
        if not discard:
            pending.extend(parts[-1])
            if len(pending) > 134001:
                pending.clear()
                discard = True
        yield None


HELP = "app NAME | tap X Y | hold X Y | drag X1 Y1 X2 Y2 | ai [goal] | stop | shell"


def commands(fd):
    """Read one host command at a time. Never wait for a partial line or echo it to USB."""
    try:
        for raw in lines(fd, 0):
            if not raw:
                yield None
                continue
            try:
                words = raw.decode().strip().split(maxsplit=1)
                name = words[0] if words else ""
                arg = words[1] if len(words) == 2 else ""
                if name == "app" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", arg):
                    yield name, arg
                    continue
                if name == "ai" and "\0" not in arg and len(raw) <= 4096:
                    yield name, arg
                    continue
                if name in ("stop", "shell") and not arg:
                    yield name, ""
                    continue
                if name in ("tap", "hold", "drag"):
                    coords = arg.split()
                    if len(coords) == (4 if name == "drag" else 2) and all(
                        re.fullmatch(r"[0-9]{1,4}", v) and int(v) < 1280 for v in coords
                    ):
                        yield name, list(map(int, coords))
                        continue
            except UnicodeError:
                pass
            log(HELP)
            yield None
    except EOFError:
        return  # The shell and the device also work without a terminal.


def read_actions(con, actions):
    try:
        with con.getresponse() as response:
            if response.status != 200:
                log("USB HTTP", response.status)
                return
            for _ in range(2):
                line = response.readline(128)
                if not re.fullmatch(rb"@ACT1(?: [0-9]{1,10}){7}\n", line):
                    return
                actions.append(line)
            # Consume the terminating HTTP chunk before closing.
            response.read(1)
    except (OSError, http.client.HTTPException) as exc:
        log("USB response", exc)
    finally:
        con.close()


def game(shell, incoming, write, *, local=False, control=None):
    # Only this loop writes actions. Returning or ending a turn drops late replies.
    actions = deque()
    bound_crc = None
    device_crc = None
    menu = False
    leaving = 0
    switch_to = goal = None
    started = time.monotonic()
    active = False
    reboot = False
    for line in incoming:
        if line == b"XT1 app 1 0 0":
            active = True
        elif line in (b"XT1 app -1 0 0", b"XT1 app 0 0 0"):
            log("app", "failed" if b"-1" in line else "closed")
            return switch_to if line == b"XT1 app 0 0 0" else None
        elif line and re.fullmatch(rb"XT1 alive [0-9]+ [01] 0", line):
            # Ignore an in-flight heartbeat. After confirmed launch only a
            # repeated boot sequence can recover a reset without app 0.
            boot = line.startswith(b"XT1 alive 0 ")
            if (not active and time.monotonic() - started > 4) or (boot and reboot):
                log("shell heartbeat resumed")
                return
            reboot = boot
        elif line == b"@MENU1":
            actions = deque()
            device_crc = bound_crc = goal = None
            local = menu = True
            if leaving and switch_to:
                write(b"XO1 " + switch_to.encode() + b"\n")
                switch_to = None
                menu = False
            leaving = 0
        elif line and line.startswith(b"@APP1"):
            # A resume also starts a new turn, even for the same app and CRC.
            actions = deque()
            device_crc = bound_crc = goal = None
            menu = False
            match = re.fullmatch(
                rb"@APP1 ([0-9a-f]{8}) ([A-Za-z0-9][A-Za-z0-9_-]{0,31})", line
            )
            if not match:
                continue
            active = True
            reboot = False
            crc, slug = match[1].decode(), match[2].decode()
            device_crc = match[1]
            log("app", slug, crc)
            # A shell launch already has the right file and may carry a goal.
            if not local and shell.launch == crc:
                bound_crc = device_crc
                continue
            local = True
            try:
                # Mount the running app on the PC without launching it twice.
                if not shell.token:
                    shell.frame(["draw"])
                shell.frame(["bind", slug, crc])
                if shell.launch == crc:
                    bound_crc = match[1]
            except Exception as exc:  # noqa: BLE001 - Optional assistance must not end manual play.
                log("app bind failed", exc)
        elif line and line.startswith((b"@XOS1 ", b"@END1 ")) and line.isascii():
            actions = deque()
            if not bound_crc or not line.startswith((b"@END1 ", b"@XOS1 " + bound_crc + b" ")):
                continue
            active = True
            reboot = False
            try:
                # Send in USB order, but never wait for inference before posting END.
                body = {"token": shell.token, "line": line.decode("ascii")}
                if goal and line.startswith(b"@XOS1 "):
                    if line.split(b" ", 5)[3:5] == [b"1", b"3"]:
                        body["goal"] = goal
                    goal = None
                con = shell.post("/usb", body, 2)
                con.sock.settimeout(36)
                Thread(target=read_actions, args=(con, actions), daemon=True).start()
            except (OSError, http.client.HTTPException) as exc:
                log("USB request", exc)
        # Consume commands only once the device has reported its foreground app.
        # This also lets a pipe issue "app NAME" and the first tap back to back.
        if leaving and time.monotonic() >= leaving:
            log("No reply to shell request")
            leaving, switch_to = 0, None
        if control and not leaving and (menu or device_crc) and (cmd := next(control, None)):
            name, arg = cmd
            if menu:
                if name in ("app", "shell"):
                    write(b"XO1 " + (arg.encode() if name == "app" else b"-") + b"\n")
                    menu = False
                else:
                    log("Choose an app with app NAME")
                continue
            if name == "ai" and (not bound_crc or shell.provider == "none"):
                log("AI needs a model and the same app on the host")
                continue
            actions = deque()
            goal = arg if name == "ai" else None
            if name in ("app", "shell"):
                switch_to = arg or None
                leaving = time.monotonic() + 5
            kind = {"tap": 1, "hold": 5, "drag": 4, "ai": 8, "stop": 9, "shell": 3, "app": 3}[name]
            coords = [0, 0, 0, 0]
            if name in ("tap", "hold"):
                coords[:2] = arg
            elif name == "drag":
                coords = arg[2:] + arg[:2]
            fields = " ".join(map(str, [kind, *coords]))
            write(b"@PC1 " + device_crc + b" " + fields.encode() + b"\n")
        while actions:
            write(actions.popleft())


def run(shell, fd, write, control=None):
    incoming = lines(fd)
    queue = deque()
    seq = 0
    online = None
    sent = None
    last = time.monotonic()

    def read():
        nonlocal online, last
        line = next(incoming)
        if not line or len(line) > 160:
            return
        if online is None and (line == b"@MENU1" or line.startswith(b"@APP1 ")):
            launch(None, True, first=line)
            return
        m = re.fullmatch(rb"XT1 ([a-z]+) (-?\d+) (-?\d+) (-?\d+)", line)
        if not m:
            return
        kind = m[1]
        a, b, c = map(int, m.groups()[1:])
        if kind in (b"alive", b"kbd"):
            state = b if kind == b"alive" else a
            if state != online:
                online = state
                log("keyboard", state)
            write(b"PING\n")
            last = time.monotonic()
            if (
                kind == b"alive"
                and a == 0
                and sent is not None
                and not queue
                and not shell.pending
            ):
                queue.append(["draw"])
        elif kind == b"local" and (a, b, c) == (0, 0, 0):
            # Let the current frame finish before the app picker takes over USB.
            if not any(item[0] == "local" for item in queue):
                queue.append(["local"])
        elif kind == b"side" and a in (0, 1):
            log("input side", "left" if a == 0 else "right")
        elif kind in (b"ack", b"retry") and a == seq:
            return kind
        elif (
            online is not None
            and (event := input_event(kind, a, b, c, seq)) is not None
        ):
            queue.append(event)

    def launch(packet, local, first=None):
        nonlocal sent, last
        while True:
            if packet:
                write(packet)
            stream = chain((first,), incoming) if first else incoming
            name = game(shell, stream, write, local=local, control=control)
            first = None
            if not name:
                break
            packet = b"XO1 " + name.encode() + b"\n"
            local = True
        queue.clear()
        queue.append(["draw"])
        sent = None
        shell.pending = False
        shell.suggest = None
        last = time.monotonic()

    def paint(event):
        nonlocal seq, sent, last
        # A lost pipe must be able to exit even during a long model call.
        request = Future()

        def fetch():
            try:
                request.set_result(shell.frame(event))
            except Exception as exc:  # noqa: BLE001 - propagate all frame errors to the USB loop
                request.set_exception(exc)

        previous = shell.provider
        Thread(target=fetch, daemon=True).start()
        while not request.done():
            read()
        result = request.result()
        if previous != shell.provider:
            queue.clear()
        if shell.launch and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", shell.app_name or ""):
            launch(f"XO1 {shell.app_name}\n".encode(), False)
            return
        if result is None:
            return
        y, png = result
        state = (y, png, shell.pending)
        if state == sent and event[0] != "draw":
            return
        data = pack(png)
        seq += 1
        packet = f"\nXP1 {seq} {len(data)} {y} {int(shell.pending)}\n".encode() + data
        for attempt in range(3):
            write(packet)
            end = time.monotonic() + 4
            while time.monotonic() < end:
                ack = read()
                if ack == b"ack":
                    sent = state
                    log("frame", seq, event[0], len(data), int(shell.pending))
                    return
                if ack == b"retry":
                    break
            log("display retry", seq, attempt + 1)
        raise TimeoutError("No acknowledgement from Tab5")

    while True:
        if online is None:
            read()
            if online is not None:
                queue.clear()
                paint(["draw"])
        elif shell.pending:
            paint(["poll"])
        elif queue:
            event = queue.popleft()
            if event[0] == "local":
                launch(b"XAL1\n", True)
            else:
                paint(event)
        elif control and (cmd := next(control, None)):
            if cmd[0] == "app":
                launch(b"XO1 " + cmd[1].encode() + b"\n", True)
            else:
                log("Choose an app with app NAME")
        elif shell.suggest and time.monotonic() >= shell.suggest:
            paint(["suggest"])
        else:
            read()
            if time.monotonic() - last > 14:
                log("waiting for Tab5 heartbeat")
                online = None
                sent = None
                queue.clear()


def stdout_write(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="--serial stdin: " + HELP)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--serial")
    mode.add_argument("--stdio", action="store_true")
    parser.add_argument("--port", type=int, help="connect to the local xangiOS shell for AI")
    parser.add_argument("--version-file", type=Path, help="remember the selected shell revision")
    args = parser.parse_args()
    shell = Shell(args.port, args.version_file)
    if args.stdio:
        try:
            run(shell, sys.stdin.fileno(), stdout_write)
        except EOFError:
            return
    else:
        import serial

        with serial.Serial(
            port=None, baudrate=115200, timeout=0, write_timeout=4, exclusive=True
        ) as dev:
            dev.dtr = dev.rts = False
            dev.port = args.serial
            dev.open()
            try:
                log(HELP)
                dev.write(b"PING\n")
                run(shell, dev.fileno(), dev.write, commands(sys.stdin.fileno()))
            except (EOFError, OSError) as exc:
                sys.exit(f"Tab5 connection stopped: {exc or 'EOF'}")


if __name__ == "__main__":
    main()
