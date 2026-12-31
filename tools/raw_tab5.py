"""ESP32-P4 RAM image. The only CPU code is the RV32I entry and loop.bin."""

from hashlib import sha256
from struct import pack, unpack

from tools.raw import ROOT

BASE = 0x4FF00000
EP1 = 0x500D2000  # ESP32-P4 USB Serial/JTAG EP1, EP1_CONF follows at +4
RAM = 0x200  # offset of 24 writable cells
SLOTS = RAM + 96


def entry():
    """Encode native startup and fixed register transfers as 32-bit words.

    s0 = image, s1 = EP1, a1 = cells, t0 = requested operation, t2 = current
    slot. loop.bin uses a0..a7 and s2..s8. No stack, calls or interrupt handler.
    """
    words = []
    labels = {}
    branches = {}

    def label(name):
        labels[name] = len(words)

    def branch(opcode, target):
        branches[len(words)] = target
        words.append(opcode)

    words.extend(
        [
            BASE | 0x437,  # lui s0, BASE >> 12
            EP1 | 0x4B7,  # lui s1, EP1 >> 12
            (RAM << 20) | 0x40593,  # a1 = game cells
            0x00000293,  # li t0, 0 (lines.bin)
        ]
    )
    label("run")
    words.extend(
        [
            0x00028393,  # mv t2, t0
            0x00C29513,  # slli a0, t0, 12
            0x00850533,  # add a0, a0, s0
            (SLOTS << 20) | 0x50513,  # addi a0, a0, SLOTS
        ]
    )
    loop = (ROOT / "adapters/arch/rv32i/loop.bin").read_bytes()
    if len(loop) != 0x8C:
        raise ValueError("unexpected RV32I loop size")
    words.extend(unpack("<35I", loop))
    words.append(0x00300313)  # li t1, 3
    branch(0x00038063, "view")  # beqz t2, view
    words.append(0x0485A283)  # lw t0, 72(a1)
    branch(0x0062E063, "run")  # bltu t0, t1, run
    for i, name in enumerate(("read", "write", "stop", "status", "flush"), 3):
        if i > 3:
            words.append(0x00130313)  # addi t1, t1, 1
        branch(0x00628063, name)  # beq t0, t1, name
    words.append(0x00100073)  # ebreak on an unknown operation
    label("stop")
    branch(0x00000063, "stop")  # park until hardware reset
    label("view")
    words.append(0x00100293)  # li t0, 1
    branch(0x00000063, "run")
    label("status")
    words.extend(
        [
            0x0044A303,  # lw t1, 4(s1)
            0x00737313,  # andi t1, t1, 7
        ]
    )
    branch(0x00000063, "save")
    label("read")
    words.extend(
        [
            0x0004A303,  # lw t1, 0(s1)
            0x0FF37313,  # andi t1, t1, 255
        ]
    )
    label("save")
    words.append(0x0465A623)  # sw t1, 76(a1)
    branch(0x00000063, "port")
    label("write")
    words.extend(
        [
            0x0505A303,  # lw t1, 80(a1)
            0x0064A023,  # sw t1, 0(s1)
        ]
    )
    branch(0x00000063, "port")
    label("flush")
    words.extend(
        [
            0x00100313,  # li t1, 1
            0x0064A223,  # sw t1, 4(s1)
        ]
    )
    label("port")
    words.extend(
        [
            0x0FF0000F,  # fence iorw, iorw
            0x00200293,  # li t0, 2
        ]
    )
    branch(0x00000063, "run")

    for pc, name in branches.items():
        offset = (labels[name] - pc) * 4
        if not -4096 <= offset < 4096:
            raise ValueError("branch out of range")
        words[pc] |= (
            ((offset >> 12) & 1) << 31
            | ((offset >> 5) & 63) << 25
            | ((offset >> 1) & 15) << 8
            | ((offset >> 11) & 1) << 7
        )
    return pack(f"<{len(words)}I", *words)


def image(entry_bytes, slots):
    if not 0 < len(entry_bytes) <= RAM or len(slots) != 3 * 4096:
        raise ValueError("bad RAM layout")
    segment = entry_bytes.ljust(RAM, b"\0") + pack("<3i84x", 0, -1, 1) + slots
    # Single RAM segment, chip 18, same revision range as the Tab5 v3 build.
    header = pack("<4BI", 0xE9, 1, 2, 0x4F, BASE)
    header += pack("<B3xHBHH4xB", 0xEE, 18, 0, 1, 199, 1)
    data = header + pack("<II", BASE, len(segment)) + segment
    checksum = 0xEF
    for byte in segment:
        checksum ^= byte
    data += bytes(15 - len(data) % 16) + bytes([checksum])
    return data + sha256(data).digest()
