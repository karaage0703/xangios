"""Read player archives and symbolically execute XSQT modules."""

import zlib
from itertools import pairwise
from struct import iter_unpack, unpack_from

import z3

DISPATCH_LIMIT = 32


def require(condition, message):
    if not condition:
        raise ValueError(message)


def archive(image):
    magic, size = unpack_from("<4sI", image)
    if magic == b"XAZ3":
        data = zlib.decompress(image[16:])
    elif magic == b"XAZ4":
        page = 65536
        pages = (size + page - 1) // page
        offsets = unpack_from(f"<{pages + 1}I", image, 20)
        require(
            offsets[0] == 24 + pages * 4 and offsets[-1] == len(image), "page table"
        )
        chunks = []
        for i, (a, b) in enumerate(pairwise(offsets)):
            chunk = zlib.decompress(image[a:b])
            require(len(chunk) == min(page, size - i * page), "page size")
            chunks.append(chunk)
        data = b"".join(chunks)
    else:
        raise ValueError("expected an XAZ3 or XAZ4 image")
    require(
        len(data) == size and unpack_from("<4sII", data) == (b"XAR2", size, 16384),
        "bad application header",
    )
    return data


def program(data, index):
    (count,) = unpack_from("<I", data, 12)
    require(0 <= index < count <= 1024, "missing module")
    a, b = unpack_from("<II", data, 16 + 4 * index)
    head = unpack_from("<4s5I", data, a)
    n = head[-1]
    require(
        0 < n <= 65535
        and head[:5] == (b"XSQT", 1, 1, 20, 4 + 6 * n)
        and b == a + 24 + 6 * n + 2 * (n % 2)
        and b <= len(data),
        "bad XSQT",
    )
    code = list(iter_unpack("<HHH", data[a + 24 : a + 24 + 6 * n]))
    for pc, (src, dst, target) in enumerate(code):
        require(src < 24 and dst < 24 and pc < target <= n, "invalid SUBLEQ")
    return code


def reduce_int(value):
    if isinstance(value, int):
        return value
    value = z3.simplify(value)
    return value.as_long() if z3.is_int_value(value) else value


def dispatch(code, cells):
    """One SUBLEQ run. Split both ways on symbolic branches, including equality."""
    stack = [(0, cells, [], set())]
    while stack:
        pc, c, guards, ranges = stack.pop()
        while pc < len(code):
            a, b, target = code[pc]
            value = c[b] = reduce_int(c[b] - c[a])
            pc += 1
            if isinstance(value, int):
                require(-(2**31) <= value < 2**31, "int32 overflow")
                if value <= 0:
                    pc = target
            else:
                # Prove every intermediate subtraction fits, even with no branch.
                ranges.add(value)
                if target != pc:
                    stack.append(
                        (target, c.copy(), guards + [value <= 0], ranges.copy())
                    )
                    guards.append(value > 0)
        yield c, guards, ranges


def paths(code, initial, budget):
    """Model xos_module_work. Inputs must supply every RAM word read."""
    pending = [(0, [0] * 12, initial, [], set(), 0, budget)]
    while pending:
        step, regs, ram, guards, ranges, depth, (fuel, copies) = pending.pop()
        require(isinstance(step, int) and step >= 0 and depth < 512, "control limit")
        fuel -= len(code)
        require(fuel >= 0, "instruction limit")
        cells = [0, -1, 1, step] + [0] * 8 + regs
        for c, conditions, values in dispatch(code, cells):
            cond = guards + conditions
            fits = ranges | values
            state = ram.copy()
            remaining = copies
            op, src, dst, size = c[4:8]
            require(isinstance(op, int), "symbolic transfer type")
            if op == -1:
                yield state, cond, fits, (fuel, copies)
                continue
            if op == -3:
                require(isinstance(dst, int) and 0 <= dst < 12, "register index")
                c[12 + dst] = state[src]
            elif op == -4:
                state[dst] = c[8]
            elif op == 0:
                require(
                    all(isinstance(x, int) for x in (src, dst, size))
                    and 0 <= size <= 16384
                    and 0 <= min(src, dst)
                    and max(src, dst) + size <= 16384,
                    "copy bounds",
                )
                remaining -= size
                require(remaining >= 0, "copy limit")
                state.update({dst + i: state[src + i] for i in range(size)})
            else:
                raise ValueError(f"unexpected transfer {op}")
            pending.append(
                (c[3], c[12:], state, cond, fits, depth + 1, (fuel, remaining))
            )


def minimum_dispatches(modules):
    """A segment starting after module 0 has already spent at least one dispatch."""
    return len(modules) + int(modules[0] != 0)


def transitions(data, modules, inputs):
    """Execute a fixed segment. Each intermediate dispatch is a proof obligation."""
    require(modules and 0 not in modules[1:], "invalid dispatch sequence")
    dispatches = minimum_dispatches(modules)
    require(
        dispatches <= DISPATCH_LIMIT,
        f"invalid dispatch sequence: dispatch limit={DISPATCH_LIMIT}",
    )
    (count,) = unpack_from("<I", data, 12)
    code = [program(data, index) for index in modules]
    # At most 32 * 512 calls, below the player's 20,000 transfer limit.
    pending = [(0, inputs, [], set(), [], (5_000_000, 40_960_000))]
    while pending:
        index, ram, guards, values, links, budget = pending.pop()
        ram = ram.copy()
        ram.update(dict.fromkeys(range(576, 580), 0))
        for state, cond, fits, left in paths(code[index], ram, budget):
            route = links + [state[577] == 0]
            if index + 1 == len(code):
                # Prove termination on every feasible path when no slot remains.
                # Shorter segments may intentionally stop before the next module.
                if dispatches == DISPATCH_LIMIT:
                    route.append(state[576] == 0)
                else:
                    route.append(z3.And(0 <= state[576], state[576] < count))
                yield state, guards + cond, values | fits, route
            else:
                # Never filter out a path that terminates early or jumps elsewhere.
                route.append(state[576] == modules[index + 1])
                pending.append(
                    (index + 1, state, guards + cond, values | fits, route, left)
                )
