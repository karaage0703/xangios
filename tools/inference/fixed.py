"""Fixed tables for BF16 projections and Q16 embeddings."""

import math
import struct
from array import array

from .core import C


def bf(bits):
    return struct.unpack("<f", struct.pack("<I", bits << 16))[0]


def fixed_tables(scales):
    data = array("i")
    offsets = {}

    def add(key, values):
        offsets[key] = len(data)
        data.extend(values)

    # Fixed data, independent of model and prompt. Code 256 is out of range
    # for the next bounded transfer and rejects invalid values.
    values = [bf(i) for i in range(65536)]
    for bits in scales:
        q = [round(v * 2**bits) if math.isfinite(v) else 32768 for v in values]
        add(
            ("high", bits),
            ((v + 128) // 256 + 128 if -32768 <= v < 32640 else 256 for v in q),
        )
        add(("low", bits), ((v + 128) % 256 for v in q))
    for centered in (False, True):
        add(
            ("gain", centered),
            (round((v + int(centered)) * 65536) if abs(v) < 16 else C for v in values),
        )
    if data.itemsize != 4 or struct.pack("=I", 1) != struct.pack("<I", 1):
        raise RuntimeError("requires little-endian int32")
    return offsets, data
