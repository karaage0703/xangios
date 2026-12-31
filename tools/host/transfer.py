"""Run the freestanding XSQT transfer driver on a development computer."""

import ctypes as ct
import platform
import subprocess
import sys
from functools import cache, lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.program_table import build

ROOT = Path(__file__).resolve().parents[2]
Cell = ct.c_int32
NATIVE = (platform.system(), platform.machine()) in {("Linux", "aarch64"), ("Darwin", "arm64")}


@cache
def driver(native=NATIVE):
    """Link the board loop on Arm64. Else use the C reference for host tests."""
    if sys.byteorder != "little":
        raise NotImplementedError("little-endian host required")
    flags = ["-shared", "-fPIC", "-ffreestanding", "-O3"]
    if sys.platform == "darwin":
        flags[0] = "-dynamiclib"
        flags += ["-Dxos_run=_xos_run", "-Dxos_run_checked=_xos_run_checked"]
    source = "adapters/arch/arm64/run.S" if native else "tools/host/reference_loop.c"
    with TemporaryDirectory() as directory:
        lib = Path(directory) / "transfer.so"
        subprocess.run(
            ["cc", *flags, "adapters/arch/transfer.c", source, "-o", lib],
            check=True,
            cwd=ROOT,
        )
        dll = ct.CDLL(str(lib))
    start = [ct.c_char_p, ct.c_size_t, ct.POINTER(Cell)]
    end = [ct.c_size_t, ct.c_uint32]
    dll.xos_transfer.argtypes = [*start, ct.POINTER(Cell), *end]
    dll.xos_transfer_work.argtypes = [*start, *end]
    return dll


@lru_cache(maxsize=32)
def image(control, *slots):
    return build((control, *slots))


def port(raw, work, fuel, *slots):
    """Operate on private, discardable RAM; only consume it on success."""
    if not isinstance(work, ct.Array) or work._type_ is not Cell:
        raise TypeError("expected a private array of signed 32-bit cells")
    if type(fuel) is not int or not 0 < fuel < 2**32:
        raise ValueError("fuel")
    data = image(raw, *slots)
    return driver().xos_transfer_work(data, len(data), work, len(work), fuel)


def run(raw, slots, words, limit=1_000_000):
    """Expose a new state only after the controller explicitly commits."""
    if (
        type(limit) is not int
        or not 0 < limit < 2**32
        or any(type(x) is not int or not -(2**31) <= x < 2**31 for x in words)
    ):
        raise ValueError("outside transfer range")
    data = image(raw, *slots)
    memory = Cell * len(words)
    ram = memory(*words)
    if driver().xos_transfer(data, len(data), ram, memory(), len(words), limit):
        raise ValueError("transfer refused")
    return list(ram)
