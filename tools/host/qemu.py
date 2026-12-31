"""Boot one operation on QEMU virt and return the UART bytes."""

import subprocess
import tempfile
from pathlib import Path

from tools.host import ROOT

PAGE = (ROOT / "tools/qemu/probe.bin").read_bytes()


def boot(slot, cells):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.img"
        path.write_bytes(PAGE + slot + cells)
        return subprocess.check_output(
            [
                "qemu-system-aarch64",
                "-M",
                "virt",
                "-cpu",
                "cortex-a53",
                "-m",
                "128M",
                "-nodefaults",
                "-display",
                "none",
                "-serial",
                "stdio",
                "-monitor",
                "none",
                "-nic",
                "none",
                "-kernel",
                str(path),
            ],
            input=b"",
            timeout=10,
        )
