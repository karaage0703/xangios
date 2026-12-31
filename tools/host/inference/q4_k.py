"""Offline importer for the Muse Glimmer 1.5 30B text-only Q4_K GGUF."""

import ctypes
import math
import os
import stat
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.inference.models import muse

LAYERS = len(muse.CACHE.local)
OPS = {
    "input_layernorm": "attn_norm",
    "self_attn.v_proj": "attn_v",
    "self_attn.k_proj": "attn_k",
    "self_attn.q_proj": "attn_q",
    "self_attn.gate_proj": "attn_gate",
    "self_attn.o_proj": "attn_output",
    "post_attention_layernorm": "post_attention_norm",
    "pre_feedforward_layernorm": "ffn_norm",
    "mlp.gate_proj": "ffn_gate",
    "mlp.up_proj": "ffn_up",
    "mlp.down_proj": "ffn_down",
    "post_feedforward_layernorm": "post_ffw_norm",
}
# Only this variant has the expected row order and fixed Q/K gains.
META = {
    "general.architecture": (8, "muse-glimmer"),
    "general.file_type": (4, 14),
    "general.quantization_version": (4, 2),
    "muse-glimmer.block_count": (4, LAYERS),
    "muse-glimmer.embedding_length": (4, muse.H),
    "muse-glimmer.feed_forward_length": (4, muse.FF),
    "muse-glimmer.attention.head_count": (4, muse.HEADS // 128),
    "muse-glimmer.attention.head_count_kv": (4, muse.V // 128),
    "muse-glimmer.attention.layer_norm_rms_epsilon": (
        6,
        struct.unpack("<f", struct.pack("<f", 1e-5))[0],
    ),
    "muse-glimmer.attention.key_length": (4, 128),
    "muse-glimmer.attention.value_length": (4, 128),
    "muse-glimmer.attention.sliding_window": (4, muse.WINDOW),
    "muse-glimmer.attention.sliding_window_pattern": (9, bytes(muse.CACHE.local)),
    "muse-glimmer.rope.dimension_count": (4, 128),
    "muse-glimmer.rope.freq_base": (6, 500000.0),
    "muse-glimmer.rope.freq_base_swa": (6, 500000.0),
    "muse-glimmer.vocab_size": (4, muse.VOCAB),
}


def name_of(key):
    short = key.removesuffix(".weight").removeprefix("model.language_model.")
    if short.startswith("layers."):
        _, layer, op = short.split(".", 2)
        return f"blk.{layer}.{OPS[op]}.weight"
    names = {"lm_head": "output", "embed_tokens": "token_embd", "norm": "output_norm"}
    return names[short] + ".weight"


def exact(f, size):
    data = f.read(size)
    if len(data) != size:
        raise ValueError("truncated Muse GGUF")
    return data


class Header:
    """Bound reads and discard tokenizer arrays. Snapshot BPE remains authoritative."""

    def __init__(self, f):
        self.f = f
        self.remaining = 32 << 20
        self.items = 1 << 20

    def read(self, n):
        self.remaining -= n
        if self.remaining < 0:
            raise ValueError("GGUF header exceeds 32 MiB")
        return exact(self.f, n)

    def number(self, fmt):
        return struct.unpack("<" + fmt, self.read(struct.calcsize("<" + fmt)))[0]

    def string(self, limit=1 << 20):
        n = self.number("Q")
        if n > limit:
            raise ValueError("oversized GGUF string")
        return self.read(n).decode("utf8")

    def value(self, kind):
        formats = "BbHhIif?  Qqd"
        if kind == 8:
            return self.string()
        if kind == 9:
            item, n = self.number("I"), self.number("Q")
            self.items -= n
            if self.items < 0 or item >= len(formats) or item == 9:
                raise ValueError("invalid GGUF array")
            if item == 8:
                for _ in range(n):
                    self.string()
            else:
                raw = self.read(n * struct.calcsize("<" + formats[item]))
                if item == 7:
                    if any(x > 1 for x in raw):
                        raise ValueError("invalid GGUF boolean array")
                    return raw
            return None
        if kind >= len(formats):
            raise ValueError("unknown GGUF type")
        if kind == 7:
            flag = self.number("B")
            if flag > 1:
                raise ValueError("invalid GGUF boolean")
            return bool(flag)
        return self.number(formats[kind])

    def check(self, count):
        magic, version, tensors, fields = struct.unpack("<4sIQQ", self.read(24))
        if (magic, version, tensors) != (b"GGUF", 3, count) or fields > 1024:
            raise ValueError("unexpected Muse GGUF header")
        seen = set()
        for _ in range(fields):
            key = self.string(256)
            if not key or key in seen:
                raise ValueError("empty or duplicate GGUF key")
            seen.add(key)
            kind = self.number("I")
            value = self.value(kind)
            if key in META and (kind, value) != META[key]:
                raise ValueError(f"unexpected GGUF {key}")
            if key == "general.alignment" and (kind, value) != (4, 32):
                raise ValueError("expected 32-byte GGUF alignment")
        if missing := META.keys() - seen:
            raise ValueError(f"missing GGUF field {min(missing)}")


def inspect(f, tensors):
    info = os.fstat(f.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > 16 << 30:
        raise ValueError("expected a regular GGUF file up to 16 GiB")
    expected = {name_of(k): shape for k, shape in tensors}
    norms = {
        f"blk.{layer}.attn_{axis}_norm.weight": value
        for layer in range(LAYERS)
        for axis, value in (("q", 3.87), ("k", 1.0))
    }
    expected.update(dict.fromkeys(norms, (128,)))
    h = Header(f)
    h.check(len(expected))
    spans = []
    while expected:
        name = h.string(64)
        shape = expected.pop(name, None)
        if shape is None or h.number("I") != len(shape):
            raise ValueError(f"unexpected GGUF tensor or rank {name!r}")
        dims = tuple(h.number("Q") for _ in shape)[::-1]
        kind, offset = h.number("I"), h.number("Q")
        matrix = len(shape) == 2
        if (
            dims != shape
            or kind != (12 if matrix else 0)
            or (matrix and shape[1] % 256)
        ):
            raise ValueError(f"invalid GGUF dimensions or type for {name}")
        size = math.prod(shape)
        spans.append((offset, size // 256 * 144 if matrix else size * 4, name))
    base = (f.tell() + 31) & ~31
    end = 0
    locations = {}
    for offset, size, name in sorted(spans):
        if offset != (end + 31) & ~31:
            raise ValueError(f"invalid GGUF offset for {name}")
        locations[name] = base + offset
        end = offset + size
    if base + end != info.st_size:
        raise ValueError("unexpected GGUF data length")
    for name, value in norms.items():
        f.seek(locations[name])
        if exact(f, 512) != struct.pack("<f", value) * 128:
            raise ValueError(f"unexpected fixed gain {name}")
    return locations


def direct_rom(offsets, rom):
    data = bytearray(rom)
    for i in range(65536):
        biased = (i if i < 32768 else i - 65536) + 128
        for bits in (13, 15):
            struct.pack_into(
                "<i", data, 4 * (offsets["high", bits] + i), (biased >> 8) + 128
            )
            struct.pack_into("<i", data, 4 * (offsets["low", bits] + i), biased & 255)
    return bytes(data)


def converter(tmp):
    lib = Path(tmp) / "q4_k.so"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-O3",
            "-fopenmp",
            "-fPIC",
            "-shared",
            Path(__file__).with_suffix(".c"),
            "-lm",
            "-o",
            lib,
        ],
        check=True,
    )
    project = ctypes.CDLL(str(lib.resolve())).project
    project.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    return project


def convert(f, out, project, name, shape):
    if len(shape) == 1:
        for (x,) in struct.iter_unpack("<f", exact(f, 4 * shape[0])):
            gain = x - int(name.startswith("blk."))
            if not abs(gain) < 16:
                raise ValueError(f"invalid gain in {name}")
            out.write(struct.pack("<f", gain)[2:])
        return
    rows, width = shape
    scale = {"token_embd.weight": 0, "output.weight": 8192}.get(name, 32768)
    qk = name.endswith((".attn_q.weight", ".attn_k.weight"))
    # Read a complete Q/K head at a time. GGUF interleaves the two RoPE halves.
    chunk = 128 if qk else (1 << 23) // width
    for start in range(0, rows, chunk):
        count = min(rows - start, chunk) * width
        raw = exact(f, count // 256 * 144)
        buf = ctypes.create_string_buffer(count * 2)
        if project(raw, buf, count // 256, scale):
            raise ValueError(f"invalid Q4_K block in {name} starting at row {start}")
        if qk:
            view = memoryview(buf).cast("B", (128, width * 2))
            for half in (0, 1):
                out.write(view[half::2].tobytes())
        else:
            out.write(buf)


def stamp(f):
    info = os.fstat(f.fileno())
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass
class Bank:
    source: Path
    tensors: list
    locations: dict
    original: tuple
    bindings: bytes

    def write(self, destination):
        # Compile the text image before expanding 52 GiB of weights. Check that
        # the file is still the one whose directory we validated before boot.
        with self.source.open("rb") as f, TemporaryDirectory() as tmp:
            if stamp(f) != self.original:
                raise ValueError("GGUF changed after validation")
            project = converter(tmp)
            with destination.open("xb") as out:
                records = struct.iter_unpack("<3Q", self.bindings)
                for (key, shape), (_, start, length) in zip(
                    self.tensors, records, strict=True
                ):
                    name = name_of(key)
                    f.seek(self.locations[name])
                    convert(f, out, project, name, shape)
                    if out.tell() != start + length:
                        raise ValueError(f"wrong converted length for {name}")
                if stamp(f) != self.original:
                    raise ValueError("GGUF changed during conversion")
                out.flush()
                os.fsync(out.fileno())


def prepare(source, tensors):
    with source.open("rb") as f:
        original = stamp(f)
        locations = inspect(f, tensors)
    data = bytearray()
    start = 0
    for _, shape in tensors:
        length = 2 * math.prod(shape)
        data.extend(struct.pack("<3Q", 0, start, length))
        start += length
    return Bank(source, tensors, locations, original, bytes(data))
