"""Build a raw QEMU virt boot page. Append one slot and 24 cells to boot."""

from struct import pack_into

from tools.host import ROOT


def page():
    data = bytearray(4096)
    # AArch64 Image header for QEMU direct boot, no EFI entry.
    pack_into("<IIQQQ", data, 0, 0x14000080, 0, 0x80000, 0x3000, 8)
    data[56:60] = b"ARM\x64"

    def emit(offset, *words):
        pack_into(f"<{len(words)}I", data, offset, *words)

    emit(
        0x200,
        0xD5034FDF,  # MSR DAIFSet, #15
        0xD503201F,  # NOP
        0x10000008 | ((0x1000 - 0x208) // 4 << 5),  # ADR X8, slot
        0xB8404509,  # LDR W9, [X8], #4
        0x1000000A | ((0x2000 - 0x210) // 4 << 5),  # ADR X10, cells
        0x34000009 | ((0x790 - 0x214) // 4 << 5),  # CBZ W9, reject
        0x7100013F | (682 << 10),  # CMP W9, #682
        0x54000008 | ((0x790 - 0x21C) // 4 << 5),  # B.HI reject
        0x14000000 | ((0x700 - 0x220) // 4),
    )  # B loop
    # PSCI SYSTEM_OFF (0x84000008). Wait if the hypervisor returns.
    emit(
        0x2A4,
        0x52800100,  # MOV W0, #8
        0x72B08000,  # MOVK W0, #0x8400, LSL #16
        0xD4000002,  # HVC #0
        0xD503205F,  # WFE
        0x17FFFFFF,  # B 0x2B0
    )
    # PL011 putc on QEMU virt. Wait while the transmit FIFO is full.
    emit(
        0x2C4,
        0x52A12001,  # MOV W1, #0x09000000
        0xB9401822,  # LDR W2, [X1, #0x18]
        0x372FFFE2,  # TBNZ W2, #5, 0x2C8
        0xB9000020,  # STR W0, [X1]
        0xD65F03C0,  # RET
    )
    loop = (ROOT / "adapters/arch/arm64/loop.bin").read_bytes()
    if len(loop) != 0x64:
        raise ValueError("unexpected Arm64 loop size")
    data[0x700 : 0x700 + len(loop)] = loop
    emit(
        0x770,
        0x5280000C | (96 << 5),  # MOV W12, #96
        0x38401540,  # LDRB W0, [X10], #1
        0x94000000 | (((0x2C4 - 0x778) // 4) & 0x3FFFFFF),  # BL putc
        0x7100058C,  # SUBS W12, W12, #1
        0x54FFFFA1,  # B.NE 0x774
        0x14000000 | (((0x2A4 - 0x784) // 4) & 0x3FFFFFF),
    )
    # Reject without publishing any state.
    emit(0x790, 0x14000000 | (((0x2A4 - 0x790) // 4) & 0x3FFFFFF))
    return bytes(data)


if __name__ == "__main__":
    import sys

    sys.stdout.buffer.write(page())
