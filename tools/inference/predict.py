"""Compile suffix predictors. Only the decimal dictionary is built on the host."""


def decimals(tok, vocab):
    # Muse isolates at most three digits and takes exact BPE hits first.
    # Exclude any spelling intercepted (even in part) by an added token.
    model = tok["model"]
    if not model["ignore_merges"]:
        return None
    added = [
        t["content"]
        for t in tok["added_tokens"]
        if t["content"].isascii() and t["content"].isdigit()
    ]
    values = [-1] * vocab
    ids = [-1] * 1000
    for word, token in model["vocab"].items():
        if not (word.isascii() and word.isdigit() and 0 <= token < vocab):
            continue
        values[token] = -2  # A noncanonical numeral is not a separator.
        if len(word) > 3 or word != str(int(word)) or any(s in word for s in added):
            continue
        values[token] = int(word)
        ids[int(word)] = token
    for entry in tok["added_tokens"]:
        if entry["content"] in added and 0 <= entry["id"] < vocab:
            values[entry["id"]] = -2
    return values, ids


def propose(p, ram, tokens, begin, first, last, vocab, tok):
    """Read confirmed [begin, first], append up to last and return end in last."""
    done, search = p.label(), p.label()
    pos, addr, token, diff = (p.var() for _ in range(4))
    p.set(pos, first)

    def read(dst, index, offset=0):
        p.add(addr, index, tokens + offset)
        p.read(dst, ram, addr)
        p.require(0, dst)
        p.require(dst, vocab - 1)

    def different(a, b, miss):
        p.sub(diff, a, b)
        p.le(diff, -1, miss)
        p.le(1, diff, miss)

    def append(value):
        p.require(0, value)
        p.require(value, vocab - 1)
        p.add(pos, pos, 1)
        p.add(addr, tokens, pos)
        p.write(ram, addr, value)
        p.le(last, pos, done)

    length = p.var()
    p.sub(length, first, begin)
    p.le(last, first, done)
    p.le(length, 3, done)  # Both predictors need at least five generated IDs.
    tables = decimals(tok, vocab) if tok is not None else None
    if tables:
        values, ids = map(p.table, tables)
        tail, sep, a, b, c, step, pending = (p.var() for _ in range(7))
        trailing, check, loop, number = (p.label() for _ in range(4))
        read(token, first)
        p.read(c, values, token)
        p.le(c, -1, trailing)
        p.set(tail, first)
        p.set(pending, 1)
        read(sep, tail, -1)
        p.read(diff, values, sep)
        different(diff, -1, search)
        p.jump(check)
        p.mark(trailing)
        p.le(length, 4, search)
        different(c, -1, search)
        p.set(sep, token)
        p.sub(tail, first, 1)
        p.set(pending, 0)
        read(token, tail)
        p.read(c, values, token)
        p.le(c, -1, search)
        read(token, tail, -1)
        different(token, sep, search)
        p.mark(check)
        read(token, tail, -3)
        different(token, sep, search)
        for dst, offset in ((a, -4), (b, -2)):
            read(token, tail, offset)
            p.read(dst, values, token)
            p.le(dst, -1, search)
        p.sub(step, c, b)
        p.sub(token, b, a)
        different(step, token, search)

        p.mark(loop)
        # Validate the next number before emitting even its separator.
        p.add(c, c, step)
        p.le(c, -1, done)
        p.le(1000, c, done)
        p.read(token, ids, c)
        p.le(token, -1, done)
        p.le(pending, 0, number)
        append(sep)
        p.mark(number)
        append(token)
        p.set(pending, 1)
        p.jump(loop)

    # Find the nearest previous occurrence of the four-ID suffix. Overlap
    # proves a short period. Otherwise stop when the known continuation ends.
    p.mark(search)
    distance, source, x, y = (p.var() for _ in range(4))
    scan, miss = p.label(), p.label()
    p.set(distance, 1)
    p.mark(scan)
    p.sub(source, first, distance)
    p.sub(addr, source, 2)
    p.le(addr, begin, done)
    for offset in range(0, -4, -1):
        read(x, first, offset)
        read(y, source, offset)
        different(x, y, miss)
    # A short suffix is common in prose. Without a proven short period
    # require an eight-ID match before paying for a whole verification.
    repeat, more = p.label(), p.label()
    p.le(distance, 4, repeat)
    p.sub(addr, source, 6)
    p.le(addr, begin, done)
    for offset in range(-4, -8, -1):
        read(x, first, offset)
        read(y, source, offset)
        different(x, y, miss)
    p.mark(repeat)
    p.add(source, source, 1)
    read(token, source)
    append(token)
    p.le(first, source, more)
    p.jump(repeat)
    p.mark(more)
    p.le(5, distance, done)
    p.sub(source, first, distance)
    p.jump(repeat)
    p.mark(miss)
    p.le(64, distance, done)
    p.add(distance, distance, 1)
    p.jump(scan)
    p.mark(done)
    p.set(last, pos)
