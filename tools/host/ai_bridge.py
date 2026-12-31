"""Forward Tab5 USB (or stdin/stdout) frames to a loopback llama-server on POSIX."""

import argparse
import os
import sys
import termios
import tty

from tools.host.llama_chat import MAX_LINE, check_server, respond, server_options


def serve(args, source, sink):
    # Keep only the prefix of an oversized frame and discard through its LF.
    pending = b""
    while chunk := os.read(source, 4096):
        parts = chunk.split(b"\n")
        for part in parts[:-1]:
            frame = (pending + part)[:MAX_LINE] + b"\n"
            pending = b""
            reply = respond(args, frame)
            while reply:
                written = os.write(sink, reply)
                if not written:
                    raise OSError
                reply = reply[written:]
        pending = (pending + parts[-1])[:MAX_LINE]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--serial", metavar="DEVICE")
    server_options(parser)
    args = parser.parse_args()
    check_server(parser, args)
    if args.serial is None:
        serve(args, sys.stdin.fileno(), sys.stdout.fileno())
        return
    with open(
        args.serial,
        "r+b",
        buffering=0,
        opener=lambda path, flags: os.open(path, flags | os.O_NOCTTY),
    ) as port:
        fd = port.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setraw(fd, termios.TCSANOW)
            attrs = termios.tcgetattr(fd)
            attrs[2] &= ~(termios.CSTOPB | getattr(termios, "CRTSCTS", 0))
            attrs[2] |= termios.CLOCAL | termios.CREAD
            attrs[4] = attrs[5] = termios.B115200
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            serve(args, fd, fd)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)


if __name__ == "__main__":
    try:
        main()
    except (OSError, termios.error):
        sys.exit("bridge I/O error")
    except KeyboardInterrupt:
        sys.exit(130)
