// Differential tests for the two generated decoders. No CUDA toolkit required.
#include "../adapters/arch/bank_types.h"
#include <cassert>
#include <climits>
#include <cstring>
#include <random>

#define XOS_SUB __builtin_sub_overflow
#define XOS_LANE
#define XOS_INTERRUPTED(budget) false
#include "compare.h"

static int reference(const Program *p, I *r) {
    for (unsigned i = 0; i < p->n;) {
        Op x = p->ops[i];
        if (XOS_SUB(r[x.b], r[x.a], &r[x.b]))
            return 1;
        i = r[x.b] <= 0 ? x.jump : i + 1;
    }
    return 0;
}

template <unsigned N>
static void check_slot(const Op (&tape)[N], unsigned id) {
    std::mt19937 rng(4305);
    alignas(Program) unsigned char raw[4 + N * sizeof(Op)];
    auto p = reinterpret_cast<Program *>(raw);
    p->n = N;
    memcpy(p->ops, tape, sizeof tape);
    assert(match_slot(p) == id);
    unsigned resumed = 0, direct = 0;
    for (int n = 0; n < 1000; n++) {
        I x[24], y[24], before[24];
        for (I &cell : x)
            cell = rng();
        x[9] = x[10] = x[23] = 0;
        x[1] = (I)(rng() % 131073) - 65536;
        x[0] = (I)(rng() % 30000000) - 15000000;
        x[18] = -(1 << 29);
        x[20] = 1 << 29;
        x[21] = -1;
        x[22] = 1;
        if (n % 4 == 0)
            x[9] = INT_MAX;
        if (n % 7 == 0)
            x[18 + rng() % 6] = (I)rng();
        if (n % 11 == 0)
            x[0] = INT_MIN;
        memcpy(before, x, sizeof x);
        memcpy(y, x, sizeof x);
        int fault = reference(p, x);
        assert(fault == unrolled(id, y));
        assert(!memcmp(fault ? before : x, y, sizeof x));
        memcpy(y, before, sizeof y);
        int status = gpu_unrolled(id, y);
        if (status == 2) {
            ++resumed;
            assert(!memcmp(before, y, sizeof y));
            status = reference(p, y);
        } else {
            ++direct;
            assert(!memcmp(fault ? before : x, y, sizeof x));
        }
        assert(status == fault);
        if (!fault)
            assert(!memcmp(x, y, sizeof x));
    }
    assert(resumed && direct);
    p->ops[N - 1].a ^= 1;
    assert(match_slot(p) == 0);
}

#include "idle.h"
#define run_slot reference
static int fork_lanes(const Machine *, I *, I) { return 3; }
#include "../adapters/arch/bank_lane.h"

static void check_idle() {
    struct Prog {
        unsigned n;
        Op ops[5];
    } mov{1, {{23, 0, 1}}}, branch{5, {{1, 0, 5}, {2, 2, 2}, {19, 19, 3}, {3, 19, 4}, {19, 2, 5}}};
    Pin inA[] = {{24, REGISTER, LANE}, {47, VALUE, 0}}, outA[] = {{58, REGISTER, 24}},
        inB[] = {{24, VALUE, 16}, {25, REGISTER, 58}, {26, VALUE, 3}, {27, VALUE, 2}},
        inH[] = {{24, VALUE, HALT}, {47, VALUE, 0}};
    Block blocks[] = {{(Program *)&mov, inA, outA, 24, 1, 0, 2, 1, 0, 0},
                      {(Program *)&branch, inB, nullptr, 24, -29, 0, 4, 0, 0, 0},
                      {(Program *)&mov, inH, nullptr, 24, HALT, 0, 0, 0, 0, 0},
                      {(Program *)&mov, inH, nullptr, 24, -27, 0, 2, 0, 0, 0}};
    Machine m = {4, 64, 0, 0, blocks, nullptr, 3};
    std::mt19937 rng(2026);
    for (unsigned i = 0; i < 10000; i++) {
        unsigned n = inB[0].address = 1 + rng() % 20479;
        assert(active_lanes(&m, 0, 20480) == n);
        I r[64];
        for (I &x : r)
            x = (I)rng();
        r[LANE] = n + rng() % (20480 - n);
        assert(!clock_lane(&m, r, 0, 1));
        m.watchdog = 2;
        assert(active_lanes(&m, 0, 20480) == 20480);
        assert(clock_lane(&m, r, 0, 1) == 4);
        m.watchdog = 3;
        Pin *pins[] = {inA, inA + 1, outA, inB, inB + 1, inB + 2, inB + 3, inH, inH + 1};
        Pin &p = *pins[rng() % 9];
        p.reg ^= 1;
        assert(active_lanes(&m, 0, 20480) == 20480);
        p.reg ^= 1;
        Op &op = branch.ops[rng() % 5];
        op.jump ^= 1;
        assert(active_lanes(&m, 0, 20480) == 20480);
        op.jump ^= 1;
    }
    inB[0].address = -1;
    assert(active_lanes(&m, 0, 20480) == 20480);
    inB[0].address = 16;
    blocks[3].outputs = 1;
    assert(active_lanes(&m, 0, 20480) == 20480);
}

int main() {
    check_idle();
    check_slot(tape_1, 1);
    check_slot(tape_2, 2);
    std::mt19937 rng(4305);
    static I hi[65536], lo[65536], a[256 * 64], b[256 * 64];
    uint16_t w[64];
    Pin first[] = {{27, 0, 24}, {28, 1, 27}, {29, 2, 27}}, second[] = {{3, 3, 28}, {4, 4, 29}};
    Port banks[] = {{64, nullptr, nullptr, w},
                    {65536, nullptr, hi},
                    {65536, nullptr, lo},
                    {256 * 64, a, a},
                    {256 * 64, b, b}};
    Block blocks[2] = {};
    blocks[0].in = first;
    blocks[1].in = second;
    Machine m = {};
    m.bank = banks;
    m.blocks = blocks;
    for (int n = 0; n < 20000; n++) {
        I x[48] = {}, y[48];
        x[5] = (I)rng();
        x[6] = (I)rng();
        x[7] = 1 + rng() % 64;
        x[9] = 2;
        x[22] = 1;
        x[25] = -255;
        x[30] = 255;
        x[31] = 256;
        x[32] = 1;
        x[33] = -1;
        for (unsigned j = 0; j < 64; j++) {
            w[j] = j;
            hi[j] = rng() % 256;
            lo[j] = rng() % 256;
            a[j * 256 + hi[j]] = (int)(rng() % 10001) - 5000;
            b[j * 256 + lo[j]] = (int)(rng() % 10001) - 5000;
        }
        unsigned pos = rng() % 16;
        switch (n % 13) {
        case 0:
            hi[pos] = 256;
            break;
        case 1:
            lo[pos] = INT_MAX;
            break;
        case 2:
            x[24] = rng() % 64;
            break;
        case 3:
            x[5] = INT_MIN;
            break;
        case 4:
            x[6] = INT_MAX;
            break;
        case 5:
            x[25] = INT_MIN + 10;
            break;
        case 6:
            x[22] = 2;
            break;
        case 7:
            hi[pos] = INT_MIN;
            break;
        case 8:
            x[8] = 1;
            break;
        default:
            break;
        }
        uint64_t left = 2 + rng() % 160, other = left;
        int pc = 0, next = 0;
        memcpy(y, x, sizeof x);
        int fault = run_0(&m, x, &pc, &left);
        assert(fault == run_1(&m, y, &next, &other));
        if (!fault)
            assert(pc == next && left == other && !memcmp(x, y, sizeof x));
    }
}
