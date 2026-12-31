"""Compare the Tab5 power-on game traces with the shipped SUBLEQ programs."""

from pathlib import Path
from struct import iter_unpack, unpack_from

from tools.host.reference import run

APPS = Path(__file__).resolve().parents[1] / "samples/apps"
# The second tap on the occupied square in In Line must be ignored.
SCENARIOS = (
    ("lights", "01249", "11111"),
    ("lines", "0112579", "1111111"),
    ("rise", "01212121", "18181818"),
)


def expected():
    for game, (name, keys, draws) in enumerate(SCENARIOS):
        slot = (APPS / f"{name}.bin").read_bytes()
        count = unpack_from("<I", slot)[0]
        code = tuple(iter_unpack("<HHH", slot[4 : 4 + count * 6]))
        cells = [0] * 24
        for turn, (key, draw) in enumerate(zip(keys, draws, strict=True)):
            cells[:5] = [0, -1, 1, int(key), int(draw)]
            cells = run(code, cells)
            yield f"arcade: {game} {turn} " + " ".join(map(str, cells))
        if cells[5] != 1:
            raise ValueError(f"{name} did not reach a win")


def check(lines):
    observed = [line.rstrip() for line in lines if line.startswith("arcade:")]
    want = list(expected())
    if len(observed) != len(want):
        raise ValueError(f"expected {len(want)} game rows, got {len(observed)}")
    for actual, target in zip(observed, want, strict=True):
        if actual != target:
            raise ValueError(f"unexpected game trace: {actual!r}, expected {target!r}")
    return len(want)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    rows = check(parser.parse_args().log.read_text(errors="replace").splitlines())
    print(f"Arcade OK: {rows} rows, {rows * 24} cells")
