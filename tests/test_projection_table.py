"""Check lookup table lifetimes along both sides of every Muse branch."""

import unittest
from collections import deque
from struct import unpack_from

from tools.inference.models.muse import FF, HEADS, TABLE, H, U, W, X, compile_graph


def check_table(g):
    edges = {}
    for i, _, key in g.fixups:
        edges.setdefault(i, set()).add(g.labels[key])
    active = deque([(0, None)])
    seen = set()
    folds, digits = set(), set()
    while active:
        pos, live = active.popleft()
        if pos >= len(g.stages) or (pos, live) in seen:
            continue
        seen.add((pos, live))
        data = g.stages[pos]
        slot, n, m, ni, no, every, jump = unpack_from("<7i", data)
        name = g.names[slot]
        assert (jump >= 0) == (pos in edges)
        writes = [unpack_from("<7i", data, 124 + ni * 32 + i * 28) for i in range(no)]
        if name == "digits":
            _, port, base, stride, step, index, _, _ = unpack_from("<8i", data, 124)
            assert port == 0 and ni == 1 and stride == 1 and step == 0 and index == -1
            assert m == 128 and every
            assert writes == [
                (2, TABLE + 127, 256, -1, -1, 0, 1),
                (3, TABLE + 128, 256, 1, -1, 0, 1),
            ]
            live = (base, n)
            digits.add(pos)
        elif name == "fold":
            # Input vectors of the three distinct widths in this adapter.
            expected = {H: X, HEADS: U, FF: W}[m]
            if live != (expected, m):
                raise AssertionError(
                    f"stale table at {pos}: {live}, expected {(expected, m)}"
                )
            folds.add(pos)
        if name != "digits" and live:
            base, count = live
            for _, start, step, delta, _, choices, scale in writes:
                assert min(step, delta, scale) >= 0
                end = (
                    start
                    + step * (n - 1)
                    + delta * (m - 1 if every else 0)
                    + max(0, choices - 1) * scale
                )
                if (start < base + count and end >= base) or (
                    start < TABLE + 256 * count and end >= TABLE
                ):
                    live = None
        # A layer boundary may alternate positions during prefill.
        if pos + 1 in g.prefill_ends:
            live = None
        for target in edges.get(pos, ()):
            active.append((target, live))
        if len(edges.get(pos, ())) < 2:
            active.append((pos + 1, live))
    return len(folds), len(digits)


class ProjectionTable(unittest.TestCase):
    def test_visible_paths(self):
        graphs, _ = compile_graph(
            {str(n): (n, 1) for n in (1, 2, 20, 33, 2048, 2049, 65536)}
        )
        for g in graphs.values():
            with self.subTest(length=g.length):
                self.assertEqual(check_table(g), (313 if g.length == 1 else 417, 209))
