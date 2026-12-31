"""A small Elman language model with ReLU, BF16 embeddings and two projections."""

from functools import partial

from ..core import POS, Graph, read, write
from ..fixed import fixed_tables
from ..model import Model


def constants():
    offsets, data = fixed_tables((10,))
    return offsets, data.tobytes()


class RecurrentGraph(Graph):
    def __init__(self, offsets, programs, *, hidden, vocab):
        super().__init__(offsets, programs)
        self.hidden, self.vocab = hidden, vocab
        # The initial hidden state is zero in fresh CPU RAM.
        self.state = 16
        self.embedding = self.state + hidden
        self.next_state = self.embedding + hidden
        self.logits = self.next_state + hidden
        self.high = self.logits + vocab
        self.low = self.high + max(hidden, vocab)
        self.table = self.low + max(hidden, vocab)
        self.scratch = self.table + 256 * hidden

    def position(self):
        h = self.hidden
        self.gain(self.tensor("embedding", self.vocab, h), False, self.embedding, POS)
        self.linear("recurrent", self.state, self.next_state, h, h, 10)
        self.stage(
            "sum",
            h,
            1,
            [read(0, self.next_state), read(1, self.embedding)],
            [write(1, self.state)],
        )
        self.stage("maximum", h, 1, [read(0, self.state)], [write(1, self.state)])

    def project(self):
        self.linear("lm_head", self.state, self.logits, self.vocab, self.hidden, 10)
        self.select(self.logits)


def configure(config) -> Model:
    h, v, limit = (
        config.get(key)
        for key in ("hidden_size", "vocab_size", "max_position_embeddings")
    )
    if any(type(n) is not int or n < 1 for n in (h, v, limit)) or max(h, v) > 1000000:
        raise ValueError("invalid recurrent model dimensions")
    return Model(
        config["model_type"],
        limit,
        v,
        constants,
        partial(RecurrentGraph, hidden=h, vocab=v),
    )
