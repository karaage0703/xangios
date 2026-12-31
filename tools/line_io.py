"""Emit the common In Line display/keypad and the two SUBLEQ port drivers."""

from tools.arcade import BOARD, COUNT, KEY, NEG, ONE, RESULT, TEMP, TURN, ZERO, Program

OP, RX, TX, CURSOR = range(18, 22)
GAME, VIEW, PORT, READ, WRITE, STOP, STATUS, FLUSH = range(8)


def number(p, cell, value):
    # Shift in each bit. TEMP is the negative of the partial value.
    p.set(cell, 0)
    for bit in bin(value)[2:]:
        p.set(TEMP, 0)
        p.sub(cell, TEMP)
        p.sub(TEMP, cell)
        if bit == "1":
            p.sub(NEG, cell)


def dispatch(p, op):
    p.set(OP, op)
    p.jump("end")


def view():
    p = Program()
    # Cursor 0..11 emits a frame, 12 requests a key, 13 consumes it.
    p.copy(CURSOR, COUNT)
    for i in range(9):
        p.sub(ZERO if i == 0 else ONE, COUNT, f"tile{i}")
    for label in ("status", "cr", "lf", "read"):
        p.sub(ONE, COUNT, label)

    # Only digits play. '#' ends the session. Ignore all other input.
    p.copy(RX, KEY)
    number(p, COUNT, 35)
    p.sub(COUNT, KEY, "hash_or_less")
    for _ in range(12):
        p.sub(ONE, KEY, "read")
    p.sub(ONE, KEY)  # ASCII '0'..'9' becomes 0..9
    p.set(COUNT, 10)
    p.sub(KEY, COUNT, "read")
    p.set(CURSOR, 0)
    dispatch(p, GAME)
    p.label("hash_or_less")
    p.sub(NEG, KEY, "read")
    dispatch(p, STOP)

    for i, cell in enumerate(BOARD):
        p.label(f"tile{i}")
        p.sub(ZERO, cell, ".")
        p.copy(cell, COUNT)
        p.sub(ONE, COUNT, "X")
        p.jump("O")
    p.label("status")
    p.sub(ZERO, RESULT, "turn")
    p.copy(RESULT, COUNT)
    p.sub(ONE, COUNT, "X")
    p.sub(ONE, COUNT, "O")
    p.jump("=")
    p.label("turn")
    p.copy(TURN, COUNT)
    p.sub(ONE, COUNT, "1")
    p.jump("2")

    p.label("read")
    p.set(CURSOR, 13)
    p.set(TX, 0)
    dispatch(p, PORT)
    for c in ".XO=12\r\n":
        p.label({"\r": "cr", "\n": "lf"}.get(c, c))
        number(p, TX, ord(c))
        p.jump("send")
    p.label("send")
    p.sub(NEG, CURSOR)
    dispatch(p, PORT)
    p.label("end")
    return p.binary()


def driver(board):
    p = Program()
    # TX=0 requests a key. Otherwise hold the byte until it is accepted.
    p.select(OP, "after", FLUSH)
    p.label("after1")
    p.label("invalid")
    dispatch(p, STOP)
    p.label("after2")
    if board == "uno-q":
        p.sub(ZERO, TX, "receive")
        dispatch(p, WRITE)
        p.label("after3")
        p.copy(RX, COUNT)
        p.sub(NEG, COUNT, "receive")  # -1 = EFI_NOT_READY
        dispatch(p, VIEW)
        p.label("receive")
        dispatch(p, READ)
        p.label("after4")
        p.label("after5")
        p.label("after6")
        p.label("after7")
        dispatch(p, VIEW)  # firmware failures leave the executor
    elif board == "tab5":
        dispatch(p, STATUS)
        p.label("after7")
        p.set(RX, 1)  # same completion signal as OutputString
        p.label("after3")
        dispatch(p, VIEW)
        p.label("after4")
        dispatch(p, FLUSH)
        p.label("after5")
        dispatch(p, STOP)
        p.label("after6")
        # USB Serial/JTAG EP1_CONF bits 2,1,0 = RX available, TX free, WR_DONE.
        # Test readiness before touching either FIFO. Never advance on a stall.
        p.copy(RX, COUNT)
        p.sub(ZERO, TX, "input")
        p.sub(ONE, COUNT, "wait")
        p.sub(ONE, COUNT, "output")
        p.sub(ONE, COUNT, "output")
        p.sub(ONE, COUNT, "wait")
        p.sub(ONE, COUNT, "wait")
        p.label("output")
        dispatch(p, WRITE)
        p.label("input")
        p.set(TEMP, 3)
        p.sub(TEMP, COUNT, "wait")
        dispatch(p, READ)
        p.label("wait")
        dispatch(p, STATUS)
    else:
        raise ValueError(board)
    p.label("end")
    p.set(TEMP, 0)
    p.set(COUNT, 0)
    return p.binary()
