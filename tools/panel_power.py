"""SUBLEQ search for the Tab5 D-PHY 2500 mV VO3 setting using P4 factory trim."""

from struct import pack

from tools.arcade import NEG, ONE, ZERO, Program

# Input 3..5 is the unsigned bit field for each sign/magnitude adjustment.
(
    D,
    M,
    BEST,
    BD,
    BM,
    A,
    B,
    K,
    V,
    C,
    LIMIT,
    PRODUCT,
    BASE,
    TARGET,
    DEFAULT,
    DELTA,
    TMP,
    SCRATCH,
) = range(6, 24)
INITIAL = pack(
    "<24i",
    0,
    -1,
    1,
    0,
    0,
    0,
    0,
    0,
    400000000,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
    8191,
    0,
    4000,
    200000000,
    -1000,
    0,
    0,
    0,
)


def calibration():
    """Evaluate one of 16*8 settings per invocation, keeping the smallest error."""
    p = Program()

    def add(src, dest):
        p.set(TMP, 0)
        p.sub(src, TMP)
        p.sub(TMP, dest)

    def sign(raw, dst, signbit, offset):
        # The baseline is 1000 (K and C) or zero (Vos) for an absent trim.
        p.set(dst, 0)
        if dst != V:
            p.sub(DEFAULT, dst)
        p.sub(ZERO, raw, f"next{raw}")
        for _ in range(offset):
            p.sub(ONE, dst)
        p.set(SCRATCH, 1)
        for _ in range(signbit - 1):
            add(SCRATCH, SCRATCH)
        p.sub(raw, SCRATCH, f"negative{raw}")
        add(raw, dst)
        p.jump(f"next{raw}")
        p.label(f"negative{raw}")
        add(SCRATCH, dst)
        p.label(f"next{raw}")

    p.sub(ZERO, A, "init")
    p.jump("multiply")
    p.label("init")
    sign(3, K, 8, 25)
    sign(4, V, 6, 3)
    sign(5, C, 6, 10)
    # A = Vref * 20 * K + 20 * Vos. Start at Vref = 0.5.
    p.copy(K, A)
    add(V, A)
    add(V, A)
    add(A, A)
    p.copy(A, SCRATCH)
    add(A, A)
    add(A, A)
    add(SCRATCH, A)
    p.copy(BASE, B)
    p.label("multiply")
    # B = 4000 + M*C. Scan its 14 bits, doubling the partial product.
    p.copy(B, DELTA)
    p.set(PRODUCT, 0)
    for i in range(14):
        add(PRODUCT, PRODUCT)
        p.sub(LIMIT, DELTA, f"low{i}")
        p.sub(ONE, DELTA)
        add(A, PRODUCT)
        p.jump(f"shift{i}")
        p.label(f"low{i}")
        add(LIMIT, DELTA)
        p.label(f"shift{i}")
        add(DELTA, DELTA)
    p.sub(TARGET, PRODUCT, "neg")
    p.jump("compare")
    p.label("neg")
    p.set(SCRATCH, 0)
    p.sub(PRODUCT, SCRATCH)
    p.copy(SCRATCH, PRODUCT)
    p.label("compare")
    p.copy(BEST, SCRATCH)
    p.sub(PRODUCT, SCRATCH, "advance")
    p.copy(PRODUCT, BEST)
    p.copy(D, BD)
    p.copy(M, BM)
    p.label("advance")
    p.sub(NEG, M)
    p.set(SCRATCH, 8)
    p.sub(M, SCRATCH, "newrow")
    add(C, B)
    p.jump("end")
    p.label("newrow")
    p.set(M, 0)
    p.copy(BASE, B)
    p.sub(NEG, D)
    add(K, A)
    p.set(SCRATCH, 9)
    p.sub(D, SCRATCH, "extra")
    p.jump("end")
    p.label("extra")
    add(K, A)
    p.label("end")
    return p.binary()
