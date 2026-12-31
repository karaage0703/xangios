"""Exercise the real position and history loops with a small integer payload.

This is a control and address test, not a model. Two selected layers (local
and full) read K,V at the far ends of their cache entries and sum the values
seen so far. The next ID depends on that sum. No real weights are needed.
"""

import argparse
from pathlib import Path

from tools.inference.core import HIST, POS, SCORE_OUT, check_shape, read, write
from tools.inference.kernels import kernels
from tools.inference.models.muse import HID, MIX, WINDOW, U, V
from tools.inference.models.muse import MuseGraph as Graph

from .fixture import invoke

PARTIAL = HID + 8
VALUE = HID + 9
TOTAL = HID + 10


class Probe(Graph):
    def embed(self, source):
        # Take ID[p] via the same checked addressing used for embeddings.
        self.tensor("fixture", 1)
        self.stage(
            "move",
            1,
            1,
            [read(17, source), read(0, self.tokens, 0, index=17, count=self.length)],
            [write(0, HID)],
        )

    def layer(self, layer):
        if layer not in (0, 51):
            return
        bank = self.bank(layer)
        self.stage(
            "move", 1, 1, [read(0, HID)], [bank.store(0, 0), bank.store(0, 2 * V - 1)]
        )
        self.scan(layer, bank)
        self.unary("move", U, PARTIAL if layer == 0 else TOTAL, 1)

    def pair_score(self, layer, bank):
        self.stage(
            "sum",
            1,
            1,
            [read(17, bank.past), bank.load(0, 0), bank.load(1, 2 * V - 1)],
            [write(1, VALUE)],
        )

    def seed(self):
        self.unary("move", VALUE, MIX, 1)

    def mix(self):
        self.stage("sum", 1, 1, [read(0, VALUE), read(1, MIX)], [write(1, MIX)])

    def unary(self, name, src, dst, rows, cell=0, init=None):
        # In this fixture the accumulator is one word.
        super().unary(name, src, dst, 1, cell, init)

    def project(self):
        # Nonzero outputs distinguish an untouched slot from a real prediction.
        self.stage("sum", 1, 1, [read(0, PARTIAL), read(1, PARTIAL)], [write(1, HID)])
        self.stage("difference", 1, 1, [read(0, TOTAL), read(1, HID)], [write(1, HID)])
        self.stage(
            "branch",
            1,
            1,
            [read(0, HID)],
            [
                write(2, self.tokens + 1, selector=POS, count=self.length),
                write(0, self.score),
            ],
            {2: 1, 3: 2},
        )


def expected(ids, outputs):
    # Independent prefix sums, without any compiled SUBLEQ code.
    prefix = [0]
    for x in ids:
        prefix.append(prefix[-1] + x)
    result = []
    for _ in range(outputs):
        score = 2 * (prefix[-1] - 2 * prefix[max(0, len(prefix) - 1 - WINDOW)])
        bit = 1 + int(score > 0)
        result.append(bit)
        prefix.append(prefix[-1] + bit)
    return [*result, score]


def check(cpu, inputs, outputs, ids=None):
    programs = kernels()
    graph = Probe({}, programs).build(inputs, outputs)
    if ids is None:
        ids = [(13 * i + 11) % 47 for i in range(inputs)]
    actual = run(cpu, graph, ids)
    ref = expected(ids, outputs)
    if actual != ref:
        raise AssertionError(
            (
                len(actual),
                len(ref),
                [
                    (i, x, y)
                    for i, (x, y) in enumerate(zip(actual, ref, strict=False))
                    if x != y
                ][:4],
            )
        )
    print(
        f"probe {inputs}+{outputs} length {graph.length} all {outputs} IDs and final score {actual[-1]} matched",
        flush=True,
    )


def boundary(cpu, length):
    """Touch only the endpoints, including the 64-bit offset of the last word."""
    graph = Graph({}, kernels())
    graph.layout(check_shape(length, 1))
    graph.tensor("fixture", 1)
    graph.inputs, graph.outputs = length, 1
    graph.result, graph.score = graph.tokens + length, SCORE_OUT
    bank = graph.bank(51)
    last = bank.base + (length - 1) * bank.stride + 2 * V - 1
    if last + 1 != graph.words:
        raise AssertionError("incorrect full-history bank layout")
    graph.stage("move", 1, 1, [], [write(0, POS), write(0, HIST)], {0: length - 1})
    graph.stage(
        "move", 1, 1, [read(0, graph.tokens + length - 1)], [bank.store(0, 2 * V - 1)]
    )
    graph.stage(
        "sum",
        1,
        1,
        [read(17, HIST), bank.load(0, 2 * V - 1), read(1, graph.tokens)],
        [write(0, graph.result), write(1, graph.score)],
    )
    ids = [17] * length
    ids[-1] = 41
    result = run(cpu, graph, ids)
    if result != [41, 41 + ids[0]]:
        raise AssertionError(result)
    print(
        f"{length} input IDs on stdin; last RAM address {last}; first + last verified"
    )


def run(cpu, graph, ids):
    proc = invoke(cpu, graph, ",".join(map(str, ids)))
    proc.check_returncode()
    return list(map(int, proc.stdout.split()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cpu", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--shape", nargs=2, type=int)
    mode.add_argument(
        "--boundary",
        type=int,
        metavar="INPUT_COUNT",
        help="single sparse address check without a full replay",
    )
    args = parser.parse_args()
    if args.boundary is not None:
        boundary(args.cpu, args.boundary)
        raise SystemExit(0)
    shapes = (
        [args.shape]
        if args.shape
        else [(1036, 393), (1210, 3200), (2048, 3), (5001, 3200)]
    )
    for dims in shapes:
        check(args.cpu, *dims)
