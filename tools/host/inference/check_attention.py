"""Execute the full 32-head attention scan at the first sliding-window boundary."""

import argparse
import math
from pathlib import Path

from tools.inference.core import POS, read, write
from tools.inference.kernels import kernels
from tools.inference.models.muse import WINDOW, Q, U, V, constants
from tools.inference.models.muse import MuseGraph as Graph

from .fixture import invoke

# Projected Q, K have 13 fractional bits. V has 18. Only component zero is nonzero.
QUERY = 6
SAMPLES = {0: (8, -1), 1: (6, 1), WINDOW: (3, 0.25)}


def rounded(n, bits):
    return (-1 if n < 0 else 1) * ((abs(n) + (1 << (bits - 1))) >> bits)


def expected(local):
    lse = value = None
    for j in range(1 if local else 0, WINDOW + 1):
        key, v = SAMPLES.get(j, (0, 0))
        v = round(v * 2**18)
        q = QUERY * 8192
        if local:
            q = rounded(q * round(math.cos(WINDOW - j) * 65536), 16)
        dot = rounded(q * key * 8192, 10)
        score = rounded(dot * round(3.87 / math.sqrt(128) * 2**18), 16)
        if lse is None:
            lse, value = score, v
            continue
        diff = max(-32768, min(32768, rounded(score - lse, 7))) / 2048
        p = round(65536 / (1 + math.exp(-diff)))
        value += rounded((v - value) * p, 16)
        lse = max(lse, score) + round(math.log1p(math.exp(-abs(diff))) * 2**18)
    return value


def check(cpu):
    offsets, rom = constants()
    graph = Graph(offsets, kernels())
    graph.layout(WINDOW + 1)
    graph.inputs = graph.outputs = 1
    graph.tensor("fixture", 1)

    def init(addr, value):
        graph.stage("move", 1, 1, [], [write(0, addr)], {0: value})

    init(POS, WINDOW)
    init(Q, QUERY * 8192)
    for dst, layer in enumerate((0, 51)):
        bank = graph.bank(layer)
        for j, (key, v) in SAMPLES.items():
            init(bank.current, j % bank.count)
            graph.stage(
                "move",
                1,
                1,
                [],
                [bank.store(0, 0), bank.store(1, V)],
                {0: key * 8192, 1: round(v * 2**18)},
            )
        graph.scan(layer, bank)
        graph.stage("move", 1, 1, [read(0, U)], [write(0, dst)])
    proc = invoke(cpu, graph, "0", rom=rom)
    proc.check_returncode()
    result = list(map(int, proc.stdout.split()))
    target = [expected(True), expected(False)]
    if result != target or result[0] == result[1]:
        raise AssertionError((result, target))
    print("position", WINDOW, "local and full component zero matched", *result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cpu", type=Path)
    check(p.parse_args().cpu)
