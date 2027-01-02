"""Create a 1 GiB logical player fixture page by page, using no external assets."""
import json
import sys
import zlib
from pathlib import Path
from struct import pack, pack_into

SIZE, PAGE = 1 << 30, 65536
COUNT = 1023
LABEL = json.dumps({"ui": {}, "labels": {}}).encode()


def build(path):
    prefix = 28 + 20 * COUNT + 4 + ((len(LABEL) + 3) & ~3)
    table = bytearray(pack("<4s4I", b"XAZ4", SIZE, 1280, 720, prefix))
    table.extend(bytes(4 * (SIZE // PAGE + 1)))
    with path.open("wb") as f:
        f.seek(len(table))
        for i in range(SIZE // PAGE):
            pack_into("<I", table, 20 + 4 * i, f.tell())
            page = bytearray(pack("<I", i << 10) * (PAGE // 4))
            if i == 0:
                pack_into("<4s6I", page, 0, b"XAR2", SIZE, 16384, 1, SIZE - 32, SIZE, COUNT)
                for index in range(COUNT):
                    # The first row always straddles a page.
                    pack_into("<5I", page, 28 + 20 * index, 512, 512, 0, 0,
                              PAGE - 4 + index * 512 * 512 * 4)
                at = 28 + 20 * COUNT
                pack_into("<I", page, at, len(LABEL))
                page[at+4:prefix] = LABEL.ljust(prefix - at - 4, b"\0")
            if i + 1 == SIZE // PAGE:
                # The last page contains an XSQT controller returning success.
                pack_into("<4s5I3H2x", page, PAGE - 32, b"XSQT", 1, 1, 20, 10, 1, 2, 4, 1)
            # Make the stored file exceed a 15 MiB firmware partition too.
            f.write(zlib.compress(page, 0 if i < 256 else 1))
        pack_into("<I", table, len(table)-4, f.tell())
        f.seek(0)
        f.write(table)
    print(f"XAZ4 {SIZE} bytes, {path.stat().st_size} stored, {COUNT} textures")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
