// Run the exact GPU row body against the banked CPU test image on any host.
#include "../tools/host/inference/gpu.h"
#include "../tools/host/inference/rows.h"
#include "../tools/host/inference/digits.h"
#include <cassert>
#include <cstring>
#include <vector>

struct {
    int x;
} blockIdx, blockDim, threadIdx;
static bool cancelled;
static bool interrupted(int) { return cancelled; }
static void atomicMax(int *p, int x) {
    if (x > *p)
        *p = x;
}
#define __global__
#include "../tools/host/inference/rows.cuh"
#define __device__
#include "../tools/host/inference/sections.cuh"
#undef __device__

template <bool tiled> static int segmented(stream::View v, int row) {
    stream::Sections part;
    int error = 0;
    for (int i = 0; i < part.parts; ++i)
        if (!part.scan<tiled>(v, row, 32 * i + row % 32, &error))
            return error;
    part.finish(v, row, row % 32, &error);
    return error;
}

static unsigned width;
int gpu_start(const Machine *, unsigned n) {
    width = n;
    return 0;
}
void gpu_report() {}
void gpu_cancel() { cancelled = true; }

template <class View, class Decode>
static void mutations(Machine m, int entry, View unused, Decode decode, int blocks) {
    auto rejected = [&] { assert(!decode(&m, entry, width, &unused)); };
    auto mutate = [&](auto &x) {
        x ^= 1;
        rejected();
        x ^= 1;
    };
    for (int i = 0; i < blocks; ++i) {
        auto &b = m.blocks[entry + i];
        auto keep = b;
        std::vector<Pin> pins(b.in, b.in + b.inputs);
        b.in = pins.data();
        for (auto &p : pins) {
            mutate(p.reg);
            if (p.port < 0) {
                mutate(p.port);
            } else {
                // Adjacent ports may both be valid ROMs. An out-of-range
                // input must never be decoded, regardless of its contents.
                int saved = p.port;
                p.port = m.ports;
                rejected();
                p.port = saved;
            }
        }
        std::vector<Pin> outputs(b.out, b.out + b.outputs);
        b.out = outputs.data();
        for (auto &p : outputs) {
            mutate(p.reg);
            mutate(p.port);
            mutate(p.address);
        }
        mutate(b.base);
        mutate(b.next);
        mutate(b.fork);
        mutate(b.inputs);
        mutate(b.outputs);
        std::vector<unsigned> storage(1 + (b.code->n * sizeof(Op) + 3) / 4);
        auto copy = reinterpret_cast<Program *>(storage.data());
        memcpy(copy, b.code, 4 + b.code->n * sizeof(Op));
        b.code = copy;
        for (unsigned j = 0; j < copy->n; ++j) {
            mutate(copy->ops[j].a);
            mutate(copy->ops[j].b);
            mutate(copy->ops[j].jump);
        }
        b = keep;
    }
    m.watchdog = 2;
    rejected();
}

static void check_decoder(Machine m, int entry, stream::View v) {
    mutations(m, entry, v, stream::decode, 24);
    // Fault before an opposite subtraction could undo the overflow.
    std::vector<int> table(v.cols * 256);
    v.table = table.data();
    table[v.hi[v.wt[0]]] = INT_MIN;
    table[256 + v.hi[v.wt[1]]] = 1;
    int fault = 0;
    stream::run(v, &fault);
    assert(fault == 3);
    assert(segmented<false>(v, 0) == 3);
    int boundary = v.cols / stream::Sections::parts;
    for (int sign : {-1, 1}) {
        // Each section fits on its own. The second overflows only when
        // the preceding sum is included, then immediately cancels.
        table[v.hi[v.wt[0]]] = sign * INT_MAX;
        table[256 + v.hi[v.wt[1]]] = 0;
        table[256 * boundary + v.hi[v.wt[boundary]]] = 2 * sign;
        table[256 * (boundary + 1) + v.hi[v.wt[boundary + 1]]] = -2 * sign;
        *v.upper = 42;
        assert(segmented<false>(v, 0) == 3);
        assert(*v.upper == 42);
    }
    std::fill(table.begin(), table.end(), 0);
    std::vector<int> hi(65536, 256);
    v.hi = hi.data();
    fault = 0;
    stream::run(v, &fault);
    assert(fault == 3);
    assert(segmented<false>(v, 0) == 3);
    cancelled = true;
    stream::run(v, &fault);
    assert(fault == 4);
    assert(segmented<false>(v, 0) == 4);
    cancelled = false;
}

int gpu_launch(const Machine *m, const I *, I entry) {
    digits::View d;
    if (digits::decode(m, entry, width, &d)) {
        mutations(*m, entry, d, digits::decode, 18);
        Machine timed = *m;
        timed.watchdog = 1034;
        assert(!digits::decode(&timed, entry, width, &d));
        timed.watchdog++;
        assert(digits::decode(&timed, entry, width, &d));
        for (int i = 0; i < d.n; ++i) {
            int x = d.input[i];
            if (x < -16777215 || x > 16777215)
                return 3;
            for (int j = 0; j < 256; ++j)
                d.table[i * 256 + j] = x * (128 - j);
        }
        return 0;
    }
    stream::View v;
    assert(stream::decode(m, entry, width, &v));
    threadIdx.x = 0;
    check_decoder(*m, entry, v);
    int fault = 0;
    for (; threadIdx.x <= v.n; ++threadIdx.x)
        stream::run(v, &fault);
    if (v.n % 32 == 0) {
        std::vector<uint16_t> tiled(v.n * v.cols);
        for (int i = 0; i < v.n; ++i)
            for (int j = 0; j < v.cols; ++j) {
                unsigned w = v.wt[i * v.cols + j];
                int row = i / 32 * 32 + j % 32;
                int col = j / 32 * 32 + i % 32;
                tiled[row * v.cols + col] = (v.hi[w] << 8) | v.lo[w];
            }
        auto copy = v;
        copy.wt = tiled.data();
        copy.hi = copy.lo = nullptr;
        std::vector<int> a(v.n), b(v.n);
        copy.upper = a.data();
        copy.lower = b.data();
        for (threadIdx.x = 0; threadIdx.x < v.n; ++threadIdx.x) {
            stream::run<true>(copy, &fault);
            assert(a[threadIdx.x] == v.upper[threadIdx.x]);
            assert(b[threadIdx.x] == v.lower[threadIdx.x]);
            int j = threadIdx.x;
            auto raw = v;
            raw.upper = a.data();
            raw.lower = b.data();
            a[j] = b[j] = 0;
            assert(segmented<false>(raw, j) == 0);
            assert(a[j] == v.upper[j] && b[j] == v.lower[j]);
            a[j] = b[j] = 0;
            assert(segmented<true>(copy, j) == 0);
            assert(a[j] == v.upper[j] && b[j] == v.lower[j]);
        }
    }
    return fault;
}
