"""Drive the binary panel protocol through the reference SUBLEQ loop."""

import unittest
from pathlib import Path
from struct import iter_unpack, unpack_from

from tools import panel_ui
from tools.host.reference import run
from tools.program_table import body

ROOT = Path(__file__).resolve().parents[2]
GAMES = ("", "lights", "lines", "rise", "calc")
INITIAL = [0, -1, 1] + [0] * 21


def slot(name):
    return (ROOT / "samples/apps" / (name + ".bin")).read_bytes()


def decode(name):
    data = slot(name)
    (n,) = unpack_from("<I", data)
    return tuple(iter_unpack("<HHH", data[4 : 4 + n * 6]))


INPUT, VIEW = decode("panel_input"), decode("panel_view")
ART = (ROOT / "adapters/boards/tab5/panel_art.bin").read_bytes()
IDS = panel_ui.atlas()[0]


def tap(state, x, y, draw=1):
    m = state.copy()
    m[4], m[19], m[20] = draw, x, y
    m = run(decode("calc_input") if m[18] == 4 else INPUT, m)
    mode = m[18]
    if mode and m[3] >= 0:
        m = run(decode(GAMES[mode]), m)
        m[18] = mode
    # The calculator uses 9..12 for decimal decomposition across view calls.
    # Keep the final scratch values for comparison with the hardware trace.
    if mode == 4:
        m[21] = 0
        view = decode("calc_view")
        for _ in range(8):
            m = run(view, m)
            if not m[19]:
                break
        else:
            raise AssertionError("unterminated calculator view")
    return m


def frame(state):
    m = state.copy()
    m[21] = 0
    result = []
    for _ in range(17):
        m = run(decode("calc_view") if m[18] == 4 else VIEW, m)
        shared = 9 if state[18] == 4 else 19
        if m[:shared] != state[:shared] or m[18] != state[18]:
            raise AssertionError("view modified game state")
        if not m[19]:
            return result
        if not 1 <= m[19] <= len(IDS):
            raise AssertionError("unknown rectangle")
        result.append(m[19])
    raise AssertionError("unterminated frame")


def expected(mode, x, y):
    if not mode:
        if 5 <= x < 85 and 137 <= y < 157:
            return 4, 0
        for i in range(3):
            if 5 <= x < 85 and 44 <= y - 31 * i < 71:
                return i + 1, 0
    elif 134 <= y < 154:
        if 5 <= x < 43:
            return mode, 0
        if 47 <= x < 85:
            return 0, -1
    elif mode == 3:
        if 98 <= y < 121:
            if 5 <= x < 43:
                return mode, 1
            if 47 <= x < 85:
                return mode, 2
    elif 9 <= x < 81 and 42 <= y < 114:
        return mode, 1 + (x - 9) // 24 + 3 * ((y - 42) // 24)
    return mode, -1


def tile(m, key):
    row, col = divmod(key - 1, 3)
    return tap(m, 21 + 24 * col, 54 + 24 * row)


class Panel(unittest.TestCase):
    def test_assets(self):
        for name, build in (
            ("panel_input", panel_ui.input_slot),
            ("panel_view", panel_ui.view_slot),
        ):
            self.assertEqual(len(body(slot(name))), 4 + 6 * len(decode(name)))
            self.assertEqual(slot(name), build())
        self.assertEqual(ART, panel_ui.art())
        self.assertLessEqual(len(ART), 58400)
        self.assertEqual(ART[512:516], bytes([0, 0, 90, 160]))
        for i in range(256):
            x, y, w, h, offset = unpack_from("<BBBBI", ART, 512 + 8 * i)
            if i >= len(IDS):
                self.assertEqual((x, y, w, h, offset), (0,) * 5)
                continue
            self.assertTrue(w and h and x + w <= 90 and y + h <= 160)
            self.assertTrue(2560 <= offset <= len(ART) - w * h)
            self.assertLess(max(ART[offset : offset + w * h]), len(panel_ui.COLORS))

    def test_all_pixels(self):
        for mode in range(4):
            m = INITIAL.copy()
            m[4], m[18] = 8, mode
            for y in range(160):
                for x in range(90):
                    m[19:21] = x, y
                    out = run(INPUT, m)
                    self.assertEqual(
                        (out[18], out[3]), expected(mode, x, y), (mode, x, y)
                    )
                    self.assertEqual(out[4:18], m[4:18])

    def test_lights(self):
        self.assertEqual(
            frame(INITIAL),
            [IDS[k] for k in ("base", "logo", "card0", "card1", "card2", "card3")],
        )
        m = tap(INITIAL, 45, 57)
        for key in (1, 2, 4, 9):
            ids = frame(m)
            self.assertEqual(ids[1:4], [IDS["nav"], IDS["LIGHTS"], IDS["tap"]])
            self.assertEqual(
                ids[7:], [IDS[f"tile{i}"] + 3 * m[i] for i in range(8, 17)]
            )
            m = tile(m, key)
        self.assertEqual(frame(m)[3], IDS["clear"])
        self.assertEqual(tile(m, 3)[3], -1)
        m = tap(m, 24, 144, 7)
        self.assertEqual((m[4], m[5], m[7], m[18]), (7, 0, 0, 1))
        for n in (*range(101), 2147483647):
            m[7] = n
            digits = divmod(n, 10) if n < 100 else (10, 10)
            self.assertEqual(
                frame(m)[5:7], [IDS["tens0"] + digits[0], IDS["ones0"] + digits[1]]
            )
        self.assertEqual(frame(tap(m, 66, 144)), frame(INITIAL))

    def test_lines(self):
        for keys, status in (
            ("14253", "winx"),
            ("142576", "wino"),
            ("123546879", "draw"),
        ):
            m = tap(INITIAL, 45, 88)
            for key in map(int, keys):
                self.assertEqual(frame(m)[3], IDS["x"] + m[17] - 1)
                m = tile(m, key)
                self.assertEqual(frame(m)[6 + key], IDS[f"tile{7 + key}"] + m[7 + key])
                if m[7] == 1:
                    self.assertEqual(frame(tile(m, key))[3], IDS["taken"])
            self.assertEqual(frame(m)[3], IDS[status])

    def test_rise(self):
        for x, status in ((24, "last4"), (66, "last5")):
            m = tap(INITIAL, 45, 119)
            self.assertEqual(frame(m)[-2:], [IDS["last0"], IDS["choices"]])
            m = tap(m, x, 109, 1)
            self.assertEqual(frame(m)[-2], IDS["last3"])
            for n in range(1, 8):
                m = tap(m, x, 109, n + 1)
                ids = frame(m)
                self.assertEqual(
                    ids[4:8],
                    [
                        IDS["zero"] + n + 1,
                        IDS["blank"] + n,
                        IDS["score"] + (n if x == 24 else 0),
                        IDS["round"] + n,
                    ],
                )
                if n < 7:
                    self.assertEqual(ids[-2], IDS["last1" if x == 24 else "last2"])
            self.assertEqual(ids[-1], IDS[status])
            self.assertEqual(tap(m, x, 109)[3], -1)
