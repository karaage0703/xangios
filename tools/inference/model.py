"""The configuration returned by a model adapter."""

from collections.abc import Callable
from dataclasses import dataclass

from .core import Graph


@dataclass(frozen=True)
class Model:
    name: str
    capacity: int
    vocab: int
    constants: Callable[[], tuple[dict, bytes]]
    graph: Callable[[dict, dict], Graph]
    context_env: str | None = None
    tokenizer: Callable | None = None

    def context_limit(self, request="auto"):
        if request == "auto":
            return self.capacity
        if type(request) not in (int, str):
            raise ValueError("expected context length as integer or auto")
        try:
            limit = int(request)
        except ValueError:
            raise ValueError("expected context length as integer or auto") from None
        if not 1 <= limit <= self.capacity:
            raise ValueError(
                f"context {limit} outside the model range 1..{self.capacity}"
            )
        return limit
