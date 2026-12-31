"""Compare each sample game with independent rules and both CPU loops."""

import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path
from struct import Struct, iter_unpack, unpack_from

from tools import check_arcade
from tools.host.emulate import Loop
from tools.host.reference import run

ROOT = Path(__file__).resolve().parents[2]
CELLS = Struct("<24i")
GAMES = ("lights", "lines", "rise")
KEYS = range(1, 10)
EMPTY = [0] * 24


def toggle(board, key):
    y, x = divmod(key - 1, 3)
    return [
        bit ^ int(abs(i // 3 - y) + abs(i % 3 - x) <= 1) for i, bit in enumerate(board)
    ]


def line_move(state, key):
    out = state.copy()
    if state[5] or state[7 + key]:
        out[6] = 1
        return out
    player = state[17]
    out[6] = 0
    out[7] += 1
    out[7 + key] = player
    rows = [out[i : i + 3] for i in (8, 11, 14)]
    triples = rows + list(zip(*rows)) + [out[8:17:4], out[10:15:2]]
    if any(set(t) == {player} for t in triples):
        out[5] = player
    elif out[7] == 9:
        out[5] = 3
    else:
        out[17] = 3 - player
    return out


class Arcade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.slots = {}
        cls.code = {}
        cls.loops = {}
        for game in GAMES:
            data = (ROOT / "samples/apps" / f"{game}.bin").read_bytes()
            cls.slots[game] = data
            (count,) = unpack_from("<I", data)
            cls.code[game] = tuple(iter_unpack("<HHH", data[4 : 4 + count * 6]))
            cls.loops[game] = [Loop(cpu, data) for cpu in ("rv32i", "arm64")]

    def test_trace(self):
        rows = list(check_arcade.expected())
        self.assertEqual(check_arcade.check(["startup", *rows]), 20)
        for bad in (rows[:-1], rows + rows, rows[::-1], [*rows[:-1], rows[-1] + " 0"]):
            with self.assertRaises(ValueError):
                check_arcade.check(bad)

    def test_slots(self):
        for game, data in self.slots.items():
            generated = subprocess.check_output(
                [sys.executable, "-B", str(ROOT / "tools/arcade.py"), game]
            )
            self.assertEqual(data, generated)
            self.assertEqual(len(data), 4096)
            code = self.code[game]
            self.assertTrue(1 <= len(code) <= 682)
            self.assertFalse(any(data[4 + len(code) * 6 :]))
            for pc, (a, b, target) in enumerate(code):
                self.assertTrue(a < 24 and b < 24 and pc < target <= len(code))

    def step(self, game, state, key, draw, expected):
        before = [0, -1, 1, key, draw, *state[5:]]
        want = before[:5] + expected[5:]
        self.assertEqual(run(self.code[game], before), want, (game, before))
        raw = CELLS.pack(*before)
        for loop in self.loops[game]:
            actual = list(CELLS.unpack(loop.execute(raw)))
            self.assertEqual(actual, want, (game, before))
        return actual

    def test_lights(self):
        # Pressing twice cancels. Enumerate every parity mask for exact minima.
        solutions = {}
        for mask in product((0, 1), repeat=9):
            board = [0] * 9
            keys = [k for k in KEYS if mask[k - 1]]
            for k in keys:
                board = toggle(board, k)
            solutions[tuple(board)] = keys
        self.assertEqual(len(solutions), 512)
        starts = set()
        for draw in KEYS:
            initial = run(self.code["lights"], [0, -1, 1, 0, draw] + [0] * 19)
            board = tuple(initial[8:17])
            starts.add(board)
            self.assertGreaterEqual(len(solutions[board]), 4)
            want = EMPTY.copy()
            want[8:17] = board
            state = self.step("lights", EMPTY, 0, draw, want)
            for key in solutions[board]:
                want[8:17] = toggle(want[8:17], key)
                want[7] += 1
                want[5] = int(not any(want[8:17]))
                state = self.step("lights", state, key, 1, want)
            self.assertEqual(state[5], 1)
        self.assertEqual(len(starts), 9)
        for board in solutions:
            state = EMPTY.copy()
            state[8:17] = board
            state[5] = int(not any(board))
            for key in KEYS:
                want = state.copy()
                if state[5]:
                    want[6] = 1
                else:
                    want[8:17] = toggle(board, key)
                    want[7] = 1
                    want[5] = int(not any(want[8:17]))
                self.step("lights", state, key, 5, want)

    def test_lines(self):
        start = EMPTY.copy()
        start[17] = 1
        pending = [self.step("lines", EMPTY, 0, 1, start)]
        seen = set()
        totals = [0] * 4
        while pending:
            state = pending.pop()
            board = tuple(state[8:17])
            if board in seen:
                continue
            seen.add(board)
            totals[state[5]] += 1
            for key in KEYS:
                after = self.step("lines", state, key, 9, line_move(state, key))
                if not after[6]:
                    pending.append(after)
        self.assertEqual(totals, [4520, 626, 316, 16])

    def test_rise(self):
        for current in KEYS:
            start = EMPTY.copy()
            start[8] = current
            state = self.step("rise", EMPTY, 0, current, start)
            for key, draw in product((1, 2), KEYS):
                want = state.copy()
                equal = draw == current
                correct = not equal and (draw > current) == (key == 1)
                want[7:12] = [
                    int(not equal),
                    draw,
                    current,
                    int(correct),
                    3 if equal else 1 if correct else 2,
                ]
                self.step("rise", state, key, draw, want)
        for results in product((0, 1), repeat=7):
            want = EMPTY.copy()
            want[8] = 1
            state = self.step("rise", EMPTY, 0, 1, want)
            for i, point in enumerate(results, 1):
                current = want[8]
                want[9] = current
                want[11] = 3
                state = self.step("rise", state, 1, current, want)
                draw = 10 - current
                key = 1 if (draw > current) == bool(point) else 2
                want[7:12] = [i, draw, current, sum(results[:i]), 2 - point]
                if i == 7:
                    want[5] = 1 if sum(results) >= 4 else 2
                state = self.step("rise", state, key, draw, want)
            want[6] = 1
            self.step("rise", state, 2, 5, want)

    def test_invalid_and_reset(self):
        for game in GAMES:
            initial = run(self.code[game], [0, -1, 1, 0, 4] + [0] * 19)
            dirty = [-(2**31)] * 24
            state = self.step(game, dirty, 0, 4, initial)
            invalid = state.copy()
            invalid[6] = 1
            for key in (-(2**31), -1, 3 if game == "rise" else 10, 2**31 - 1):
                state = self.step(game, state, key, 8, invalid)
            first = run(self.code[game], [0, -1, 1, 1, 6] + initial[5:])
            self.assertEqual(first[6], 0)
            state = self.step(game, state, 1, 6, first)
            self.step(game, state, 0, 4, initial)
