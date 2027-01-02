"""Build the UNO Q LINES sample boot image using only the checked-in machine code and SUBLEQ slots."""

from pathlib import Path

from tools.raw_efi import image

ROOT = Path(__file__).resolve().parents[1]
BOARDS = ROOT / "adapters/boards"


def build(board):
    if board != "uno-q":
        raise ValueError(board)
    target = BOARDS / board
    slots = []
    # The entry calls the game, view and board port as slots 0, 1 and 2.
    for path in (
        ROOT / "samples/apps/lines.bin",
        ROOT / "samples/apps/lines_io.bin",
        target / "port.bin",
    ):
        slot = path.read_bytes()
        if len(slot) != 4096:
            raise ValueError(f"bad slot size: {path}")
        slots.append(slot)
    return image((target / "entry.bin").read_bytes(), b"".join(slots))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new output directory")
    out = parser.parse_args().directory
    data = build("uno-q")
    out.mkdir()
    (out / "BOOTAA64.EFI").write_bytes(data)
