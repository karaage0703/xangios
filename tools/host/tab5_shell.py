# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=11","pyserial==3.5"]
# ///
"""Physical input and RGB565 display adapter for a local development shell."""

import argparse
import http.client
import json
import re
import time
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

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


class Shell:
    def __init__(self, port, saved):
        self.port, self.saved = port, saved
        self.token = ""
        self.revision = saved.read_text().strip() if saved.exists() else "factory"
        self.pending = False
        self.suggest = None

    def frame(self, event):
        body = {"token": self.token, "event": event}
        if not self.token:
            body.update(provider="muse", search="off", revision=self.revision)
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=360)
        try:
            con.request(
                "POST",
                "/frame",
                json.dumps(body),
                {
                    "Content-Type": "application/json",
                    "Origin": "http://127.0.0.1:" + str(self.port),
                },
            )
            reply = con.getresponse()
            payload = reply.read(2000001)
            self.suggest = None
            if reply.status == 404 and self.token:
                self.token = ""
                return self.frame(["draw"])
            if reply.status == 204:
                if reply.getheader("X-Suggest") == "poll":
                    self.suggest = time.monotonic() + 0.22
                return None
            if reply.status != 200 or len(payload) > 2000000:
                raise ValueError(f"frame HTTP {reply.status}")
            self.token = reply.getheader("X-Terminal")
            revision = reply.getheader("X-Revision")
            if revision != self.revision:
                self.saved.write_text(revision)
                self.revision = revision
                print("version", revision, flush=True)
            self.pending = reply.getheader("X-Pending") == "1"
            if reply.getheader("X-Suggest") == "wait":
                self.suggest = time.monotonic() + 0.36
            top = int(reply.getheader("X-Input-Rect").split(",")[1])
            return top, payload
        finally:
            con.close()


DRAFTS = {1: "この画面を DOS 風にして。", 2: "/undo"}


def input_event(kind, a, b, c, seq):
    if kind == b"key" and -1 <= a <= 114 and 0 <= b <= 126:
        return ["key", a, chr(b) if b else "", bool(c)]
    if kind == b"draft" and a in DRAFTS:
        return ["key", -5, DRAFTS[a], False]
    if kind == b"tap" and c == seq and 0 <= a < 400 and 0 <= b < 740:
        return ["tap", a, b]
    if kind == b"wheel":
        return ["wheel", max(-740, min(a, 740))]
    return None


def main():
    import serial

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--version-file", type=Path, required=True)
    args = parser.parse_args()
    shell = Shell(args.port, args.version_file)
    queue = deque()
    seq = 0
    online = None
    sent = None
    last = time.monotonic()
    incoming = bytearray()
    with (
        ThreadPoolExecutor(max_workers=1) as worker,
        serial.Serial(
            args.serial, 115200, timeout=0.035, write_timeout=4, exclusive=True
        ) as dev,
    ):

        def read():
            nonlocal online, last
            incoming.extend(dev.read_until(b"\n", 160))
            if not incoming.endswith(b"\n"):
                if len(incoming) >= 160:
                    incoming.clear()
                return None
            line = bytes(incoming)
            incoming.clear()
            m = re.fullmatch(rb"XT1 ([a-z]+) (-?\d+) (-?\d+) (-?\d+)\r?\n", line)
            if not m:
                return None
            kind = m[1]
            a, b, c = map(int, m.groups()[1:])
            if kind in (b"alive", b"kbd"):
                state = b if kind == b"alive" else a
                if state != online:
                    online = state
                    print("keyboard", state, flush=True)
                dev.write(b"PING\n")
                last = time.monotonic()
                if (
                    kind == b"alive"
                    and a == 0
                    and sent is not None
                    and not queue
                    and not shell.pending
                ):
                    queue.append(["draw"])
            elif kind == b"side" and a in (0, 1):
                print("input side", "left" if a == 0 else "right", flush=True)
            elif kind in (b"ack", b"retry") and a == seq:
                return kind
            elif (event := input_event(kind, a, b, c, seq)) is not None:
                queue.append(event)
            return None

        def paint(event):
            nonlocal seq, sent
            # Long model or container calls must not stall the USB heartbeat.
            request = worker.submit(shell.frame, event)
            while not request.done():
                read()
            result = request.result()
            if result is None:
                return
            y, png = result
            state = (y, png, shell.pending)
            if state == sent and event[0] != "draw":
                return
            data = pack(png)
            seq += 1
            packet = (
                f"\nXP1 {seq} {len(data)} {y} {int(shell.pending)}\n".encode() + data
            )
            for attempt in range(3):
                dev.write(packet)
                end = time.monotonic() + 4
                while time.monotonic() < end:
                    ack = read()
                    if ack == b"ack":
                        sent = state
                        print(
                            "frame",
                            seq,
                            event[0],
                            len(data),
                            int(shell.pending),
                            flush=True,
                        )
                        return
                    if ack == b"retry":
                        break
                print("display retry", seq, attempt + 1, flush=True)
            raise TimeoutError("No acknowledgement from Tab5")

        # Wait for a live board before the first large USB transfer.
        while online is None:
            read()
            if time.monotonic() - last > 10:
                raise TimeoutError("Tab5 did not announce itself")
        paint(["draw"])
        while True:
            if shell.pending:
                paint(["poll"])
            elif queue:
                paint(queue.popleft())
            elif shell.suggest and time.monotonic() >= shell.suggest:
                paint(["suggest"])
            else:
                read()
                if online is not None and time.monotonic() - last > 14:
                    print("waiting for Tab5 heartbeat", flush=True)
                    online = None


if __name__ == "__main__":
    main()
