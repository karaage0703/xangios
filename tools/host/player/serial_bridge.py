# /// script
# dependencies = ["pyserial==3.5"]
# ///
"""Connect one USB serial port to a local or SSH-hosted xangiOS player bridge."""

import os
import select
import subprocess
import sys

import serial


def connect(port, command):
    # Opening the serial console must not reset the current game.
    with serial.Serial(
        port=None, baudrate=115200, timeout=0, write_timeout=2, exclusive=True
    ) as device:
        device.dtr = device.rts = False
        device.port = port
        device.open()
        proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        )
        try:
            # Backpressure in either direction must leave the other direction live.
            usb = device.fileno()
            tx, rx = proc.stdin.fileno(), proc.stdout.fileno()
            for fd in (usb, tx, rx):
                os.set_blocking(fd, False)
            buffers = {tx: bytearray(), usb: bytearray()}
            targets = {usb: tx, rx: usb}
            while targets or buffers[usb]:
                readers = [
                    src for src, dst in targets.items() if len(buffers[dst]) < 65536
                ]
                writers = [dst for dst, data in buffers.items() if data]
                ready, writable, _ = select.select(readers, writers, [])
                for fd in ready:
                    try:
                        block = os.read(fd, 8192)
                    except BlockingIOError:
                        continue
                    if not block:
                        if fd == usb:
                            raise OSError("USB disconnected")
                        targets.clear()
                        buffers[tx].clear()
                        break
                    buffers[targets[fd]].extend(block)
                for fd in writable:
                    if not buffers[fd]:
                        continue
                    try:
                        count = os.write(fd, buffers[fd])
                    except BlockingIOError:
                        continue
                    if not count:
                        raise OSError("Short write")
                    del buffers[fd][:count]
            raise OSError("Host disconnected")
        finally:
            proc.stdin.close()
            proc.stdout.close()
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("Usage: uv run serial_bridge.py PORT COMMAND [ARG ...]")
    try:
        connect(sys.argv[1], sys.argv[2:])
    except (serial.SerialException, OSError) as err:
        sys.exit("USB bridge stopped: " + str(err))
    except KeyboardInterrupt:
        pass
