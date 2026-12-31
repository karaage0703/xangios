namespace moving {
using namespace stream;
struct Span {
    const I *p;
    I *q;
    unsigned n;
};
static bool identify(const Machine *m, const I *regs, I entry, unsigned width, Span *out) {
    if (entry < 0 || entry > INT_MAX - 9 || (unsigned)entry + 9 > m->count || !width)
        return false;
    const auto b = m->blocks + entry;
    for (int j = 0; j < 9; ++j) {
        I next = (j == 7 || j == 8) ? -3 - 24 : (j == 1 ? -3 - 26 : entry + j + 1);
        if (b[j].base != 24 || b[j].fork || b[j].inputs != (j == 1 ? 4 : 2) ||
            b[j].outputs != int(j != 1 && j < 7) || b[j].next != next)
            return false;
    }
    I i = b[0].out[0].reg;
    I n = b[1].in[0].address;
    if (i <= MODEL_SIZE || (unsigned)i + 3 >= m->registers || n <= 0 ||
        (uint64_t)n + width > INT_MAX || m->watchdog < 3 + 7ull * ((n + width - 1) / width))
        return false;
    Ops mov = {{23, 0, 1}}, sum = {{19, 19, 1}, {0, 19, 2}, {19, 1, 3}},
        cond = {{1, 0, 5}, {2, 2, 2}, {19, 19, 3}, {3, 19, 4}, {19, 2, 5}};
    auto test = [&](int j, Ops ops, Pins r, Pins w = {}) {
        return same(b[j].code, ops) && pins(b[j].in, r) && pins(b[j].out, w);
    };
    if (!test(0, mov, {{24, REGISTER, LANE}, {47, VALUE, 0}}, {{i, REGISTER, 24}}) ||
        !test(
            1, cond,
            {{24, VALUE, n}, {25, REGISTER, i}, {26, VALUE, entry + 8}, {27, VALUE, entry + 2}}) ||
        !test(6, sum, {{24, REGISTER, i}, {25, REGISTER, LANES}}, {{i, REGISTER, 25}}) ||
        !test(7, mov, {{24, VALUE, entry + 1}, {47, VALUE, 0}}) ||
        !test(8, mov, {{24, VALUE, HALT}, {47, VALUE, 0}}))
        return false;
    I a = b[4].in[0].port, d = b[5].out[0].port;
    int reverse = b[4].in[0].address == i + 2;
    if ((unsigned)a >= m->ports || (unsigned)d >= m->ports ||
        !test(4, mov, {{24, a, i + 1 + reverse}, {47, VALUE, 0}}, {{i + 3, REGISTER, 24}}) ||
        !test(5, mov, {{24, REGISTER, i + 3}, {47, VALUE, 0}}, {{24, d, i + 2 - reverse}}))
        return false;
    I *p[2];
    for (int k = 0; k < 2; k++) {
        Pin arg = b[k + 2].in[1];
        if (arg.reg != 25 ||
            !test(k + 2, sum, {{24, REGISTER, i}, arg}, {{i + 1 + k, REGISTER, 25}}))
            return false;
        I base = arg.address;
        if (arg.port == REGISTER && base > MODEL_SIZE && base < i)
            base = regs[base];
        else if (arg.port != VALUE)
            return false;
        const Port &port = m->bank[(k ^ reverse) ? d : a];
        if (!port.ram || base < 0 || (int64_t)base + n > port.size || (int64_t)base + n > INT_MAX)
            return false;
        p[k ^ reverse] = port.ram + base;
    }
    uintptr_t src = (uintptr_t)p[0], dest = (uintptr_t)p[1];
    if ((src < dest ? dest - src : src - dest) < size_t(n) * sizeof(I))
        return false;
    *out = {p[0], p[1], (unsigned)n};
    return true;
}
} // namespace moving
