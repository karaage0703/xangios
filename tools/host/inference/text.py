"""Tokenize raw text or run one fixed-length generation. No implicit chat template."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.inference.models import load_model

from .pack import install
from .run import add_options, execute, resolve_context


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--encode")
    group.add_argument("--file", type=Path, help="read UTF-8 input, or - for stdin")
    group.add_argument("--decode", type=int, nargs="+")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan", type=int, metavar="COUNT", help="check shape and weight headers only"
    )
    mode.add_argument(
        "--generate",
        "--max-tokens",
        type=int,
        metavar="COUNT",
        help="decode the generated IDs to stdout",
    )
    add_options(parser)
    args = parser.parse_args()
    if args.decode is not None and (args.plan is not None or args.generate is not None):
        parser.error("generation requires --file or --encode")
    try:
        snapshot = args.snapshot.resolve()
        adapter = load_model(snapshot, args.model)
        limit = resolve_context(adapter, args.context_length)
        if args.decode is not None:
            data = ",".join(map(str, args.decode)).encode()
            mode = "decode"
        else:
            if args.file is None:
                data = args.encode.encode()
            else:
                data = (
                    sys.stdin.buffer.read()
                    if str(args.file) == "-"
                    else args.file.read_bytes()
                )
            mode = "encode" if args.generate is None else "text"
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            install([snapshot], work, args.cpu)
            count = 1 if args.generate is None else args.generate
            result = subprocess.run(
                [work / "cpu", work, mode, str(count), str(limit), args.model],
                input=data,
                env={**os.environ, "OMP_WAIT_POLICY": "passive"},
                stdout=subprocess.PIPE,
                check=True,
            )
            if args.plan is None:
                sys.stdout.buffer.write(result.stdout)
                if mode == "decode":
                    sys.stdout.buffer.write(b"\n")
            else:
                ids = list(map(int, result.stdout.replace(b",", b" ").split()))
                execute(snapshot, ids, args.plan, limit, model=args.model, plan=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
