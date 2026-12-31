"""Build-time Muse ByteLevel BPE compiler. All input processing runs on p."""


def _alphabet():
    # ByteLevel keeps visible Latin-1 and remaps the remaining bytes in order.
    chars = []
    extra = 256
    for b in range(256):
        if 33 <= b <= 126 or 161 <= b <= 172 or 174 <= b:
            chars.append(chr(b))
        else:
            chars.append(chr(extra))
            extra += 1
    return chars


def _pieces(tok):
    inverse = {c: i for i, c in enumerate(_alphabet())}
    pieces = {i: bytes(inverse[c] for c in s) for s, i in tok["model"]["vocab"].items()}
    for entry in tok["added_tokens"]:
        s = entry["content"]
        # ByteLevel falls back to UTF-8 for the entire token on unknown chars.
        pieces[entry["id"]] = (
            bytes(inverse[c] for c in s) if all(c in inverse for c in s) else s.encode()
        )
    return pieces


def max_bytes(tok):
    # Joining adjacent partial characters can only reduce replacement bytes.
    return max(
        len(s.decode("utf-8", "replace").encode()) for s in _pieces(tok).values()
    )


def decode(p, tok, ids, total, raw, size):
    pieces = _pieces(tok)
    offsets = [0]
    data = bytearray()
    for i in range(len(pieces)):
        data.extend(pieces[i])
        offsets.append(len(data))
    starts = p.table(offsets)
    values = p.table(list(data))
    index, token, pos, stop, byte = (p.var() for _ in range(5))
    loop, copy, advance, done = (p.label() for _ in range(4))
    p.set(index, 0)
    p.set(size, 0)
    p.mark(loop)
    p.le(total, index, done)
    p.read(token, ids, index)
    p.read(pos, starts, token)
    p.add(token, token, 1)
    p.read(stop, starts, token)
    p.mark(copy)
    p.le(stop, pos, advance)
    p.read(byte, values, pos)
    p.write(raw, size, byte)
    p.add(size, size, 1)
    p.add(pos, pos, 1)
    p.jump(copy)
    p.mark(advance)
    p.add(index, index, 1)
    p.jump(loop)
    p.mark(done)


def _forest(p, rows):
    """One balanced search tree per left symbol, keyed by right symbol."""
    keys, lower, higher, values, ranks = ([0] for _ in range(5))

    def build(row, lo, hi):
        if lo == hi:
            return 0
        mid = (lo + hi) // 2
        left = build(row, lo, mid)
        right = build(row, mid + 1, hi)
        key, value, rank = row[mid]
        keys.append(key)
        lower.append(left)
        higher.append(right)
        values.append(value)
        ranks.append(rank)
        return len(keys) - 1

    roots = [build(sorted(row), 0, len(row)) for row in rows]
    return tuple(p.table(seq) for seq in (roots, keys, lower, higher, values, ranks))


def _lookup(p, forest, left, right, value, miss, rank=None):
    roots, keys, lower, higher, values, ranks = forest
    node, key = p.var(), p.var()
    loop, smaller, equal = (p.label() for _ in range(3))
    p.read(node, roots, left)
    p.mark(loop)
    p.le(node, 0, miss)
    p.read(key, keys, node)
    p.le(right, key, smaller)
    p.read(key, higher, node)
    p.set(node, key)
    p.jump(loop)
    p.mark(smaller)
    p.le(key, right, equal)
    p.read(key, lower, node)
    p.set(node, key)
    p.jump(loop)
    p.mark(equal)
    p.read(value, values, node)
    if rank is not None:
        p.read(rank, ranks, node)


def _trie(p, vocab):
    # Terminal states use the model's IDs. Other prefixes follow the root.
    root = len(vocab)
    states = dict(vocab)
    states[""] = root
    rows = [[] for _ in range(root + 1)]
    inverse = {c: i for i, c in enumerate(_alphabet())}
    for word in vocab:
        for length in range(len(word) - 1, 0, -1):
            prefix = word[:length]
            if prefix in states:
                break
            states[prefix] = len(rows)
            rows.append([])
    for word, state in states.items():
        if word:
            rows[states[word[:-1]]].append((inverse[word[-1]], state, 0))
    return _forest(p, rows)


def _pairs(p, model):
    vocab = model["vocab"]
    rows = [[] for _ in vocab]
    for rank, (a, b) in enumerate(model["merges"]):
        rows[vocab[a]].append((vocab[b], vocab[a + b], rank))
    return _forest(p, rows)


def encode(p, tok, raw, size, ends, special, count, ids, total):
    """Use local byte positions as stable handles in a doubly linked list.

    A complete tournament tree selects the least rank, leftmost on ties.
    Each merge refreshes at most three leaves and their ancestor paths.
    With fixed model tables this costs O(n log n) time and O(n) scratch.
    """
    model = tok["model"]
    vocab = model["vocab"]
    singles = p.table([vocab[c] for c in _alphabet()])
    pairs = _pairs(p, model)
    absent = len(model["merges"])
    symbols, prev, nxt, merged = (p.ram(1, 0) for _ in range(4))
    # base is the smallest power of two >= length. Leaf i is at base+i.
    parent, ranks, winners = (p.ram(4, 0) for _ in range(3))
    chunk, start, end, length, cursor, byte, token, base = (p.var() for _ in range(8))
    i, j, left, right, result, rank, node = (p.var() for _ in range(7))
    main, ordinary, single, advance, done = (p.label() for _ in range(5))
    fallback, grow, init, pad, build, select, output = (p.label() for _ in range(7))

    p.set(total, 0)
    p.set(chunk, 0)
    p.set(start, 0)
    p.mark(main)
    p.le(count, chunk, done)
    p.read(end, ends, chunk)
    p.read(token, special, chunk)
    p.le(token, -1, ordinary)
    p.mark(single)
    p.write(ids, total, token)
    p.add(total, total, 1)
    p.jump(advance)

    p.mark(ordinary)
    p.sub(length, end, start)
    if model["ignore_merges"]:
        trie = _trie(p, vocab)
        scan, finish = p.label(), p.label()
        p.le(max(map(len, vocab)) + 1, length, fallback)
        p.set(token, len(vocab))
        p.set(cursor, start)
        p.mark(scan)
        p.le(end, cursor, finish)
        p.read(byte, raw, cursor)
        _lookup(p, trie, token, byte, token, fallback)
        p.add(cursor, cursor, 1)
        p.jump(scan)
        p.mark(finish)
        p.le(token, len(vocab) - 1, single)

    p.mark(fallback)
    p.set(base, 1)
    p.mark(grow)
    p.le(length, base, init)
    p.add(base, base, base)
    p.jump(grow)

    # Initialize right to left so the next symbol is already available.
    p.mark(init)
    p.set(i, length)
    fill = p.label()
    p.mark(fill)
    p.le(i, 0, pad)
    p.sub(i, i, 1)
    p.add(cursor, start, i)
    p.read(byte, raw, cursor)
    p.read(token, singles, byte)
    p.write(symbols, i, token)
    p.sub(j, i, 1)
    p.write(prev, i, j)
    p.add(j, i, 1)
    p.write(nxt, i, j)

    def refresh():
        store = p.label()
        p.set(rank, absent)
        p.read(j, nxt, i)
        p.le(length, j, store)
        p.read(left, symbols, i)
        p.read(right, symbols, j)
        _lookup(p, pairs, left, right, result, store, rank)
        p.write(merged, i, result)
        p.mark(store)
        p.add(node, base, i)
        p.write(ranks, node, rank)
        p.write(winners, node, i)

    refresh()
    p.jump(fill)
    p.mark(pad)
    p.set(i, length)
    padding = p.label()
    p.mark(padding)
    p.le(base, i, build)
    p.add(node, base, i)
    p.write(ranks, node, absent)
    p.write(winners, node, i)
    p.add(i, i, 1)
    p.jump(padding)

    def combine(initial):
        take_left = p.label()
        p.add(left, node, node)
        p.add(right, left, 1)
        if initial:
            p.write(parent, left, node)
            p.write(parent, right, node)
        p.read(rank, ranks, left)
        p.read(result, ranks, right)
        p.le(rank, result, take_left)
        p.set(rank, result)
        p.set(left, right)
        p.mark(take_left)
        p.write(ranks, node, rank)
        p.read(result, winners, left)
        p.write(winners, node, result)

    p.mark(build)
    p.set(node, base)
    reduce_level = p.label()
    p.mark(reduce_level)
    p.le(node, 1, select)
    p.sub(node, node, 1)
    combine(True)
    p.jump(reduce_level)

    pos, removed, after = p.var(), p.var(), p.var()
    unlink, climb, updated = (p.label() for _ in range(3))
    p.mark(select)
    p.read(rank, ranks, 1)
    p.le(absent, rank, output)
    p.read(pos, winners, 1)
    p.read(result, merged, pos)
    p.write(symbols, pos, result)
    p.read(removed, nxt, pos)
    p.read(after, nxt, removed)
    p.write(nxt, pos, after)
    p.le(length, after, unlink)
    p.write(prev, after, pos)
    p.mark(unlink)
    p.set(i, removed)
    p.add(node, base, i)
    p.write(ranks, node, absent)

    # Repair in descending order: removed, merged, predecessor (if any).
    p.mark(climb)
    p.le(node, 1, updated)
    p.read(j, parent, node)
    p.set(node, j)
    combine(False)
    p.jump(climb)
    p.mark(updated)
    p.sub(j, pos, 1)
    p.le(i, j, select)
    p.read(j, prev, i)
    p.le(j, -1, select)
    p.set(i, j)
    refresh()
    p.jump(climb)

    p.mark(output)
    p.set(i, 0)
    emit = p.label()
    p.mark(emit)
    p.le(length, i, advance)
    p.read(token, symbols, i)
    p.write(ids, total, token)
    p.add(total, total, 1)
    p.read(j, nxt, i)
    p.set(i, j)
    p.jump(emit)

    p.mark(advance)
    p.set(start, end)
    p.add(chunk, chunk, 1)
    p.jump(main)
    p.mark(done)
