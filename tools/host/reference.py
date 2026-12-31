"""Reference interpreter used to compare the machine-code adapters."""


def run(code, cells):
    """前進専用 SUBLEQ。入力を保存し、終了時の全セルを返す。"""
    if not 1 <= len(code) <= 65535 or len(cells) != 24:
        raise ValueError("invalid program or memory size")
    if any(type(x) is not int or not -(2**31) <= x < 2**31 for x in cells):
        raise ValueError("expected signed 32-bit cells")
    mem = list(cells)
    pc = 0
    while pc < len(code):
        a, b, target = code[pc]
        if not (0 <= a < 24 and 0 <= b < 24 and pc < target <= len(code)):
            raise ValueError(f"invalid instruction at {pc}")
        value = mem[b] - mem[a]
        if not -(2**31) <= value < 2**31:
            raise OverflowError(f"subtraction at {pc}")
        mem[b] = value
        pc = target if value <= 0 else pc + 1
    return mem
