"""Assemble the complete request path, from physical input through the last byte."""

from . import bpe, split
from .core import SCORE_OUT
from .lower import Linker
from .ports import HALT, LIMIT, MODE, MODEL_SIZE, REQUEST, RESULT, SCORE, SIZE, Reg


def select_model(p, choices):
    """An explicit type must match one of the installed model images."""
    for name, target in [("auto", choices[0][1]), *choices]:
        miss = p.label()
        n = Reg(MODEL_SIZE)
        p.le(n, len(name) - 1, miss)
        p.le(len(name) + 1, n, miss)
        byte = p.var()
        for i, b in enumerate(name.encode("ascii")):
            p.read(byte, 2, i)
            p.le(byte, b - 1, miss)
            p.le(b + 1, byte, miss)
        p.jump(target)
        p.mark(miss)
    p.trap()


def copy(p, src, start, n, dst, base, vocab):
    i, x, offset = p.var(), p.var(), p.var()
    loop, end = p.label(), p.label()
    p.set(i, 0)
    p.mark(loop)
    p.le(n, i, end)
    p.add(offset, i, start)
    p.read(x, src, offset)
    p.require(0, x)
    p.require(x, vocab - 1)
    p.add(offset, i, base)
    p.write(dst, offset, x)
    p.add(i, i, 1)
    p.jump(loop)
    p.mark(end)


def boot(
    p,
    graph,
    vocab,
    ports,
    rom,
    tok=None,
    *,
    text_stop=None,
    batch_size=1,
    draft_batch=1,
    proposal_tree=False,
):
    if text_stop is not None and (
        tok is None or type(text_stop) is not int or not 0 <= text_stop < vocab
    ):
        raise ValueError("text stop needs a token ID in this tokenizer")
    mode, size, requested = Reg(MODE), Reg(SIZE), Reg(REQUEST)
    result, score, limit = Reg(RESULT), Reg(SCORE), Reg(LIMIT)
    total, cutoff, last, begin = p.var(), p.var(), p.var(), p.var()
    encoded = p.ram(1, 1)
    interpret, ready, words, decode, encode, end = [p.label() for _ in range(6)]
    # Input modes 0 and 3 already carry integer IDs.
    p.le(mode, 0, interpret)
    p.le(3, mode, interpret)
    if tok is None:
        p.trap()
    else:
        ends, special = p.ram(1, 1), p.ram(1, 1)
        chunks = p.var()
        utf = split.split(p, tok, 0, size, ends, special, chunks)
        bpe.encode(p, tok, 0, size, ends, special, chunks, encoded, total)
        p.jump(ready)
    p.mark(interpret)
    p.require(size, graph.length)
    p.set(total, size)
    copy(p, 0, 0, total, encoded, 0, vocab)
    p.mark(ready)
    p.le(3, mode, decode)
    p.le(2, mode, encode)
    p.require(1, total)
    p.require(1, requested)
    explicit = p.label()
    p.le(0, limit, explicit)
    p.set(limit, graph.length)
    p.mark(explicit)
    p.require(limit, graph.length)
    p.require(total, limit)
    p.sub(cutoff, total, 2)
    p.add(last, cutoff, requested)
    p.add(begin, graph.tokens, total)
    p.require(last, graph.length - 1)
    p.sub(limit, limit, 1)
    p.require(last, limit)
    copy(p, encoded, 0, total, ports[0], graph.tokens, vocab)
    Linker(p, graph, ports, rom).stages(
        cutoff,
        last,
        text_stop=text_stop,
        batch_size=batch_size,
        draft_batch=draft_batch,
        proposal_tree=proposal_tree,
        vocab=vocab,
        tok=tok,
    )
    p.read(score, ports[0], SCORE_OUT)
    p.set(total, requested)
    p.le(mode, 0, words)
    copy(p, ports[0], begin, total, encoded, 0, vocab)
    p.mark(decode)
    if tok is None:
        p.trap()
    else:
        raw, length = p.ram(1, 0), p.var()
        bpe.decode(p, tok, encoded, total, raw, length)
        split.replace_invalid(p, utf, raw, length, 1, result)
        p.jump(end)
    p.mark(words)
    copy(p, ports[0], begin, total, 1, 0, vocab)
    p.set(result, total)
    p.jump(end)
    p.mark(encode)
    copy(p, encoded, 0, total, 1, 0, vocab)
    p.set(result, total)
    p.mark(end)
    p.jump(HALT)
