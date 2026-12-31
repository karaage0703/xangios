"""SUBLEQ assembler for the xang IR. The host transports records and packs words."""

import ctypes as ct
from functools import lru_cache
from struct import pack

from tools.xang import IMAGES
from tools.xang.ir import Xang, R, expr

OPS = ("set", "load", "store", "le", "eq", "goto", "ok", "fail", "copy", "reset", "call")
MAX_OPS, MAX_INS = 720, 65535
N, RESULT, RET, RHS, NEG, JUMP, COUNT = range(24, 31)
BITS, VAL, ROWS = 32, 64, 80
OUT = 65536
FIX = OUT + 3 * MAX_INS
WORDS = FIX + 2 * MAX_OPS + 4
PATH = IMAGES / "emit.bin"
FUEL = 1200000


def build():
    f = Xang()
    pc, index, row, arg, dst, ptr, end, value, src, sign, bit, tmp = R
    returns = []

    def emit(a, b, target=None):
        f.le(MAX_INS, pc, "bad")
        f.store(OUT + 3 * pc, a)
        f.store(OUT + 3 * pc + 1, b)
        f.store(OUT + 3 * pc + 2, pc + 1 if target is None else target)
        f.set(0, pc + 1)

    def leave():
        f.load(11, COUNT)
        f.store(FIX + tmp, OUT + 3 * pc + 2)
        f.store(COUNT, tmp + 1)
        emit(0, 0, 0)

    def put(reg, literal=None, operand=None, diff=False):
        # All constant materialization and expression expansion share one routine.
        label = "ret" + str(len(returns))
        f.store(RET, len(returns))
        returns.append(label)
        f.set(4, reg)
        if operand is not None:
            f.load(5, row + operand)
        else:
            f.store(VAL, literal)
            f.set(5, VAL)
        if diff:
            f.copy(row + 3, RHS, 1)
        else:
            f.store(RHS, 0)
        f.goto("put")
        f.label(label)

    f.set(0, 0)
    f.set(1, 0)
    f.store(COUNT, 0)
    f.goto("prologue")

    # Expand a literal or scaled register by repeated doubling and subtraction.
    f.label("bits")
    f.set(10, BITS)
    f.label("leading")
    f.load(11, bit)
    f.le(tmp, value, "one")
    f.set(10, bit + 1)
    f.goto("leading")
    f.label("one")
    f.set(7, value - tmp)
    f.eq(src, 0, "literal")
    emit(src, 10)
    f.goto("nextbit")
    f.label("literal")
    emit(sign, dst)
    f.label("nextbit")
    f.set(10, bit + 1)
    f.le(BITS + 31, bit, "endbits")
    f.eq(src, 0, "doubleliteral")
    emit(11, 11)
    emit(10, 11)
    emit(11, 10)
    f.goto("testbit")
    f.label("doubleliteral")
    emit(11, 11)
    emit(dst, 11)
    emit(11, dst)
    f.label("testbit")
    f.load(11, bit)
    f.le(tmp, value, "one")
    f.goto("nextbit")
    f.label("endbits")
    f.eq(src, 0, "term")
    f.set(8, 10)
    f.eq(sign, 1, "subtract")
    f.goto("add")

    f.label("put")
    emit(dst, dst)
    f.load(7, ptr)
    f.load(11, RHS)
    f.eq(tmp, 0, "plain")
    f.load(11, tmp)
    f.set(7, value - tmp)
    f.label("plain")
    f.store(NEG, 0)
    f.load(6, ptr + 1)
    f.set(5, ptr + 2)
    f.set(6, ptr + 2 * end)
    f.eq(value, 0, "term")
    f.set(8, 0)
    f.set(9, 1)
    # Zero has already branched away. Comparing against 1 would compute
    # 1 - (-2147483647) and trap before materializing this valid literal.
    f.le(0, value, "bits")
    f.set(7, -value)
    f.set(9, 2)
    f.goto("bits")
    f.label("term")
    f.le(end, ptr, "done_terms")
    f.load(8, ptr)
    f.set(8, src + 12)
    f.load(7, ptr + 1)
    f.set(5, ptr + 2)
    f.eq(value, 0, "term")
    f.load(11, NEG)
    f.eq(tmp, 0, "signed")
    f.set(7, -value)
    f.label("signed")
    f.set(9, 1)
    f.le(0, value, "abs")
    f.set(9, 2)
    f.set(7, -value)
    f.label("abs")
    f.le(2, value, "scaled")
    f.eq(sign, 2, "subtract")
    f.label("add")
    emit(11, 11)
    emit(src, 11)
    emit(11, dst)
    f.goto("term")
    f.label("subtract")
    emit(src, dst)
    f.goto("term")
    f.label("scaled")
    emit(10, 10)
    f.goto("bits")
    f.label("done_terms")
    f.load(5, RHS)
    f.eq(ptr, 0, "return")
    f.store(RHS, 0)
    f.store(NEG, 1)
    f.load(6, ptr + 1)
    f.set(5, ptr + 2)
    f.set(6, ptr + 2 * end)
    f.goto("term")

    # Reserve one continuation selector for each operation. Backpatch each
    # selector as it is defined, and all exits once their destination is known.
    f.label("prologue")
    f.load(6, N)
    f.le(end, 0, "bad")
    f.le(MAX_OPS + 1, end, "bad")
    emit(0, 3, 0)
    f.label("selector")
    f.le(end, pc, "tail")
    emit(2, 3, 0)
    f.goto("selector")
    f.label("tail")
    emit(2, 4)
    emit(2, 4)
    leave()
    f.label("loop")
    f.load(6, N)
    f.le(end, index, "fixups")
    f.store(OUT + 3 * index + 2, pc)
    f.set(2, ROWS + 5 * index)
    f.load(3, row + 1)
    f.load(11, row)
    for j, opcode in enumerate(OPS):
        f.eq(tmp, j, opcode)
    f.goto("bad")

    f.label("set")
    put(9, operand=2)
    emit(11, 11)
    emit(9, 11)
    emit(12 + arg, 12 + arg)
    emit(11, 12 + arg)
    f.goto("next")
    f.label("load")
    put(5, operand=2)
    put(4, -3)
    put(6, arg)
    f.goto("unit")
    f.label("store")
    put(8, operand=3)
    put(4, -4)
    put(6, operand=2)
    f.label("unit")
    put(7, 1)
    f.goto("next")
    f.label("le")
    f.label("eq")
    put(9, operand=2, diff=True)
    emit(0, 9, pc + 2)
    f.store(JUMP, OUT + 3 * pc + 2)
    emit(0, 0, 0)
    f.load(11, row)
    f.eq(tmp, OPS.index("le"), "taken")
    emit(1, 9, 0)
    f.label("taken")
    put(3, arg)
    leave()
    f.load(11, JUMP)
    f.store(tmp, pc)
    f.load(11, row)
    f.eq(tmp, OPS.index("le"), "next")
    f.load(11, JUMP)
    f.store(tmp + 3, pc)
    f.goto("next")
    f.label("copy")
    for j in range(3):
        put(5 + j, operand=2 + j)
    f.goto("next")
    f.label("reset")
    put(4, -5)
    put(7, 24)
    f.goto("next")
    f.label("call")
    put(4, arg)
    f.goto("next")
    f.label("goto")
    put(3, arg)
    f.goto("leave")
    f.label("fail")
    put(4, -2)
    f.goto("leave")
    f.label("ok")
    put(4, -1)
    f.goto("leave")
    f.label("next")
    put(3, index + 1)
    f.label("leave")
    leave()
    f.set(1, index + 1)
    f.goto("loop")

    f.label("fixups")
    f.load(6, COUNT)
    f.label("patch")
    f.le(end, 0, "finish")
    f.set(6, end - 1)
    f.load(11, FIX + end)
    f.store(tmp, pc)
    f.goto("patch")
    f.label("finish")
    f.store(RESULT, pc)
    f.ok()
    f.label("return")
    f.load(11, RET)
    for code, label in enumerate(returns):
        f.eq(tmp, code, label)
    f.label("bad")
    f.fail()
    return f


def records(xang):
    """Serialize typed IR without selecting any target instructions."""
    n = len(xang.ops)
    if not 0 < n <= MAX_OPS or xang.ops[-1][0] not in ("ok", "fail", "goto"):
        raise ValueError("未完のプログラム")
    if any(not 0 <= dest < n for dest in xang.labels.values()):
        raise ValueError("ラベル範囲")
    words = [0] * (ROWS + 5 * n)
    words[N] = n
    words[BITS : BITS + 31] = [1 << i for i in range(30, -1, -1)]
    for i, (op, *args) in enumerate(xang.ops):
        arg = 0
        if op in ("le", "eq", "goto"):
            arg = xang.labels[args.pop()]
        if op in ("load", "set", "call"):
            arg = args.pop(0)
        links = [0] * 3
        for j, a in enumerate(args):
            v = expr(a)
            if abs(v.const) > 2147483647 or any(
                abs(k) > 2147483647 or not 0 <= r < 12 for r, k in v.terms
            ):
                raise ValueError("整数の範囲")
            links[j] = len(words)
            words.extend([v.const, len(v.terms)])
            for item in v.terms:
                words.extend(item)
        start = ROWS + 5 * i
        words[start : start + 5] = [OPS.index(op), arg, *links]
    if len(words) > OUT:
        raise ValueError("中間表現の上限")
    return words


@lru_cache(maxsize=1)
def firmware():
    from tools.xang.proof import check

    raw = PATH.read_bytes()
    spec = build()
    # Prove the saved program before executing it. Require it to reproduce
    # itself exactly, without invoking the reference host assembler.
    if not check(spec, raw) or execute_assembler(spec, raw) != raw:
        raise ValueError("assembler self-check failed")
    return raw


def assemble(xang):
    return execute_assembler(xang, firmware())


def execute_assembler(xang, image):
    from tools.host.transfer import port

    data = records(xang)
    mem = (ct.c_int32 * WORDS)()
    mem[: len(data)] = data
    status = port(image, mem, FUEL)
    size = mem[RESULT]
    if status or not 0 < size <= MAX_INS:
        raise ValueError("SUBLEQ組み立て上限", status)
    return pack("<I", size) + pack(f"<{3 * size}H", *mem[OUT : OUT + 3 * size])


def verify_image(xang, raw):
    """Rebuild with the verified SUBLEQ assembler, then check the actual transition bytes."""
    from tools.xang.proof import check

    if assemble(xang) != raw:
        raise ValueError("binary mismatch")
    return check(xang, raw)
