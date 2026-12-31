"""Hand-encoded AArch64 UEFI entry and a single position-independent PE section."""

from pathlib import Path
from struct import pack, pack_into

LOOP = Path(__file__).resolve().parents[1] / "adapters/arch/arm64/loop.bin"
SLOT = 4096


def entry() -> bytes:
    # Word offsets are relative to the entry. Only the 19-bit PC-relative
    # fields vary here (including ADR with a multiple-of-four displacement).
    def relative(word, source, target):
        return word | (((target - source) & 0x7FFFF) << 5)

    def jump(source, target):
        return 0x14000000 | ((target - source) & 0x3FFFFFF)

    RUN, FAIL, RETURN = 27, 70, 72
    READ, WRITE, REPLY = 82, 94, 102
    SLOTS = 105

    # Stack: 24 cells, 4-byte key/text buffer, padding, saved x19 and LR.
    # x19 holds SystemTable across calls. The loop leaves w7 (slot) intact.
    words = [
        0xD10203FF,  # 0  reserve 128 bytes
        0xA9077BF3,
        0xAA0103F3,
        relative(0xB4000013, 3, FAIL),
        0xF9401A60,  # 4  ConIn
        relative(0xB4000000, 5, FAIL),
        0xF9402260,  # ConOut
        relative(0xB4000000, 7, FAIL),
        0xF9403260,  # BootServices
        relative(0xB4000000, 9, FAIL),
        0xF9408008,  # 10 SetWatchdogTimer(0, 0, 0, NULL)
        0xAA1F03E0,
        0xAA1F03E1,
        0xAA1F03E2,
        0xAA1F03E3,
        0xD63F0100,
        relative(0xB5000000, 16, FAIL),
        0xA9007FFF,  # zero all 96 bytes
        0xA9017FFF,
        0xA9027FFF,
        0xA9037FFF,
        0xA9047FFF,
        0xA9057FFF,
        0x12800000,  # -1
        0x52800021,  # 1
        0x290087E0,  # 25 cells[1:3]
        0x2A1F03E7,  # 26 mov w7, wzr (lines.bin)
        relative(0x10000008, 27, SLOTS),
        0x8B073108,  # x8 += slot * 4096
        0xB8404509,  # w9 = count, advance x8 past header
        0x51000520,
        0x710AA41F,  # unsigned count - 1 <= 681
        relative(0x54000008, 32, FAIL),
        0x910003EA,  # x10 = cells
    ]
    head = pack(f"<{len(words)}I", *words)
    # loop.bin branches to byte offsets 112 (done) and 144 (invalid).
    loop = LOOP.read_bytes()
    head += loop.ljust(112, b"\0")
    words = [
        0x710000FF,  # 62 cmp w7, #0 (the game always transfers to the view)
        0xB9404BE7,  # cell 18
        0x52800020,
        0x1A870007,  # w7 = EQ ? 1 : w7
        0x710008FF,
        relative(0x54000009, 67, RUN),  # unsigned <= 2
        0x71000CFF,
        0x14000006,  # 69 skip loop failure handler
        0xD2F00000,  # 70 EFI_DEVICE_ERROR
        0x91001C00,
        0xA9477BF3,
        0x910203FF,
        0xD65F03C0,
        relative(0x54000000, 75, READ),
        0x710010FF,  # 76
        relative(0x54000000, 77, WRITE),
        0x710014FF,
        0xAA1F03E0,  # EFI_SUCCESS
        relative(0x54000000, 80, RETURN),
        0x17FFFFF5,  # 81 invalid request to FAIL
        0xF9401A60,  # 82 ReadKeyStroke(ConIn, &key)
        0x910183E1,
        0xF9400408,
        0xD63F0100,
        0x7940C7E1,  # UnicodeChar at sp + 98
        relative(0xB4000000, 87, REPLY),
        0xD2F00001,  # EFI_NOT_READY
        0x91001821,
        0xEB01001F,
        relative(0x54000001, 91, FAIL),
        0x12800001,  # -1
        0x14000009,  # 93 to REPLY
        0xF9402260,  # 94 OutputString(ConOut, text)
        0x910183E1,
        0x394143E2,  # low byte of cell 20
        0xB9000022,  # UTF-16 character and NUL
        0xF9400408,
        0xD63F0100,
        relative(0xB5000000, 100, FAIL),
        0x52800021,  # 1
        0xB9004FE1,  # 102 cell 19
        0x52800047,  # resume driver
        jump(104, RUN),
    ]
    assert len(head) == (FAIL - 8) * 4
    assert len(head) + 4 * len(words) == SLOTS * 4
    return head + pack(f"<{len(words)}I", *words)


def image(entry_bytes: bytes, slots: bytes) -> bytes:
    if len(slots) != 3 * SLOT:
        raise ValueError("expected three 4096-byte slots")
    payload = entry_bytes + slots
    raw = (len(payload) + 511) & -512
    size = (4096 + len(payload) + 4095) & -4096
    header = bytearray(512)
    header[:2] = b"MZ"
    pack_into("<I", header, 60, 64)
    pack_into("<4sHHIIIHH", header, 64, b"PE\0\0", 0xAA64, 1, 0, 0, 0, 240, 0x22)
    opt = 88
    pack_into("<H2xIIIIIQII", header, opt, 0x20B, raw, 0, 0, 4096, 4096, 0, 4096, 512)
    pack_into("<IIIH", header, opt + 56, size, 512, 0, 10)  # EFI application
    pack_into("<I", header, opt + 108, 16)  # empty data directories
    pack_into(
        "<8sIIII12xI",
        header,
        opt + 240,
        b".text",
        len(payload),
        4096,
        raw,
        512,
        0x60000020,
    )
    return bytes(header) + payload.ljust(raw, b"\0")
