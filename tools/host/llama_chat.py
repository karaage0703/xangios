"""Ask a loopback llama-server one question through the xangiOS chat controller."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from tools.host.transfer import run
from tools.program_table import lookup
from tools.xang import ai_panel as ai

ROOT = Path(__file__).resolve().parents[2]
HTTP = Path(__file__).with_name("llama_http.py")
REQUEST = re.compile(
    rb"XAI1 ([1-9][0-9]{0,5}) 4 ([1-9][0-9]{0,6}) ([0-9a-f]{2,1024})\n"
)
MAX_LINE = len(b"XAI1 999999 4 1048576 \n") + 1024
MAX_REPLY = 4096


def respond(args, line):
    """Handle one complete XAI1 frame. Never reflect diagnostics into a reply."""
    match = REQUEST.fullmatch(line)
    if not match:
        return b""
    ident, count, payload = match.groups()
    try:
        question = bytes.fromhex(payload.decode("ascii"))
        if int(count) > 1048576 or "\0" in question.decode("utf-8"):
            raise ValueError
        # Bound the entire HTTP exchange, including peers that trickle bytes.
        command = [
            sys.executable,
            "-I",
            "-B",
            str(HTTP),
            str(args.port),
            args.model,
            count.decode(),
            str(args.timeout),
        ]
        reply = subprocess.run(
            command,
            input=question,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=args.timeout,
            check=True,
        ).stdout
        if not 1 <= len(reply) <= MAX_REPLY or "\0" in reply.decode("utf-8"):
            raise ValueError
        status = b"0"
    except (ValueError, OSError, subprocess.SubprocessError):
        status, reply = b"1", b"error"
    return b"XAR1 " + ident + b" " + status + b" " + reply.hex().encode() + b"\n"


def event(program, state, kind, arg=0, value=0, length=0, data=b"", space=0):
    ram = state[: ai.DATA] + list(data) + [0] * space
    ram[ai.EVENT : ai.ACTION + 1] = [kind, arg, value, length, 0]
    return run(program, [], ram, ai.FUEL)


def ask(args, question):
    if not 1 <= len(question) <= 512:
        raise ValueError
    image = (ROOT / "apps/ai_panel.xsqt").read_bytes()
    start, size = lookup(image, 0)
    program = image[start : start + size]
    edit = event(program, [0] * ai.DATA, ai.SELECT, ai.LLAMA)
    waiting = event(
        program,
        edit,
        ai.SEND,
        value=args.max_tokens,
        length=len(question),
        data=question,
        space=512 - len(question) + MAX_LINE,
    )
    if waiting[ai.ACTION] != ai.TRANSMIT:
        raise ValueError
    line = bytes(waiting[ai.WIRE : ai.WIRE + waiting[ai.LENGTH]])
    reply = respond(args, line)
    if not reply.endswith(b"\n"):
        raise ValueError
    parsed = event(
        program, [0] * ai.DATA, ai.PARSE, length=len(reply) - 1, data=reply[:-1]
    )
    final = event(
        program,
        waiting,
        ai.RECEIVE,
        parsed[ai.ARG],
        parsed[ai.VALUE],
        parsed[ai.LENGTH],
    )
    if final[ai.STATE] != ai.ANSWER or final[ai.ACTION] != ai.DISPLAY:
        raise ValueError
    return bytes(parsed[ai.DATA : ai.DATA + parsed[ai.LENGTH]])


def server_options(parser):
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--model", default="muse-glimmer-1.5-30b")
    parser.add_argument("--timeout", type=int, default=600, metavar="SECONDS")


def check_server(parser, args):
    if (
        not 1 <= args.port <= 65535
        or not 1 <= args.timeout <= 86400
        or not args.model.strip()
    ):
        parser.error(
            "expected port 1..65535, timeout 1..86400 and a nonempty model name"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    server_options(parser)
    parser.add_argument("--max-tokens", type=int, default=800)
    args = parser.parse_args()
    check_server(parser, args)
    if not 1 <= args.max_tokens <= 1048576:
        parser.error("--max-tokens must be 1..1048576")
    try:
        answer = ask(args, sys.stdin.buffer.read(513))
    except (ValueError, OSError, subprocess.SubprocessError):
        sys.exit(
            "Chat failed. Check the input, server alias, output limit and timeout."
        )
    sys.stdout.buffer.write(answer + b"\n")


if __name__ == "__main__":
    main()
