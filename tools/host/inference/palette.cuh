// Pack the exact observed ROM responses to 16-bit source words, including
// the distinguished out-of-range high digit. Never narrow an invalid digit.
#include <algorithm>
#include <vector>
#include "affine.cuh"
namespace book {
struct Dict {
    unsigned reverse[4096] = {};
    uint16_t code[65536];
    bool init(stream::View v) {
        uint16_t seen[65536] = {};
        unsigned next = 1;
        reverse[0] = 65536;
        for (int i = 0; i < 65536; ++i) {
            unsigned h = v.hi[i], l = v.lo[i];
            if (h > 256 || l > 255)
                return false;
            if (h == 256) {
                code[i] = 0;
                continue;
            }
            unsigned val = h * 256 + l;
            if (!seen[val]) {
                if (next >= 4096)
                    return false;
                reverse[next] = val;
                seen[val] = next++;
            }
            code[i] = seen[val];
        }
        return true;
    }
    // Eight indices occupy three 32-bit words. Adjacent lanes read
    // adjacent words for the same group of eight columns.
    void pack(stream::View v, unsigned *dest) const {
#pragma omp parallel for schedule(static) num_threads(6)
        for (int base = 0; base < v.n; base += 32) {
            for (int col = 0; col < v.cols; col += 256) {
                for (int lane = 0; lane < 32; ++lane) {
                    auto in = v.wt + size_t(base + lane) * v.cols + col;
                    auto start = dest + (size_t(base) * v.cols + col * 32) * 3 / 8 + lane;
                    for (int j = 0; j < 256; j += 8) {
                        unsigned a = code[in[j]], b = code[in[j + 1]], c = code[in[j + 2]],
                                 d = code[in[j + 3]];
                        unsigned e = code[in[j + 4]], f = code[in[j + 5]], g = code[in[j + 6]],
                                 h = code[in[j + 7]];
                        auto out = start + j * 12;
                        out[0] = a | (b << 12) | (c << 24);
                        out[32] = (c >> 8) | (d << 4) | (e << 16) | (f << 28);
                        out[64] = (f >> 4) | (g << 8) | (h << 20);
                    }
                }
            }
        }
    }
};
// One matrix uses far fewer responses than the whole image. Number its
// 1,023 most frequent ones with ten bits. Number 0 adds nothing during the
// traversal: the exact response of each such column is listed per row and
// added inside the same 128-column chunk, so every sum and every prefix
// check stays identical to the twelve-bit store.
struct Local {
    enum { codes = 1024, nothing = 128 * 256 + 128 };
    unsigned rom[codes];
    uint16_t code[65536];
    static_assert(stream::limit <= 32768, "listed column must fit in 15 bits");
    // Keep the twelve-bit layout when more than 0.3% of the sample spills.
    bool init(const Dict &dict, const uint16_t *sample, size_t count) {
        size_t seen[4096] = {};
        for (size_t i = 0; i < count; ++i)
            ++seen[dict.code[sample[i]]];
        unsigned order[4095];
        for (unsigned i = 0; i < 4095; ++i)
            order[i] = i + 1;
        std::stable_sort(order, order + 4095,
                         [&](unsigned a, unsigned b) { return seen[a] > seen[b]; });
        uint16_t slot[4096] = {};
        rom[0] = nothing;
        size_t kept = 0;
        for (unsigned i = 1; i < codes; ++i) {
            rom[i] = dict.reverse[order[i - 1]];
            slot[order[i - 1]] = i;
            kept += seen[order[i - 1]];
        }
        if (!count || (count - kept) * 1000 > count * 3)
            return false;
        // The rejecting source words keep number 0 and reach the list.
        for (unsigned i = 0; i < 65536; ++i)
            code[i] = slot[dict.code[i]];
        return true;
    }
    // Sixteen numbers occupy five 32-bit words. Lanes interleave exactly as
    // in Dict::pack. Each worker owns the exception lists of its 32 rows.
    void pack(stream::View v, unsigned *dest, const Dict &dict,
              std::vector<unsigned> *listed) const {
#pragma omp parallel for schedule(static) num_threads(6)
        for (int base = 0; base < v.n; base += 32) {
            for (int col = 0; col < v.cols; col += 256) {
                for (int lane = 0; lane < 32; ++lane) {
                    auto in = v.wt + size_t(base + lane) * v.cols + col;
                    auto start = dest + (size_t(base / 32) * v.cols + col) * 10 + lane;
                    for (int j = 0; j < 256; j += 16) {
                        unsigned q[16];
                        for (int i = 0; i < 16; ++i) {
                            q[i] = code[in[j + i]];
                            if (!q[i])
                                listed[base + lane].push_back(
                                    (dict.reverse[dict.code[in[j + i]]] << 15) |
                                    unsigned(col + j + i));
                        }
                        auto out = start + j * 10;
                        out[0] = q[0] | (q[1] << 10) | (q[2] << 20) | (q[3] << 30);
                        out[32] = (q[3] >> 2) | (q[4] << 8) | (q[5] << 18) | (q[6] << 28);
                        out[64] = (q[6] >> 4) | (q[7] << 6) | (q[8] << 16) | (q[9] << 26);
                        out[96] = (q[9] >> 6) | (q[10] << 4) | (q[11] << 14) | (q[12] << 24);
                        out[128] = (q[12] >> 8) | (q[13] << 2) | (q[14] << 12) | (q[15] << 22);
                    }
                }
            }
        }
    }
};
// `row[r]..row[r + 1]` bounds the listed cells of row r in `cell`. Each
// holds the column in the low 15 bits and the 17-bit response above it.
struct View {
    const unsigned *data, *rom;
    const unsigned *row, *cell;
};
template <int W> __device__ static inline void unpack(const unsigned *p, unsigned *q) {
    if constexpr (W == 12) {
        unsigned a = p[0], b = p[32], c = p[64];
        q[0] = a & 4095;
        q[1] = (a >> 12) & 4095;
        q[2] = (a >> 24) | ((b & 15) << 8);
        q[3] = (b >> 4) & 4095;
        q[4] = (b >> 16) & 4095;
        q[5] = (b >> 28) | ((c & 255) << 4);
        q[6] = (c >> 8) & 4095;
        q[7] = c >> 20;
    } else {
        unsigned a = p[0], b = p[32], c = p[64], d = p[96], e = p[128];
        q[0] = a & 1023;
        q[1] = (a >> 10) & 1023;
        q[2] = (a >> 20) & 1023;
        q[3] = (a >> 30) | ((b & 255) << 2);
        q[4] = (b >> 8) & 1023;
        q[5] = (b >> 18) & 1023;
        q[6] = (b >> 28) | ((c & 63) << 4);
        q[7] = (c >> 6) & 1023;
        q[8] = (c >> 16) & 1023;
        q[9] = (c >> 26) | ((d & 15) << 6);
        q[10] = (d >> 4) & 1023;
        q[11] = (d >> 14) & 1023;
        q[12] = (d >> 24) | ((e & 3) << 8);
        q[13] = (e >> 2) & 1023;
        q[14] = (e >> 12) & 1023;
        q[15] = e >> 22;
    }
}
// Listed cells of one row are sorted by column. A section finds its first
// one, then adds every listed term before leaving that term's 128-column
// chunk. Each chunk therefore starts from the same partial sums as the
// twelve-bit store, and the prefix checks below are unchanged.
struct Cursor {
    unsigned at, stop;
    int next;
};
template <int W> __device__ static inline Cursor seek(const View &w, int row, int first) {
    Cursor c = {0, 0, INT_MAX};
    if constexpr (W == 10) {
        unsigned low = w.row[row], high = w.row[row + 1];
        c.stop = high;
        while (low < high) {
            unsigned mid = low + (high - low) / 2;
            if ((int)(w.cell[mid] & 32767) < first)
                low = mid + 1;
            else
                high = mid;
        }
        c.at = low;
        if (c.at < c.stop)
            c.next = w.cell[c.at] & 32767;
    }
    return c;
}
template <int B>
__device__ static inline unsigned settle(const View &w, Cursor &c, int limit, int which,
                                         unsigned *x, unsigned *y) {
    unsigned bad = 0;
    while (c.next < limit) {
        unsigned val = w.cell[c.at] >> 15;
        bad |= val;
#pragma unroll
        for (int b = 0; b < B; b++) {
            unsigned k = stream::steps[c.next][b + which];
            x[b] -= (128u - (val >> 8)) * k;
            y[b] -= (128u - (val & 255)) * k;
        }
        ++c.at;
        c.next = c.at < c.stop ? int(w.cell[c.at] & 32767) : INT_MAX;
    }
    return bad;
}
// The same bound as group.cuh protects each 128-step subtraction
// chain. Retain a conservative envelope per section. Shift each envelope
// by the preceding totals and replay if any prefix might leave int32.
template <int W, int B>
static __global__ void read(stream::Group g, View w, int *error, int *retry) {
    constexpr int S = 8, G = W == 10 ? 16 : 8;
    if (stream::invalid) {
        if (!threadIdx.x && !blockIdx.x && !blockIdx.y)
            *retry = 1;
        return;
    }
    int lane = threadIdx.x & 31, section = threadIdx.x / 32;
    int row = blockIdx.x * 32 + lane;
    int which = B * blockIdx.y;
    int cols = g.lane[0].cols;
    int first = cols / 128 * section / S * 128, end = cols / 128 * (section + 1) / S * 128;
    const unsigned *p = w.data + (size_t(blockIdx.x) * cols + first) * W + lane;
    unsigned x[B] = {}, y[B] = {}, bad = 0;
    bool unsure = false;
    int lo[B] = {}, hi[B] = {}, ly[B] = {}, hy[B] = {};
    Cursor rest = seek<W>(w, row, first);
    for (int c = first; c < end; c += 128) {
        if (interrupted(c - first))
            atomicMax(error, 4);
#pragma unroll
        for (int b = 0; b < B; b++) {
            unsigned amount = stream::bound[c / 128][b + which];
            unsigned left = x[b] ^ 0x80000000u, right = y[b] ^ 0x80000000u;
            unsure |=
                amount > 16777215 || min(min(left, ~left), min(right, ~right)) < amount * 128u;
            lo[b] = min(lo[b], int(x[b] - amount * 128u));
            hi[b] = max(hi[b], int(x[b] + amount * 128u));
            ly[b] = min(ly[b], int(y[b] - amount * 128u));
            hy[b] = max(hy[b], int(y[b] + amount * 128u));
        }
#pragma unroll 1
        for (int j = 0; j < 128; j += G) {
            unsigned r[G];
            unpack<W>(p + (c - first + j) * W, r);
#pragma unroll
            for (int i = 0; i < G; i++) {
                unsigned val = w.rom[r[i]];
                bad |= val;
#pragma unroll
                for (int b = 0; b < B; b++) {
                    unsigned k = stream::steps[c + j + i][b + which];
                    x[b] -= (128u - (val >> 8)) * k;
                    y[b] -= (128u - (val & 255)) * k;
                }
            }
        }
        if constexpr (W == 10)
            bad |= settle<B>(w, rest, c + 128, which, x, y);
    }
    if (__syncthreads_or(bad >= 65536 || unsure)) {
        if (bad >= 65536)
            atomicMax(error, 3);
        if (unsure)
            atomicExch(retry, 1);
        return;
    }
    __shared__ int sums[B][6][32 * S];
#pragma unroll
    for (int b = 0; b < B; b++) {
        int tid = threadIdx.x;
        sums[b][0][tid] = x[b];
        sums[b][1][tid] = y[b];
        sums[b][2][tid] = lo[b];
        sums[b][3][tid] = hi[b];
        sums[b][4][tid] = ly[b];
        sums[b][5][tid] = hy[b];
    }
    __syncthreads();
    if (section < B) {
        long long u = 0, v = 0;
        auto a = sums[section];
        for (int i = lane; i < 32 * S; i += 32) {
            if (u + a[2][i] < INT_MIN || u + a[3][i] > INT_MAX || v + a[4][i] < INT_MIN ||
                v + a[5][i] > INT_MAX) {
                atomicExch(retry, 1);
                return;
            }
            u += a[0][i];
            v += a[1][i];
        }
        g.lane[section + which].upper[row] = u;
        g.lane[section + which].lower[row] = v;
    }
}
template <int W, int B, int S, int U = 1, int M = 0, int R = 1>
static __global__ void shared(stream::Group g, View w, int *error, int *retry) {
    constexpr int G = W == 4 ? 32 : W == 10 ? 16 : 8;
    constexpr int UU = W == 10 && U > 1 ? U / 2 : U;

    if (stream::invalid) {
        if (!threadIdx.x && !blockIdx.x && !blockIdx.y)
            *retry = 1;
        return;
    }
    int lane = threadIdx.x & 31, section = threadIdx.x / 32;
    int group = blockIdx.x / R;
    int row = group * 32 + lane;
    int which = B * (R == 1 ? blockIdx.y : blockIdx.x % R);
    int cols = g.lane[0].cols;
    int first = cols / 128 * section / S * 128, end = cols / 128 * (section + 1) / S * 128;
    const unsigned *p = w.data + (size_t(group) * cols + first) * W + lane;
    unsigned x[B] = {}, y[B] = {}, bad = 0;
    bool unsure = false;
    unsigned peak[B] = {};
    Cursor rest = seek<W>(w, row, first);
    for (int c = first; c < end; c += 128) {
        if (interrupted(c - first))
            atomicMax(error, 4);
#pragma unroll
        for (int b = 0; b < B; b++) {
            unsigned amount = stream::bound[c / 128][b + which];
            unsigned ax = min(x[b], 0u - x[b]), ay = min(y[b], 0u - y[b]);
            peak[b] = max(peak[b], max(ax, ay) + min(amount, 16777216u) * 128u);
            unsure |= amount > 16777215 || peak[b] > INT_MAX;
        }
#pragma unroll UU
        for (int j = 0; j < 128; j += G) {
            unsigned r[G];
            if constexpr (W == 4)
                Grid::decode<G>(w.data, row, cols, c + j, r);
            else
                unpack<W>(p + (c - first + j) * W, r);
            uint4 activations[G / 4];
            if constexpr (B == 1) {
#pragma unroll
                for (int k = 0; k < G / 4; k++)
                    activations[k] = __ldg(reinterpret_cast<const uint4 *>(
                        stream::single + c + j + 4 * k));
            }
#pragma unroll
            for (int i = 0; i < G; i++) {
                unsigned val = W == 4 ? r[i] : __ldg(w.rom + r[i]);
                bad |= val;
#pragma unroll
                for (int g = 0; g < (M == 1 ? B / 4 : B); g++) {
                    if constexpr (B == 1) {
                        uint4 a = activations[i / 4];
                        unsigned k[] = {a.x, a.y, a.z, a.w};
                        x[0] -= (128u - (val >> 8)) * k[i % 4];
                        y[0] -= (128u - (val & 255)) * k[i % 4];
                    } else if constexpr (M == 1) {
                        uint4 vals = __ldg((uint4 *)(&stream::steps[c + j + i][which + 4 * g]));
                        unsigned k[] = {vals.x, vals.y, vals.z, vals.w};
#pragma unroll
                        for (int t = 0; t < 4; t++) {
                            x[4 * g + t] -= (128u - (val >> 8)) * k[t];
                            y[4 * g + t] -= (128u - (val & 255)) * k[t];
                        }
                    } else {
                        unsigned k = __ldg((unsigned *)&stream::steps[c + j + i][g + which]);
                        x[g] -= (128u - (val >> 8)) * k;
                        y[g] -= (128u - (val & 255)) * k;
                    }
                }
            }
        }
        if constexpr (W == 10)
            bad |= settle<B>(w, rest, c + 128, which, x, y);
    }
    if (__syncthreads_or(bad >= 65536 || unsure)) {
        if (bad >= 65536)
            atomicMax(error, 3);
        if (unsure)
            atomicExch(retry, 1);
        return;
    }
    __shared__ int sums[B][3][32 * S];
#pragma unroll
    for (int b = 0; b < B; b++) {
        int tid = threadIdx.x;
        sums[b][0][tid] = x[b];
        sums[b][1][tid] = y[b];
        sums[b][2][tid] = peak[b];
    }
    __syncthreads();
    for (int id = section; id < B; id += S) {
        long long u = 0, v = 0;
        auto a = sums[id];
        for (int i = lane; i < 32 * S; i += 32) {
            long long room = INT_MAX - a[2][i];
            if (u > room || u < -room || v > room || v < -room) {
                atomicExch(retry, 1);
                return;
            }
            u += a[0][i];
            v += a[1][i];
        }
        g.lane[id + which].upper[row] = u;
        g.lane[id + which].lower[row] = v;
    }
}
} // namespace book
