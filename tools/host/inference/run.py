"""Prepare the selected shape and run the SUBLEQ CPU once, or print a plan."""

import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.inference.core import check_shape, checked_kernels
from tools.inference.models import ADAPTERS, load_model

from .pack import install
from .weights import bind


def add_context(parser):
    parser.add_argument(
        "--context-length",
        default=None,
        metavar="N|auto",
        help="position budget for this request (default: model configuration)",
    )


def resolve_context(adapter, option):
    if option is None:
        option = os.environ.get("XOS_CONTEXT_LENGTH")
    if option is None and adapter.context_env:
        option = os.environ.get(adapter.context_env)
    return adapter.context_limit("auto" if option is None else option)


def add_options(parser):
    add_context(parser)
    parser.add_argument(
        "--model",
        choices=["auto", *ADAPTERS],
        default="auto",
        help="require the snapshot to match this model_type",
    )
    parser.add_argument("--cpu", choices=["auto", "arm64", "portable"], default="auto")


def execute(
    snapshot,
    ids,
    outputs,
    context_length=None,
    *,
    model="auto",
    backend="auto",
    plan=False,
):
    snapshot = snapshot.resolve()
    adapter = load_model(snapshot, model)
    if not ids or min(ids) < 0 or max(ids) >= adapter.vocab:
        raise ValueError("expected a nonempty sequence of in-vocabulary IDs")
    inputs = len(ids)
    limit = resolve_context(adapter, context_length)
    length = check_shape(inputs, outputs, limit)
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        try:
            if plan:
                offsets, _ = adapter.constants()
                graph = adapter.graph(offsets, checked_kernels()).build(
                    1, adapter.capacity
                )
                bind(graph, snapshot, work / "ports")
                print(
                    f"{adapter.name}, {inputs} inputs, {outputs} outputs, {length} positions, context limit {limit}, "
                    f"{limit - inputs + 1} max outputs for this prompt, {graph.words * 4} virtual model RAM bytes; no inference"
                )
                return None
            install([snapshot], work, backend, text=False)
        except (KeyError, IndexError, TypeError, struct.error) as exc:
            raise ValueError(f"malformed weight metadata: {exc}") from exc
        result = subprocess.run(
            [work / "cpu", work, "ids", str(outputs), str(limit), model],
            env={**os.environ, "OMP_WAIT_POLICY": "passive"},
            input=",".join(map(str, ids)),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
        values = list(map(int, result.stdout.split()))
        if len(values) != outputs + 1 or not all(
            0 <= n < adapter.vocab for n in values[:-1]
        ):
            raise ValueError("invalid output from SUBLEQ CPU")
        return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("ids", help="comma-separated token IDs, or - for stdin")
    parser.add_argument("outputs", type=int)
    parser.add_argument("--plan", action="store_true")
    add_options(parser)
    args = parser.parse_args()
    raw = sys.stdin.read() if args.ids == "-" else args.ids
    try:
        ids = list(map(int, raw.split(",")))
        result = execute(
            args.snapshot.resolve(),
            ids,
            args.outputs,
            args.context_length,
            plan=args.plan,
            model=args.model,
            backend=args.cpu,
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        parser.error(str(e))
    if result is not None:
        print(" ".join(map(str, result)))


if __name__ == "__main__":
    main()
