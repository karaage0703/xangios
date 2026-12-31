"""Build and verify XSQT v1 program tables for the boot images and host tests."""

from struct import Struct

HEADER = Struct("<4sII")
ENTRY = Struct("<II")
COUNT = Struct("<I")
INSTRUCTION = Struct("<HHH")
UINT32_MAX = 2**32 - 1


def _length(count):
    if not 1 <= count <= 65535:
        raise ValueError("instruction count cannot encode a forward exit")
    return COUNT.size + count * INSTRUCTION.size


def from_slot(slot):
    """Strip a legacy page only when its count and zero fill agree."""
    if len(slot) != 4096:
        raise ValueError("expected a 4 KiB slot")
    size = _length(COUNT.unpack_from(slot)[0])
    if size > len(slot) or any(slot[size:]):
        raise ValueError("invalid legacy slot")
    return slot[:size]


def _validate(body):
    if len(body) < COUNT.size:
        raise ValueError("missing instruction count")
    (count,) = COUNT.unpack_from(body)
    if len(body) != _length(count):
        raise ValueError("program length mismatch")
    for pc, (a, b, target) in enumerate(INSTRUCTION.iter_unpack(body[COUNT.size :])):
        if a >= 24 or b >= 24 or not pc < target <= count:
            raise ValueError(f"invalid instruction at {pc}")


def body(data):
    """Accept either a zero-filled v0 slot or the exact counted byte sequence."""
    raw = from_slot(data) if len(data) == 4096 else data
    _validate(raw)
    return raw


def _first_offset(count):
    if not 1 <= count <= (UINT32_MAX - HEADER.size) // ENTRY.size:
        raise ValueError("invalid table size")
    return HEADER.size + ENTRY.size * count


def build(programs):
    """Pack counted, unpadded programs in ID order."""
    count = len(programs)
    start = _first_offset(count)
    table = bytearray(HEADER.pack(b"XSQT", 1, count))
    data = bytearray()
    for body in programs:
        _validate(body)
        padding = -len(body) % 4
        if len(body) + padding > UINT32_MAX - start:
            raise ValueError("image exceeds 32-bit offsets")
        table.extend(ENTRY.pack(start, len(body)))
        data.extend(body)
        data.extend(bytes(padding))
        start += len(body) + padding
    return bytes(table + data)


def lookup(image, program_id, *, capacity=UINT32_MAX):
    """Validate the entire image before exposing the selected byte range."""
    if not HEADER.size <= len(image) <= min(capacity, UINT32_MAX):
        raise ValueError("invalid image size")
    magic, version, count = HEADER.unpack_from(image)
    if (magic, version) != (b"XSQT", 1):
        raise ValueError("unsupported program table")
    expected = _first_offset(count)
    if (
        expected > len(image)
        or type(program_id) is not int
        or not 0 <= program_id < count
    ):
        raise ValueError("truncated table or invalid ID")
    for index in range(count):
        start, size = ENTRY.unpack_from(image, HEADER.size + index * ENTRY.size)
        # Canonical placement excludes gaps, aliases, overlaps and unaligned starts.
        if start != expected or size > len(image) - start:
            raise ValueError("invalid program range")
        end = start + size
        expected = end + (-end % 4)
        if expected > len(image) or any(image[end:expected]):
            raise ValueError("invalid alignment padding")
        _validate(image[start:end])
        if index == program_id:
            selected = start, size
    if expected != len(image):
        raise ValueError("trailing bytes")
    return selected


def run(image, program_id, cells, *, capacity=UINT32_MAX):
    """Return a fresh 24-cell state only after normal termination."""
    if type(image) is not bytes:
        raise ValueError("expected immutable image bytes")
    start, size = lookup(image, program_id, capacity=capacity)
    mem = list(cells)
    if len(mem) != 24 or any(
        type(x) is not int or not -(2**31) <= x < 2**31 for x in mem
    ):
        raise ValueError("expected 24 signed 32-bit cells")
    count = (size - COUNT.size) // INSTRUCTION.size
    pc = 0
    while pc < count:
        a, b, target = INSTRUCTION.unpack_from(
            image, start + COUNT.size + pc * INSTRUCTION.size
        )
        value = mem[b] - mem[a]
        if not -(2**31) <= value < 2**31:
            raise OverflowError(f"subtraction at {pc}")
        mem[b] = value
        pc = target if value <= 0 else pc + 1
    return mem
