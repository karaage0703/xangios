"""Generate SUBLEQ for greedy verification of a causal block of positions."""

from .core import POS, SLOT
from .predict import propose


class Draft:
    """The leading input is real. Only its successors are guesses.

    The model must project solely from prefill_state, with no persistent
    per-position writes except causal KV and the selected token and score.
    """

    def __init__(self, batch, graph, last, size, vocab, tok):
        if not getattr(graph, "supports_draft", False):
            raise ValueError("model does not support draft verification")
        self.batch, self.tokens = batch, graph.tokens
        self.last, self.size, self.vocab = last, size, vocab
        self.tok = tok
        p = batch.p
        self.active, self.expected = p.var(), p.var()
        self.restore = p.label()
        self.head = None

    def prepare(self):
        b = self.batch
        p = b.p
        end, bounded, safe = (p.label() for _ in range(3))
        begin = p.var()
        p.set(self.active, 0)
        # Batch.last is still bounded by the last prompt position here.
        p.le(b.first, b.last, end)
        p.le(self.last, b.first, end)
        # Never evict a live local KV entry on a rejected path.
        p.le(b.window - 1, b.first, end)
        p.add(b.last, b.first, self.size - 1)
        p.le(b.last, self.last, bounded)
        p.set(b.last, self.last)
        p.mark(bounded)
        p.le(b.last, b.window - 1, safe)
        p.set(b.last, b.window - 1)
        p.mark(safe)
        p.add(begin, b.prefill, 2)
        self.propose(begin, end)
        p.le(b.last, b.first, end)
        p.set(self.active, 1)
        p.mark(end)

    def propose(self, begin, end):
        b = self.batch
        propose(b.p, b.ram, self.tokens, begin, b.first, b.last, self.vocab, self.tok)

    def rewind(self):
        b = self.batch
        p = b.p
        done = p.label()
        p.le(self.active, 0, done)
        p.set(b.offset, 0)
        if self.head:
            p.set(self.head.at, -1)
        p.mark(self.restore)
        p.write(b.ram, POS, b.first)
        p.write(b.ram, SLOT, b.slot)
        # Projection overwrites the guessed successor. The last position
        # produces a bonus token without a corresponding guess.
        ready = p.label()
        p.le(b.last, b.first, ready)
        addr = p.var()
        p.add(addr, self.tokens + 1, b.first)
        p.read(self.expected, b.ram, addr)
        p.mark(ready)
        if self.head:
            p.le(0, self.head.at, self.head.load)
        b.transfer(False)
        p.mark(done)

    def verify(self, advance):
        b = self.batch
        p = b.p
        p.le(self.active, 0, advance)
        p.le(b.last, b.first, advance)
        addr, actual, diff = p.var(), p.var(), p.var()
        p.add(addr, self.tokens + 1, b.first)
        p.read(actual, b.ram, addr)
        p.sub(diff, actual, self.expected)
        # On mismatch advance normally from the corrected token. Future
        # KV slots are unread until recomputed at their own position.
        p.le(diff, -1, advance)
        p.le(1, diff, advance)
        p.add(b.first, b.first, 1)
        p.add(b.slot, b.slot, 1)
        p.add(b.offset, b.offset, b.width)
        p.jump(self.restore)
