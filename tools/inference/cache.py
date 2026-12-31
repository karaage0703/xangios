"""Word offsets of interleaved local and full-history KV banks."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CacheLayout:
    # One flag per layer, in execution order. A single shared local window.
    local: tuple[bool, ...]
    window: int
    span: int  # words per position per layer, including both key and value

    def __post_init__(self):
        if (
            self.window <= 0
            or self.span <= 0
            or not all(type(x) is bool for x in self.local)
        ):
            raise ValueError("invalid cache layout")

    @property
    def local_stride(self):
        return self.local.count(True) * self.span

    @property
    def full_stride(self):
        return self.local.count(False) * self.span

    def words(self, length):
        return min(self.window, length) * self.local_stride + length * self.full_stride

    def region(self, length, layer):
        """Return offset, count, stride and whether the index must wrap."""
        if length < 1 or not 0 <= layer < len(self.local):
            raise ValueError("invalid cache length or layer")
        slots = min(length, self.window)
        flag = self.local[layer]
        offset = self.local[:layer].count(flag) * self.span
        if flag:
            return offset, slots, self.local_stride, slots < length
        return slots * self.local_stride + offset, length, self.full_stride, False
