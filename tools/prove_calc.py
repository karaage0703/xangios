"""Verify the three calculator pages directly from the little-endian slots."""

from pathlib import Path

import z3 as z

from tools.panel_ui import atlas
from tools.prove_transition import MAX, MIN, explore

ROOT = Path(__file__).resolve().parents[1]


def slot(name):
    return (ROOT / "samples/apps" / f"{name}.bin").read_bytes()


def frame():
    solver = z.Solver()
    cells = [0, -1, 1, *z.IntVector("cell", 21)]
    for x in cells[3:]:
        solver.add(MIN <= x, x <= MAX)
    return solver, cells


def valid(state):
    value, left, op, stage = state
    return z.And(
        -999 <= value,
        value <= 999,
        -999 <= left,
        left <= 999,
        0 <= op,
        op <= 2,
        z.Implies(op == 0, left == 0),
        z.Or(
            z.And(stage == 0, value >= 0),
            z.And(stage == 1, op != 0, left == value),
            z.And(stage == 2, op == 0),
            z.And(stage == 3, value == 0, op == 0),
        ),
    )


def step(key, state):
    """Decimal semantics independent of register allocation and branch order."""
    value, left, op, stage = state
    digit = key <= 10
    enter = z.If(stage == 0, value * 10, 0) + key - 1
    rhs = z.If(op == 1, left + value, left - value)
    total = z.If(z.And(stage == 0, op != 0), rhs, value)
    result = z.If(digit, enter, total)
    error = z.Or(result > 999, result < -999, z.And(stage == 3, z.Not(digit)))
    end = z.Or(key == 13, key == 0, error)
    return [
        z.If(z.Or(error, key == 0), 0, result),
        z.If(end, 0, z.If(digit, left, total)),
        z.If(end, 0, z.If(digit, op, key - 10)),
        z.If(key == 0, 0, z.If(error, 3, z.If(digit, 0, z.If(key == 13, 2, 1)))),
    ]


def check(data):
    solver, m = frame()
    key = m[3]
    # AC must work on arbitrary memory from a previous application, even if
    # the calculator invariant does not yet hold. Draw scratch is unconstrained.
    solver.add(0 <= key, key <= 13, z.Or(key == 0, valid(m[5:9])))
    expected = m[:5] + step(key, m[5:9]) + [0] * 3 + m[12:]

    def wrong(out):
        return z.Or(
            z.Not(valid(out[5:9])),
            *(a != b for a, b in zip(out, expected, strict=True)),
        )

    return explore(data, solver, m, wrong)


def check_input():
    solver, m = frame()
    x, y = m[19:21]
    solver.add(m[18] == 4, 0 <= x, x < 90, 0 <= y, y < 160)
    home = z.And(53 <= x, x < 85, 10 <= y, y < 28)
    key = -1
    for i, row in enumerate(
        ((8, 9, 10, 0), (5, 6, 7, 12), (2, 3, 4, 11), (1, 1, 13, 13))
    ):
        for j, code in enumerate(row):
            hit = z.And(
                5 + 20 * j <= x, x < 25 + 20 * j, 59 + 21 * i <= y, y < 80 + 21 * i
            )
            key = z.If(hit, code, key)

    def wrong(out):
        return z.Or(
            out[3] != key,
            out[18] != z.If(home, 0, 4),
            *(out[i] != m[i] for i in [0, 1, 2, 4, 5, 6, 7, 8]),
        )

    return explore(slot("calc_input"), solver, m, wrong)


def check_view():
    """Prove a frame by induction on the next rectangle request."""
    ids, _ = atlas()
    data = slot("calc_view")
    return sum(check_rectangle(index, ids, data) for index in range(8))


def check_rectangle(index, ids, data):
    solver, m = frame()
    value, op, stage = m[5], m[7], m[8]
    solver.add(
        -999 <= value,
        value <= 999,
        0 <= op,
        op <= 2,
        0 <= stage,
        stage <= 3,
        m[18] == 4,
        m[21] == index,
    )
    mag = z.If(value < 0, -value, value)
    digits = (
        mag % 10,
        z.If(mag < 100, 10, mag / 100),
        z.If(mag < 10, 10, (mag / 10) % 10),
    )
    places = (9, 11, 12)
    if index >= 4:
        solver.add(stage != 3)
        for i, digit in zip(places, digits, strict=True):
            solver.add(m[i] == digit)
    rect = [
        ids["base"],
        ids["calc"],
        z.If(stage == 3, ids["error"], ids["op0"] + op),
        z.If(stage == 3, 0, ids["sign0"] + z.If(value < 0, 1, 0)),
        ids["hundreds_0"] + digits[1],
        ids["tens_0"] + digits[2],
        ids["ones_0"] + digits[0],
        0,
    ][index]

    def wrong(out):
        bad = [out[19] != rect, out[21] != index + 1]
        bad.extend(out[i] != m[i] for i in [*range(9), 18])
        if 3 <= index < 7:
            bad.extend(
                z.And(stage != 3, out[i] != d)
                for i, d in zip(places, digits, strict=True)
            )
        return z.Or(*bad)

    return explore(data, solver, m, wrong)


if __name__ == "__main__":
    app = slot("calc")
    print("calculator key paths:", check(app), flush=True)
    # Even a structurally valid no-op must fail the transition check.
    try:
        check(bytes.fromhex("01000000 0000 0000 0100").ljust(4096, b"\0"))
    except ValueError as exc:
        if not str(exc).startswith("wrong transition:"):
            raise
        print("detected missing calculator update", flush=True)
    else:
        raise AssertionError("negative test did not detect a missing update")
    print("calculator input paths:", check_input(), flush=True)
    print("calculator view paths:", check_view(), flush=True)
