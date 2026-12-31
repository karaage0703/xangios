"""Build the Muse byte splitter. All input-dependent work runs on the DSL CPU."""

# Ordered so each common regex class is an interval. Keep the suffix letters
# adjacent to their respective case class.
STOP, NL, WS, SPACE, PUNCT, SLASH, QUOTE, MARK, BOTH = range(9)
LETTERS = "stmdrvle"
UP, LOW = 9, 18
NUM, ADDED = 27, 28


def _classes():
    # Use the pinned tokenizer's Unicode database only when building the ROM.
    from tokenizers import Regex, __version__, pre_tokenizers

    if __version__ != "0.23.3":
        raise ValueError("building the text ROM requires tokenizers==0.23.3")
    result = bytearray([PUNCT]) * 0x110000
    for cls, pattern in (
        (WS, r"\s+"),
        (MARK, r"\p{M}+"),
        (BOTH, r"[\p{Lm}\p{Lo}]+"),
        (UP, r"[\p{Lu}\p{Lt}]+"),
        (LOW, r"\p{Ll}+"),
        (NUM, r"\p{N}+"),
    ):
        matcher = pre_tokenizers.Split(Regex(pattern), "removed", invert=True)
        for start in range(0, len(result), 4096):
            end = 0xD800 if start == 0xD000 else start + 4096
            block = "".join(map(chr, range(start, end)))
            for _, (a, b) in matcher.pre_tokenize_str(block):
                result[start + a : start + b] = bytes([cls]) * (b - a)
    for c, cls in zip("\r\n /'", (NL, NL, SPACE, SLASH, QUOTE)):
        result[ord(c)] = cls
    for n, c in enumerate(LETTERS, 1):
        result[ord(c)] = LOW + n
        result[ord(c.upper())] = UP + n
    result[ord("ſ")] = LOW + 1
    return result


def _utf8():
    # Each internal edge is a row offset biased by -128 for continuation
    # bytes. Intern identical rows so even supplementary planes stay small.
    classes = _classes()
    data = list(classes[:128]) + [0] * 128
    rows = {}

    def row(values):
        key = tuple(values)
        if key not in rows:
            rows[key] = len(data) - 128
            data.extend(key)
        return rows[key]

    level = [row(classes[i : i + 64]) for i in range(0, len(classes), 64)]
    data[194:224] = level[2:32]
    level_64 = level
    level = [row(level[i : i + 64]) for i in range(0, len(level), 64)]
    data[224:240] = level[:16]
    # Reject overlong encodings and surrogate code points in the trie.
    data[224] = row([0] * 32 + level_64[32:64])
    data[237] = row(level_64[832:864] + [0] * 32)
    data[240:245] = [row(level[i : i + 64]) for i in range(0, len(level), 64)]
    data[240] = row([0] * 16 + level[16:64])
    data[244] = row(level[256:] + [0] * 48)
    return data


def _added(tokens):
    # Rows hold a terminal value followed by byte transitions.
    data = [0] * 257
    for token in tokens:
        if any(token[k] for k in ("single_word", "lstrip", "rstrip", "normalized")):
            raise ValueError("Unsupported Muse added token flags")
        node = 0
        for byte in token["content"].encode():
            edge = node + byte + 1
            if not data[edge]:
                data[edge] = len(data)
                data.extend([0] * 257)
            node = data[edge]
        data[node] = ADDED + token["id"]
    return data


def split(p, tok, raw, size, ends, special, count):
    """Emit a longest-added-token scan, then match Muse alternatives in order."""
    utf = p.table(_utf8())
    trie = p.table(_added(tok["added_tokens"]))
    kinds, offsets = p.ram(1, 4), p.ram(1, 1)
    pos, length, cursor, byte, node, kind, edge = (p.var() for _ in range(7))
    scan, probe, decode, advance, save, ready, invalid = (p.label() for _ in range(7))
    p.set(pos, 0)
    p.set(length, 0)
    p.mark(scan)
    p.le(size, pos, ready)
    p.set(cursor, pos)
    p.set(node, 0)
    p.set(kind, 0)
    p.mark(probe)
    p.le(size, cursor, decode)
    p.read(byte, raw, cursor)
    p.add(edge, node, byte)
    p.add(edge, edge, 1)
    p.read(node, trie, edge)
    p.le(node, 0, decode)
    p.add(cursor, cursor, 1)
    p.read(edge, trie, node)
    p.le(edge, 0, probe)
    p.set(kind, edge)
    p.set(pos, cursor)
    p.jump(probe)

    p.mark(invalid)
    p.trap()
    p.mark(decode)
    p.le(ADDED, kind, save)
    p.read(byte, raw, pos)
    p.read(kind, utf, byte)
    p.mark(advance)
    p.add(pos, pos, 1)
    p.le(kind, 0, invalid)
    p.le(kind, NUM, save)
    p.le(size, pos, invalid)
    p.read(byte, raw, pos)
    p.le(byte, 127, invalid)
    p.le(192, byte, invalid)
    p.add(edge, kind, byte)
    p.read(kind, utf, edge)
    p.jump(advance)

    p.mark(save)
    p.write(kinds, length, kind)
    p.add(length, length, 1)
    p.write(offsets, length, pos)
    p.jump(scan)

    p.mark(ready)
    # Four zero sentinels allow suffix lookahead at the final character.
    for i in range(4):
        p.add(edge, length, i)
        p.write(kinds, edge, STOP)

    start, first, last, token_id = (p.var() for _ in range(4))
    loop, done, emit, added, number, other, suffix = (p.label() for _ in range(7))

    def between(value, lo, hi, target):
        skip = p.label()
        p.le(value, lo - 1, skip)
        p.le(value, hi, target)
        p.mark(skip)

    def step():
        p.add(cursor, cursor, 1)
        p.read(kind, kinds, cursor)

    def reset():
        p.set(cursor, start)
        p.set(kind, first)

    p.set(start, 0)
    p.set(count, 0)
    p.mark(loop)
    p.le(length, start, done)
    p.read(first, kinds, start)
    p.set(token_id, -1)
    reset()
    p.le(ADDED, first, added)
    p.le(NUM, first, number)

    # A = Lu Lt Lm Lo M, B = Ll Lm Lo M. In A*B+, a greedy A*
    # can backtrack to the last overlap even before a final uppercase run.
    upper, take_upper, lower, take_lower, fallback = (p.label() for _ in range(5))
    p.le(first, NL, other)
    p.le(BOTH, first, upper)
    step()  # optional prefix, including a mark
    p.mark(upper)
    p.set(last, start)
    more = p.label()
    p.mark(more)
    between(kind, MARK, LOW - 1, take_upper)
    p.jump(lower)
    p.mark(take_upper)
    plain = p.label()
    p.le(UP, kind, plain)
    p.add(last, cursor, 1)
    p.mark(plain)
    step()
    p.jump(more)

    p.mark(lower)
    between(kind, LOW, NUM - 1, take_lower)
    p.le(last, start, fallback)
    p.set(cursor, last)
    p.jump(suffix)
    p.mark(take_lower)
    step()
    between(kind, MARK, BOTH, take_lower)
    between(kind, LOW, NUM - 1, take_lower)
    p.jump(suffix)

    p.mark(fallback)
    # Retry A*B+ without the prefix if it was itself a mark. Otherwise
    # A+B* consumes the entire uppercase run if one was present.
    mark_prefix = p.label()
    between(first, MARK, MARK, mark_prefix)
    p.le(UP, first, suffix)
    p.add(edge, start, 1)
    p.le(cursor, edge, other)
    p.jump(suffix)
    p.mark(mark_prefix)
    p.add(cursor, start, 1)

    p.mark(suffix)
    p.read(kind, kinds, cursor)
    apostrophe = p.label()
    between(kind, QUOTE, QUOTE, apostrophe)
    p.jump(emit)
    p.mark(apostrophe)
    p.add(edge, cursor, 1)
    p.read(kind, kinds, edge)
    single, needs_e, needs_l, pair = (p.label() for _ in range(4))
    for base in (UP, LOW):
        between(kind, base + 1, base + 4, single)
        between(kind, base + 5, base + 6, needs_e)
        between(kind, base + 7, base + 7, needs_l)
    p.jump(emit)
    for label, offset in ((needs_e, 8), (needs_l, 7)):
        p.mark(label)
        p.add(edge, cursor, 2)
        p.read(kind, kinds, edge)
        for base in (UP, LOW):
            between(kind, base + offset, base + offset, pair)
        p.jump(emit)
    p.mark(pair)
    p.add(cursor, cursor, 1)
    p.mark(single)
    p.add(cursor, cursor, 2)
    p.jump(emit)

    p.mark(number)
    for _ in range(2):
        step()
        p.le(kind, NUM - 1, emit)
        p.le(ADDED, kind, emit)
    p.add(cursor, cursor, 1)
    p.jump(emit)

    p.mark(other)
    reset()
    punctuation, whitespace, tail = (p.label() for _ in range(3))
    p.le(first, WS, whitespace)
    p.le(PUNCT, first, punctuation)
    step()
    between(kind, PUNCT, MARK, punctuation)
    p.jump(whitespace)
    p.mark(punctuation)
    step()
    between(kind, PUNCT, MARK, punctuation)
    p.mark(tail)
    punctuation_tail = p.label()
    between(kind, NL, NL, punctuation_tail)
    between(kind, SLASH, SLASH, punctuation_tail)
    p.jump(emit)
    p.mark(punctuation_tail)
    step()
    p.jump(tail)

    # Whitespace prefers the last newline. Before a non-space leave one
    # character for the next chunk, except at an added-token boundary.
    p.mark(whitespace)
    reset()
    p.set(last, start)
    spaces, skip_nl, no_nl = (p.label() for _ in range(3))
    p.mark(spaces)
    p.le(WS, kind, skip_nl)
    p.add(last, cursor, 1)
    p.mark(skip_nl)
    step()
    between(kind, NL, SPACE, spaces)
    p.le(last, start, no_nl)
    p.set(cursor, last)
    p.jump(emit)
    p.mark(no_nl)
    p.le(kind, STOP, emit)
    p.le(ADDED, kind, emit)
    p.add(edge, start, 1)
    p.le(cursor, edge, emit)
    p.sub(cursor, cursor, 1)
    p.jump(emit)

    p.mark(added)
    p.sub(token_id, first, ADDED)
    p.add(cursor, start, 1)
    p.mark(emit)
    p.read(pos, offsets, cursor)
    p.write(ends, count, pos)
    p.write(special, count, token_id)
    p.add(count, count, 1)
    p.set(start, cursor)
    p.jump(loop)
    p.mark(done)

    return utf


def replace_invalid(p, utf, raw, size, out, written):
    """Decode a concatenated byte stream with U+FFFD for each malformed prefix.

    A character can span several IDs. On an invalid continuation retry the
    offending byte as a lead byte, consuming only the valid prefix so far.
    """
    start, pos, byte, kind, edge = (p.var() for _ in range(5))
    scan, more, copy, replace, done = (p.label() for _ in range(5))
    p.set(written, 0)
    p.set(pos, 0)
    p.mark(scan)
    p.le(size, pos, done)
    p.set(start, pos)
    p.read(byte, raw, pos)
    p.read(kind, utf, byte)
    p.add(pos, pos, 1)
    p.le(kind, 0, replace)
    p.mark(more)
    p.le(kind, NUM, copy)
    p.le(size, pos, replace)
    p.read(byte, raw, pos)
    p.le(byte, 127, replace)
    p.le(192, byte, replace)
    p.add(edge, kind, byte)
    p.read(kind, utf, edge)
    p.le(kind, 0, replace)
    p.add(pos, pos, 1)
    p.jump(more)
    p.mark(copy)
    p.read(byte, raw, start)
    p.write(out, written, byte)
    p.add(written, written, 1)
    p.add(start, start, 1)
    p.le(pos, start, scan)
    p.jump(copy)
    p.mark(replace)
    for value in (0xEF, 0xBF, 0xBD):
        p.write(out, written, value)
        p.add(written, written, 1)
    p.jump(scan)
    p.mark(done)
