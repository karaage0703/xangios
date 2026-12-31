"""Model-independent SBQ3 schedule compiler. No weights or input IDs."""

import struct
from pathlib import Path
from typing import NamedTuple

from .cache import CacheLayout
from .kernels import kernels

HERE = Path(__file__).resolve().parents[2] / "apps/inference"
SCORE_OUT, POS, HIST, DIST, PC, START, SLOT, PAST_SLOT = range(8, 16)


def check_shape(inputs, outputs, limit=None):
    length = inputs + outputs - 1
    if min(inputs, outputs) < 1:
        raise ValueError("input and output counts must both be positive")
    if limit is not None and length > limit:
        raise ValueError(
            f"{inputs} inputs + {outputs} outputs - 1 = {length} positions exceeds context {limit}"
        )
    # The CPU indexes each bank with signed 32-bit cursors and 64-bit word offsets.
    if length > 0x7FFFFFFF // 2:
        raise ValueError("shape exceeds 32-bit transfer operand range")
    return length


class Bank(NamedTuple):
    base: int
    count: int
    stride: int
    current: int
    past: int

    def store(self, cell, offset):
        return write(
            cell,
            self.base + offset,
            selector=self.current,
            count=self.count,
            scale=self.stride,
        )

    def load(self, cell, offset, step=0):
        return read(
            cell,
            self.base + offset,
            0,
            step,
            index=17,
            count=self.count,
            scale=self.stride,
        )


C = 1 << 29


def read(cell, base, row=1, step=0, *, port=0, index=-1, count=0, scale=1):
    return cell, port, base, row, step, index, count, scale


def write(cell, base, row=1, step=0, *, selector=-1, count=0, scale=1):
    return cell, base, row, step, selector, count, scale


class Graph:
    """Subclasses supply scratch offsets, position computation and projection."""

    cache = CacheLayout((), 1, 1)

    def __init__(self, offsets, programs):
        self.rom = offsets
        self.names = list(programs)
        self.tensors = []
        self.stages = []
        self.labels = {}
        self.fixups = []
        self.tokens = 0
        self.result = 0
        self.score = 1
        self.length = 1

    def tensor(self, key, *shape):
        self.tensors.append((key + ".weight", shape))
        return 1 + len(self.tensors)

    def stage(
        self, name, rows, steps, inputs, outputs, init=None, every=False, jump=-1
    ):
        values = [0] * 24
        values[18:23] = [-C, 0, C, -1, 1]
        for k, v in (init or {}).items():
            values[k] = v
        words = [
            self.names.index(name),
            rows,
            steps,
            len(inputs),
            len(outputs),
            int(every),
            jump,
            *values,
        ]
        for op in inputs + outputs:
            words.extend(op)
        self.stages.append(struct.pack(f"<{len(words)}i", *words))

    def unary(self, name, src, dst, rows, cell=0, init=None):
        self.stage(name, rows, 1, [read(0, src)], [write(cell, dst)], init)

    def mul(self, a, b, dst, rows, shift, broadcast=False):
        self.stage(
            f"mul{shift}",
            rows,
            1,
            [read(0, a), read(1, b, 0 if broadcast else 1)],
            [write(9, dst)],
        )

    def gain(self, port, centered, dst, lookup=None):
        inputs = []
        if lookup is not None:
            inputs.append(read(17, lookup, 0))
            inputs.append(read(2, self.tokens, 0, index=17, count=self.length))
            inputs.append(
                read(1, 0, port=port, index=2, count=self.vocab, scale=self.hidden)
            )
        else:
            inputs.append(read(1, 0, port=port))
        inputs.append(
            read(0, self.rom["gain", centered], 0, port=1, index=1, count=65536)
        )
        self.stage("move", self.hidden, 1, inputs, [write(0, dst)])

    def linear(self, name, src, dst, rows, width, scale=15):
        self.stage(
            "digits",
            width,
            128,
            [read(0, src)],
            [write(2, self.table + 127, 256, -1), write(3, self.table + 128, 256, 1)],
            every=True,
        )
        self.linear_from_digits(name, dst, rows, width, scale)

    def linear_from_digits(self, name, dst, rows, width, scale=15):
        """Reuse a live lookup table from the same input vector and width."""
        port = self.tensor(name, rows, width)
        inputs = [read(0, 0, width, 1, port=port)]
        for i, digit in enumerate(("high", "low")):
            inputs.append(
                read(i + 1, self.rom[digit, scale], 0, port=1, index=0, count=65536)
            )
        for i in range(2):
            inputs.append(read(i + 3, self.table, 0, 256, index=i + 1, count=256))
        self.stage(
            "fold", rows, width, inputs, [write(5, self.high), write(6, self.low)]
        )
        self.stage(
            "combine", rows, 1, [read(0, self.high), read(1, self.low)], [write(3, dst)]
        )

    def bank(self, layer):
        offset, count, stride, ring = self.cache.region(self.length, layer)
        return Bank(
            self.tokens + self.length + 1 + offset,
            count,
            stride,
            SLOT if ring else POS,
            PAST_SLOT if ring else HIST,
        )

    def diff(self, left, right, dest, n):
        self.stage(
            "difference", n, 1, [read(0, right), read(1, left)], [write(1, dest)]
        )

    def label(self, name):
        if name in self.labels:
            raise ValueError("duplicate label")
        self.labels[name] = len(self.stages)

    def choose(self, location, limit, done, more=None, *, advance=False, other=None):
        # HIST advances until it reaches POS; POS advances until the final input.
        here = len(self.stages)
        self.fixups.append((here, 2, done))
        if more is not None:
            self.fixups.append((here, 3, more))
        inputs = [read(0, location)]
        if other is not None:
            inputs.append(read(1, other))
        outputs = [write(2, PC)]
        if advance:
            outputs.append(write(0, location))
        self.stage(
            "advance" if advance else "branch",
            1,
            1,
            inputs,
            outputs,
            {1: limit or 0, 3: here + 1},
            jump=PC,
        )

    def scan(self, layer, bank):
        local = self.cache.local[layer] and self.length > self.cache.window
        if local:
            # Inclusive window [max(0, p-window+1), p]. Save its first index.
            self.stage(
                "sum",
                1,
                1,
                [read(0, POS)],
                [write(1, HIST)],
                {1: 1 - self.cache.window},
            )
            self.stage(
                "maximum", 1, 1, [read(0, HIST)], [write(1, HIST), write(1, START)]
            )
        else:
            self.stage("move", 1, 1, [], [write(0, HIST)])
        self.label(("scan", layer))
        if self.cache.local[layer]:
            self.diff(POS, HIST, DIST, 1)
            if local:
                self.stage(
                    "history_slot",
                    1,
                    1,
                    [read(0, SLOT), read(1, DIST)],
                    [write(0, PAST_SLOT)],
                    {3: 1 - self.cache.window},
                )
        self.pair_score(layer, bank)
        self.choose(HIST, 0, ("first", layer), other=START if local else None)
        self.mix()
        self.choose(HIST, self.length, ("continue", layer))
        self.label(("first", layer))
        self.seed()
        self.label(("continue", layer))
        self.choose(
            HIST, 0, ("finish", layer), ("scan", layer), advance=True, other=POS
        )
        self.label(("finish", layer))
        self.unary("move", self.mix_buffer, self.context_out, self.heads_width)

    def select(self, logits):
        self.stage(
            "argmax",
            1,
            self.vocab,
            [read(0, logits, 0, 1)],
            [
                write(4, self.tokens + 1, selector=POS, count=self.length),
                write(2, self.score),
            ],
            {2: -C},
        )

    def layout(self, length):
        self.length = length
        self.tokens = self.scratch
        # Only indexed offsets are 64 bit. SBQ3 encodes base addresses as int32.
        end = self.tokens + length + 1
        if end > 0x7FFFFFFF:
            raise ValueError("token base exceeds transfer range")
        for layer in range(len(self.cache.local)):
            if self.bank(layer).base + self.cache.span - 1 > 0x7FFFFFFF:
                raise ValueError("cache base exceeds transfer range")
        self.words = end + self.cache.words(length)

    def position(self):
        raise NotImplementedError

    def project(self):
        raise NotImplementedError

    def build(self, inputs=1, outputs=1):
        self.layout(check_shape(inputs, outputs))
        self.inputs, self.outputs = inputs, outputs
        self.result, self.score = self.tokens + inputs, SCORE_OUT
        self.label("position")
        self.position()
        self.choose(POS, inputs - 2, "advance")
        self.project()
        self.label("advance")
        if self.cache.local_stride and self.length > self.cache.window:
            self.stage(
                "next_slot",
                1,
                1,
                [read(0, SLOT)],
                [write(0, SLOT)],
                {1: self.cache.window},
            )
        self.choose(POS, self.length - 1, "exit", "position", advance=True)
        self.label("exit")
        return self

    def wire(self):
        blocks = list(self.stages)
        for i, cell, name in self.fixups:
            data = bytearray(blocks[i])
            struct.pack_into("<i", data, 4 * (7 + cell), self.labels[name])
            blocks[i] = data
        # Each frame executes at most once per (position, past position).
        fuel = len(blocks) * self.length * (self.length + 1) // 2
        if fuel >= 1 << 64:
            raise ValueError("transfer count exceeds the 64-bit execution budget")
        return (
            struct.pack(
                "<10IQQ",
                0x33514253,
                self.inputs,
                self.tokens,
                len(self.names),
                len(blocks),
                len(self.tensors),
                self.names.index("next"),
                self.outputs,
                self.result,
                self.score,
                self.words,
                fuel,
            )
            + b"".join(name.encode().ljust(16, b"\0") for name in self.names)
            + b"".join(blocks)
        )


def checked_kernels():
    """Verify every stored program before mapping weights or starting a CPU."""
    code = kernels()
    if set(code) != {p.stem for p in HERE.glob("*.bin")}:
        raise ValueError("unexpected SUBLEQ program set")
    for name, data in code.items():
        if (HERE / (name + ".bin")).read_bytes() != data:
            raise ValueError(f"unexpected program {name}")
    return code
