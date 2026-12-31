// Recognition for the 24-block, two-accumulator stream in Linker.rows.
// All code and pins are checked against the loaded image, including the
// loop exits. A partial match always goes back to the ordinary lane clock.
#ifndef XOS_ROWS_H
#define XOS_ROWS_H
#include <initializer_list>
#include <limits.h>
namespace stream {
struct View {
    const uint16_t *wt;
    const I *hi, *lo, *table;
    I *upper, *lower;
    I n, cols;
};
using Pins = std::initializer_list<Pin>;
using Ops = std::initializer_list<Op>;

static bool pins(const Pin *p, Pins wanted) {
    for (Pin t : wanted) {
        if (p->reg != t.reg || p->port != t.port || p->address != t.address)
            return false;
        ++p;
    }
    return true;
}
static bool same(const Program *code, Ops wanted) {
    if (code->n != wanted.size())
        return false;
    const Op *p = code->ops;
    for (Op op : wanted) {
        if (op.a != p->a || op.b != p->b || op.jump != p->jump)
            return false;
        ++p;
    }
    return true;
}

// Recover the stride from the forward-only chain of doublings and
// additions. Each partial index is positive or zero and at most the final
// one; checking the final bound also guards every negation of the chain.
static bool stride(const Program *p, unsigned cols) {
    unsigned k = 0;
    auto sub = [&](I a, I b) {
        if (k >= p->n || p->ops[k].a != a || p->ops[k].b != b || p->ops[k].jump != k + 1)
            return false;
        ++k;
        return true;
    };
    auto add = [&](I a, I b) { return sub(19, 19) && sub(a, 19) && sub(19, b); };
    if (!sub(2, 2) || !add(0, 2))
        return false;
    unsigned top = 1;
    while (top <= cols / 2)
        top <<= 1;
    for (unsigned bit = top >> 1; bit; bit >>= 1)
        if (!add(2, 2) || ((cols & bit) && !add(0, 2)))
            return false;
    return add(2, 1) && k == p->n;
}

static bool piece(const Machine *m, I entry, unsigned width, View *out, I end,
                  bool compact = false) {
    if (!width || entry < 0 || (unsigned)entry + 24 > m->count)
        return false;
    const Block *b = m->blocks + entry;
    // Match structure before reading any pin. Code and port indices were
    // validated by open_image. The next PC is either fixed or a named cell.
    constexpr I inputs[] = {2,  2, 2, 2, 4, 24, 2, 2, 4, 2, 2, 2,
                            10, 3, 2, 2, 2, 2,  2, 2, 2, 2, 4, 2};
    constexpr I outputs[] = {1, 1, 1, 1, 0, 0, 1, 1, 0, 1, 1, 1,
                             0, 0, 0, 1, 1, 1, 0, 1, 1, 1, 0, 0};
    for (int k = 0; k < 24; ++k) {
        I next = entry + k + 1;
        if (k == 4 || k == 8 || k == 22)
            next = -3 - 26;
        if (k == 14)
            next = -3 - 8;
        if (k == 18 || k == 23)
            next = -3 - 24;
        if (b[k].fork || b[k].base != ((k == 5 || k == 14) ? 0 : 24) || b[k].next != next ||
            b[k].inputs != (compact && k == 14 ? 4 : inputs[k]) || b[k].outputs != outputs[k])
            return false;
    }
    const I n = b[4].in[0].address, last = b[22].in[1].address;
    const I first = b[0].out[0].reg;
    if (n <= 0 || last < 511 || last >= INT_MAX / 256 || (last + 1) % 512 || first <= MODEL_SIZE ||
        (unsigned)first + 5 >= m->registers)
        return false;
    const I cols = last + 1, row = first + 3;
    const I u = b[6].in[0].address, v = b[7].in[0].address;
    const I bank = b[14].in[0].port, w = b[13].in[0].port;
    const I h = b[13].in[1].port, l = b[13].in[2].port;
    if ((unsigned)bank >= m->ports || (unsigned)h >= m->ports || (unsigned)l >= m->ports ||
        (unsigned)w >= m->ports || b[2].in[0].address >= 0 || b[2].in[0].address == INT_MIN)
        return false;
    const I table = -b[2].in[0].address;
    Port ram = m->bank[bank], wt = m->bank[w], hi = m->bank[h], lo = m->bank[l];
    if (!ram.ram || !wt.medium || hi.ram || lo.ram || !hi.rom || !lo.rom || hi.size < 65536 ||
        lo.size < 65536 || (int64_t)n * cols > wt.size || u < 0 || (int64_t)u + n > v ||
        (int64_t)v + n > table || (int64_t)table + cols * 256 > ram.size ||
        (int64_t)table + cols * 256 + 255 > INT_MAX || (int64_t)n + width > INT_MAX)
        return false;
    // Upper bound for setup, per-slice controls, worst-case rows per lane
    // (including the two reloads), 512 pairs per row, and the final HALT.
    uint64_t rows = (n + width - 1) / width;
    if (m->watchdog < 4 + (cols / 512) * (7 + rows * (13 + 2 * 512)))
        return false;
    const Ops move = {{23, 0, 1}}, sum = {{19, 19, 1}, {0, 19, 2}, {19, 1, 3}},
              test = {{1, 0, 5}, {2, 2, 2}, {19, 19, 3}, {3, 19, 4}, {19, 2, 5}};
    auto check = [&](I k, Ops code, Pins in, Pins out = {}) {
        return same(b[k].code, code) && pins(b[k].in, in) && pins(b[k].out, out);
    };
    auto value = [&](I k, I dest, I port, I address) {
        return check(k, move, {{24, port, address}, {47, VALUE, 0}}, {{dest, REGISTER, 24}});
    };
    auto jump = [&](I k, I dest) { return check(k, move, {{24, VALUE, dest}, {47, VALUE, 0}}); };
    auto branch = [&](I k, Pin a, Pin z, I dest) {
        return check(k, test, {a, z, {26, VALUE, entry + dest}, {27, VALUE, entry + k + 1}});
    };
    if (!value(0, first, VALUE, 0) || !value(1, first + 1, VALUE, -table - 255) ||
        !value(2, first + 2, VALUE, -table) || !value(3, row, REGISTER, LANE) ||
        !branch(4, {24, VALUE, n}, {25, REGISTER, row}, 19) || !same(b[5].code, move))
        return false;
    for (int k = 0; k < 24; ++k) {
        Pin a = b[5].in[k];
        if (a.reg != k || a.port != VALUE || (k == 22 && a.address != 1) ||
            ((k == 5 || k == 6 || k == 23) && a.address != 0))
            return false;
    }
    for (int j = 0; j < 2; ++j) {
        if (!check(6 + j, sum, {{24, VALUE, j ? v : u}, {25, REGISTER, row}},
                   {{row + 1 + j, REGISTER, 25}}) ||
            !value(9 + j, 5 + j, bank, row + 1 + j) ||
            !check(15 + j, move, {{24, REGISTER, 5 + j}, {47, VALUE, 0}},
                   {{24, bank, row + 1 + j}}) ||
            !check(20 + j, {{0, 1, 1}},
                   {{25, REGISTER, first + 1 + j}, {24, VALUE, compact && j ? 512 : 512 * 256}},
                   {{first + 1 + j, REGISTER, 25}}))
            return false;
    }
    if (!branch(8, {24, REGISTER, first}, {25, VALUE, 0}, 11) || !stride(b[11].code, cols) ||
        !pins(b[11].in, {{24, REGISTER, row}, {25, REGISTER, first}}) ||
        !pins(b[11].out, {{24, REGISTER, 25}}) ||
        !check(12, move,
               {{25, REGISTER, first + 1},
                {26, REGISTER, first + 2},
                {30, VALUE, 255},
                {31, VALUE, 256},
                {32, VALUE, 1},
                {33, VALUE, -1},
                {47, VALUE, 0},
                {7, VALUE, 512},
                {8, VALUE, entry + 13},
                {9, VALUE, entry + 15}}) ||
        (compact ?
#ifdef XOS_COMPACT
                 (b[13].code->n != sizeof(sc0) / sizeof(Op) ||
                  b[14].code->n != sizeof(sc1) / sizeof(Op) ||
                  memcmp(b[13].code->ops, sc0, sizeof(sc0)) ||
                  memcmp(b[14].code->ops, sc1, sizeof(sc1)) ||
                  !pins(b[13].in, {{27, w, 24}, {28, h, 27}, {29, l, 27}}) ||
                  !pins(b[14].in,
                        {{0, bank, 27}, {1, REGISTER, 28}, {2, REGISTER, 29}, {20, VALUE, 256}}))
#else
                 true
#endif
                 : (!check(13,
                           {{6, 4, 4},
                            {4, 4, 2},
                            {8, 4, 3},
                            {23, 23, 9},
                            {1, 4, 5},
                            {2, 5, 6},
                            {9, 0, 7},
                            {7, 1, 8},
                            {7, 2, 9}},
                           {{27, w, 24}, {28, h, 27}, {29, l, 27}}) ||
                    !check(14,
                           {{3, 5, 1},
                            {4, 6, 2},
                            {22, 7, 4},
                            {23, 23, 8},
                            {8, 8, 5},
                            {19, 19, 6},
                            {9, 19, 7},
                            {19, 8, 8}},
                           {{3, bank, 28}, {4, bank, 29}}))) ||
        !check(17, sum, {{24, REGISTER, row}, {25, REGISTER, LANES}}, {{row, REGISTER, 25}}) ||
        !jump(18, entry + 4) ||
        !check(19, sum, {{24, REGISTER, first}, {25, VALUE, 512}}, {{first, REGISTER, 25}}) ||
        !branch(22, {24, REGISTER, first}, {25, VALUE, last}, 3) || !jump(23, end))
        return false;
    // An unusual ROM can have a negative high digit or an out-of-slice
    // low digit that still yields a valid address. Keep those programs
    // on the ordinary path. High 256 always takes the SUBLEQ trap at -1.
    for (unsigned i = 0; i < 65536; ++i)
        if ((unsigned)hi.rom[i] > 256 || (unsigned)lo.rom[i] > 255)
            return false;
    *out = {wt.medium, hi.rom, lo.rom, ram.ram + table, ram.ram + u, ram.ram + v, n, cols};
    return true;
}
static bool decode(const Machine *m, I entry, unsigned width, View *out) {
    return piece(m,entry,width,out,HALT);
}
} // namespace stream
#endif
