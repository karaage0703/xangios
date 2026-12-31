"""Export Python xang controllers as ASCII source in a new directory."""

import argparse
import re
from pathlib import Path

from tools.xang.emitter import MAX_OPS
from tools.xang.ir import R, expr
from tools.xang.reader import MAX_BYTES, MAX_LABELS, MAX_NAME, MAX_TERMS

MAX_INT = 2147483647


def _names(labels):
    # Reserve valid names before converting tuples such as ("hex", 2).
    names = {
        k: k
        for k in labels
        if isinstance(k, str) and len(k) <= MAX_NAME and re.fullmatch(r"[a-zA-Z0-9_]+", k)
    }
    used = set(names.values())
    for key in labels:
        if key in names:
            continue
        raw = "_".join(map(str, key)) if isinstance(key, tuple) else str(key)
        base = re.sub(r"[^a-zA-Z0-9_]+", "_", raw) or "label"
        name = base[:MAX_NAME]
        index = 1
        while name in used:
            suffix = f"_{index}"
            name = base[: MAX_NAME - len(suffix)] + suffix
            index += 1
        names[key] = name
        used.add(name)
    return names


def _register(i):
    if type(i) is not int or not 0 <= i < len(R):
        raise ValueError("invalid register", i)
    return f"r{i}"


def _integer(n):
    if type(n) is not int or abs(n) > MAX_INT:
        raise ValueError("invalid integer", n)
    return n


def _expression(value):
    v = expr(value)
    if len(v.terms) > MAX_TERMS:
        raise ValueError("too many register terms")
    constant = _integer(v.const)
    text = str(constant) if constant or not v.terms else ""
    for reg, factor in v.terms:
        magnitude = abs(_integer(factor))
        if factor < 0:
            text += "-"
        elif text:
            text += "+"
        if magnitude != 1:
            text += f"{magnitude}*"
        text += _register(reg)
    return text


def _instruction(op, names):
    match op:
        case ("set" | "load", reg, value):
            return f"{op[0]} {_register(reg)} {_expression(value)}"
        case ("store", _, _) | ("copy", _, _, _):
            return " ".join([op[0], *map(_expression, op[1:])])
        case ("eq" | "le", _, _, _) | ("goto", _):
            if op[-1] not in names:
                raise ValueError("undefined label", op[-1])
            return " ".join([op[0], *map(_expression, op[1:-1]), names[op[-1]]])
        case ("call", number) if _integer(number) > 0:
            return f"call {number}"
        case ("ok" | "fail" | "reset",):
            return op[0]
        case _:
            raise ValueError("invalid operation", op)


def dump(xang, *, comments=None):
    """Return LF-terminated source. Map zero-based op indices to comment text."""
    n = len(xang.ops)
    if not 0 < n <= MAX_OPS or xang.ops[-1][0] not in ("ok", "fail", "goto"):
        raise ValueError("invalid operation count or termination")
    if len(xang.labels) > MAX_LABELS:
        raise ValueError("too many labels")
    names = _names(xang.labels)
    before = [[] for _ in xang.ops]
    for i, text in (comments or {}).items():
        if not 0 <= i < n or not text.isascii() or "\r" in text:
            raise ValueError("invalid comment", i)
        before[i].extend("# " + line for line in text.split("\n"))
    for key, i in xang.labels.items():
        if not 0 <= i < n:
            raise ValueError("invalid label position", key)
        before[i].append(":" + names[key])
    lines = []
    for prefix, op in zip(before, xang.ops):
        lines.extend(prefix)
        lines.append(_instruction(op, names))
    source = "\n".join(lines) + "\n"
    if len(source) > MAX_BYTES:
        raise ValueError("source exceeds 65536 bytes")
    return source


def export(out):
    from tools.xang.rebuild import controllers

    sources = {}
    for path, build in controllers().items():
        if path.stem in sources:
            raise ValueError("duplicate stem", path.stem)
        sources[path.stem] = dump(build(), comments={0: path.stem}).encode("ascii")
    out.mkdir()
    for stem, data in sources.items():
        (out / f"{stem}.xang").write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    export(parser.parse_args().out)
