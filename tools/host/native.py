"""Run the repository's Arm64 SUBLEQ loop on a development computer."""

import ctypes
import platform
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.program_table import body

_ROOT = Path(__file__).resolve().parents[2]
_Cells = ctypes.c_int32 * 24


@cache
def _load():
    compiler = shutil.which("clang") or shutil.which("cc")
    if not compiler:
        raise RuntimeError("Native requires clang or cc")
    if sys.platform == "darwin":
        # Mach-O C symbols have a leading underscore. Preprocess the same .S.
        flags = [
            "-dynamiclib",
            "-Dxos_run=_xos_run",
            "-Dxos_run_checked=_xos_run_checked",
        ]
        name = "run.dylib"
    else:
        flags = ["-shared", "-Wl,-z,noexecstack"]
        name = "run.so"
    with TemporaryDirectory() as directory:
        library = Path(directory) / name
        subprocess.run(
            [compiler, "-nostdlib", *flags, "adapters/arch/arm64/run.S", "-o", library],
            cwd=_ROOT,
            check=True,
        )
        # The ctypes function keeps the library loaded after the file is removed.
        run = ctypes.CDLL(str(library)).xos_run_checked
        run.argtypes = (ctypes.c_char_p, ctypes.POINTER(ctypes.c_int32))
        run.restype = ctypes.c_int
        return run


class Native:
    """Validate one immutable program and run it on independent cell copies."""

    def __init__(self, program: bytes):
        host = sys.platform, platform.machine()
        if (
            host not in (("darwin", "arm64"), ("linux", "aarch64"))
            or sys.byteorder != "little"
            or ctypes.sizeof(ctypes.c_void_p) != 8
        ):
            raise NotImplementedError(
                "Native requires little-endian Darwin arm64 or Linux aarch64 (64-bit)"
            )
        if type(program) is not bytes:
            raise ValueError("expected immutable program bytes")
        self._program = body(program)
        self._run = _load()

    def execute(self, cells: bytes) -> bytes:
        if type(cells) is not bytes or len(cells) != ctypes.sizeof(_Cells):
            raise ValueError("expected 24 signed 32-bit cells (96 bytes)")
        work = _Cells.from_buffer_copy(cells)
        if self._run(self._program, work) != 0:
            raise ValueError("slot rejected")
        return bytes(work)
