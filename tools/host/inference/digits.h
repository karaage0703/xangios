#ifndef XOS_DIGITS_H
#define XOS_DIGITS_H
#include "rows.h"
// A second recognized path in the banked interpreter. An entire row
// owns 256 disjoint cells. Read its scalar before the checked recurrence.
namespace digits {
struct View {
    const I *input;
    I *table;
    I n;
};

static bool decode(const Machine *m, I entry, unsigned width, View *out) {
    if (!width || entry < 0 || (unsigned)entry + 18 > m->count)
        return false;
    const Block *b = m->blocks + entry;
    const I inputs[] = {2, 4, 24, 2, 2, 2, 2, 2, 0, 2, 2, 2, 2, 2, 4, 2, 2, 2};
    const I outputs[] = {1, 0, 0, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 0, 0};
    for (int k = 0; k < 18; ++k) {
        I next = k == 1 || k == 14 ? -29 : k >= 16 ? -27 : entry + k + 1;
        if (b[k].fork || b[k].base != (k == 2 || k == 8 ? 0 : 24) || b[k].next != next ||
            b[k].inputs != inputs[k] || b[k].outputs != outputs[k])
            return false;
    }
    // The longest lane executes three fixed blocks and, per row,
    // one branch, five setup blocks, 8*128 steps and two advances.
    const I n = b[1].in[0].address, row = b[0].out[0].reg, bank = b[7].in[0].port;
    if (n <= 0 || row <= MODEL_SIZE || (unsigned)row + 4 >= m->registers ||
        (unsigned)bank >= m->ports || (uint64_t)n + width > INT_MAX ||
        m->watchdog < 3 + ((n + (uint64_t)width - 1) / width) * 1032)
        return false;
    // The loader bounds RAM by INT_MAX. All row addresses are
    // positive or zero, including the one-past final increment.
    const I src = b[5].in[0].address, mid = b[3].in[1].address;
    const Port data = m->bank[bank];
    if (!data.ram || mid < 127 || src < 0 || (int64_t)src + n > mid - 127 ||
        (int64_t)mid - 127 + (int64_t)n * 256 > data.size)
        return false;
    using namespace stream;
    const Ops move = {{23, 0, 1}}, sum = {{19, 19, 1}, {0, 19, 2}, {19, 1, 3}}, sub = {{0, 1, 1}},
              test = {{1, 0, 5}, {2, 2, 2}, {19, 19, 3}, {3, 19, 4}, {19, 2, 5}};
    auto check = [&](int k, Ops op, Pins in, Pins dest = {}) {
        return same(b[k].code, op) && pins(b[k].in, in) && pins(b[k].out, dest);
    };
    if (!check(0, move, {{24, REGISTER, LANE}, {47, VALUE, 0}}, {{row, REGISTER, 24}}) ||
        !check(1, test,
               {{24, VALUE, n},
                {25, REGISTER, row},
                {26, VALUE, entry + 17},
                {27, VALUE, entry + 2}}) ||
        !same(b[2].code, move))
        return false;
    for (int k = 0; k < 24; ++k) {
        Pin p = b[2].in[k];
        int init = k == 18 ? -(1 << 29) : k == 20 ? 1 << 29 : k == 21 ? -1 : k == 22 ? 1 : 0;
        if (p.reg != k || p.port != VALUE || p.address != init)
            return false;
    }
    for (int j = 0; j < 2; ++j) {
        if (!stride(b[3 + j].code, 256) ||
            !pins(b[3 + j].in, {{24, REGISTER, row}, {25, VALUE, mid + j}}) ||
            !pins(b[3 + j].out, {{row + 1 + j, REGISTER, 25}}) ||
            !check(9 + j, move, {{24, REGISTER, 2 + j}, {47, VALUE, 0}},
                   {{24, bank, row + 1 + j}}) ||
            !check(11 + j, sub, {{25, REGISTER, row + 1 + j}, {24, VALUE, j ? -1 : 1}},
                   {{row + 1 + j, REGISTER, 25}}))
            return false;
    }
    if (!check(5, sum, {{24, VALUE, src}, {25, REGISTER, row}}, {{row + 3, REGISTER, 25}}) ||
        !check(6, move, {{24, VALUE, 128}, {47, VALUE, 0}}, {{row + 4, REGISTER, 24}}) ||
        !check(7, move, {{24, bank, row + 3}, {47, VALUE, 0}}, {{0, REGISTER, 24}}) ||
        !check(8,
               {{1, 1, 1},
                {0, 1, 2},
                {1, 2, 3},
                {3, 3, 4},
                {19, 19, 5},
                {4, 19, 6},
                {19, 3, 7},
                {0, 4, 8}},
               {}) ||
        !check(13, sub, {{25, REGISTER, row + 4}, {24, VALUE, 1}}, {{row + 4, REGISTER, 25}}) ||
        !check(14, test,
               {{24, VALUE, 1},
                {25, REGISTER, row + 4},
                {26, VALUE, entry + 7},
                {27, VALUE, entry + 15}}) ||
        !check(15, sum, {{24, REGISTER, row}, {25, REGISTER, LANES}}, {{row, REGISTER, 25}}) ||
        !check(16, move, {{24, VALUE, entry + 1}, {47, VALUE, 0}}) ||
        !check(17, move, {{24, VALUE, HALT}, {47, VALUE, 0}}))
        return false;
    *out = {data.ram + src, data.ram + mid - 127, n};
    return true;
}
} // namespace digits
#endif
