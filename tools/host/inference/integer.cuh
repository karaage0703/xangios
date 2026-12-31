// Evaluate 16 certified scalar streams in one warp. A is 16 positions by
// 32 terms, B is 32 terms by 8 output rows. Permute each 64-column pair of
// tiles so each lane reads its original contiguous 16 packed weights.
namespace book {
#if defined(XOS_COMPACT)
struct Digits {
    uint4 a[2][3][32];
};
static __device__ Digits digits[stream::limit / 64];

static __global__ void split(int *retry) {
#if defined(__CUDA_ARCH__) && __CUDA_ARCH__ < 800
    // Older embedded PTX can be JIT-compiled for a newer device. In
    // that case decline the fast path even if the device reports SM 8+.
    if (!threadIdx.x)
        atomicExch(retry, 1);
    return;
#endif
    // Signed base-256 decomposition. If a fourth digit is necessary
    // for even one activation, discard the partial results and retry
    // with the full scalar steps. Keep the input certificate intact.
    unsigned lane = threadIdx.x, b = lane >> 2;
    unsigned start = 64 * blockIdx.x + 16 * (lane & 3);
    for (unsigned step = 0; step < 2; ++step) {
        unsigned digit[3][4] = {};
#pragma unroll
        for (int j = 0; j < 4; ++j) {
#pragma unroll
            for (int k = 0; k < 4; ++k) {
                int v = stream::steps[start + 8 * step + 4 * (j / 2) + k][b + 8 * (j % 2)];
#pragma unroll
                for (int d = 0; d < 3; ++d) {
                    int part = static_cast<signed char>(v);
                    digit[d][j] |= (unsigned(part) & 255) << (8 * k);
                    v = (v - part) / 256;
                }
                if (v)
                    atomicExch(retry, 1);
            }
        }
#pragma unroll
        for (int d = 0; d < 3; ++d)
            digits[blockIdx.x].a[step][d][lane] =
                make_uint4(digit[d][0], digit[d][1], digit[d][2], digit[d][3]);
    }
}
// A direct 16-position projection needs only the signed activation
// digits and the 128-term envelope. Each warp covers 32 of those terms.
static __global__ void direct_digits(stream::Group g, int *retry) {
    __shared__ unsigned local[4][16];
    const int t = threadIdx.x, lane = t % 32, warp = t / 32;
    const int cell = blockIdx.x * 2 + warp / 2;
    const int off = cell * 64 + (lane % 4) * 16 + (warp % 2) * 8;
    // Only this kernel sets invalid in the fused path. A failed range
    // check sets retry and substitutes zero for this discarded result.
    if (!t && !blockIdx.x)
        stream::invalid = 0;
    unsigned digit[3][4], sum[2] = {};
#pragma unroll
    for (int j = 0; j < 4; ++j) {
        const int b = lane / 4 + 8 * (j % 2);
        const I *src = g.lane[b].table + off + 4 * (j / 2);
        unsigned packed[4];
#pragma unroll
        for (int k = 0; k < 4; ++k) {
            const I v = src[k];
            // Translate [-128,127] to [0,255] independently in
            // each radix-256 position, then restore each sign bit.
            unsigned z = unsigned(v) + 0x808080;
            // 128 magnitudes <= 128 * 0x808080 < INT_MAX.
            if (z > 0xffffff) {
                atomicExch(retry, 1);
                z = 0x808080;
            } else
                sum[j % 2] += unsigned(abs(v));
            packed[k] = z ^ 0x808080;
        }
#pragma unroll
        for (int d = 0; d < 3; ++d) {
            unsigned u = __byte_perm(packed[0], packed[1], 0x40 + d * 17);
            unsigned v = __byte_perm(packed[2], packed[3], 0x40 + d * 17);
            digit[d][j] = __byte_perm(u, v, 0x5410);
        }
    }
#pragma unroll
    for (int d = 0; d < 3; ++d)
        digits[cell].a[warp % 2][d][lane] =
            make_uint4(digit[d][0], digit[d][1], digit[d][2], digit[d][3]);
#pragma unroll
    for (int i = 0; i < 2; ++i) {
        unsigned x = sum[i];
        x += __shfl_xor_sync(0xffffffff, x, 1);
        x += __shfl_xor_sync(0xffffffff, x, 2);
        if (!(lane % 4))
            local[warp][lane / 4 + 8 * i] = x;
    }
    __syncthreads();
    if (t < 16)
        stream::bound[blockIdx.x][t] = local[0][t] + local[1][t] + local[2][t] + local[3][t];
}

__device__ __forceinline__ void dot8(uint4 a, unsigned u, unsigned v, unsigned *r) {
#if __CUDA_ARCH__ >= 800
    asm("mma.sync.aligned.m16n8k32.row.col.s32.s8.s8.s32 "
        "{%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};"
        : "+r"(r[0]), "+r"(r[1]), "+r"(r[2]), "+r"(r[3])
        : "r"(a.x), "r"(a.y), "r"(a.z), "r"(a.w), "r"(u), "r"(v));
#endif
}
template <int W = 10, int S = 0>
static __global__ void integer(stream::Group g, View w, int *error, int *retry) {
#if defined(__CUDA_ARCH__) && __CUDA_ARCH__ < 800
    // Both digit producers can reach this kernel. Device capability at
    // run time cannot enable instructions missing from older PTX.
    if (!threadIdx.x)
        atomicExch(retry, 1);
    return;
#endif
    if (stream::invalid) {
        if (!threadIdx.x)
            atomicExch(retry, 1);
        return;
    }
    const int lane = threadIdx.x % 32;
    static_assert(!S || W == 4);
    const int tile = S ? blockIdx.x : blockIdx.x * 4 + threadIdx.x / 32;
    const int part = threadIdx.x / 32;
    const int cols = g.lane[0].cols;
    const int b = lane / 4, row = tile * 8 + 2 * (lane % 4);
    unsigned x[4] = {}, y[4] = {}, bad = 0;
    bool unsure = false;
    Cursor cursors[2] = {seek<W>(w, row, 0), seek<W>(w, row + 1, 0)};
    const unsigned *p = w.data;
    if constexpr (W == 10)
        p += (size_t(tile / 4) * cols + (lane % 4) * 16) * 10 + (tile % 4) * 8 + b;
    unsigned peak[4] = {};
    int first = 0, end = cols;
    // S warps share one tile. Each starts at a 128-term boundary
    // with zero accumulators, so even empty sections are valid.
    if constexpr (S) {
        first = cols / 128 * part / S * 128;
        end = cols / 128 * (part + 1) / S * 128;
    }
    for (int c = first; c < end; c += 128) {
        if (interrupted(c - first))
            atomicMax(error, 4);
#pragma unroll
        for (int i = 0; i < 4; ++i) {
            unsigned bound = stream::bound[c / 128][b + 8 * (i / 2)];
            unsigned ax = min(x[i], 0u - x[i]), ay = min(y[i], 0u - y[i]);
            unsigned envelope = max(ax, ay) + min(bound, 16777215u) * 128u;
            if constexpr (S)
                peak[i] = max(peak[i], envelope);
            unsure |= bound > 16777215 || envelope > INT_MAX;
        }
        // One partial is at most 128 * 128 * 128 in magnitude. Combine
        // its digits modulo 2^32. The conservative prefix envelope above
        // covers each of the original 128 subtractions including exceptions.
        unsigned high[3][4] = {}, low[3][4] = {};
#pragma unroll
        for (int j = c; j < c + 128; j += 64) {
            unsigned r[16];
            if constexpr (W == 4 && !Grid::tiles)
                Grid::decode<16>(p, tile * 8 + b, cols, j + (lane % 4) * 16, r);
            else if constexpr (W != 4)
                unpack<10>(p + j * 10, r);
#pragma unroll
            for (int k = 0; k < 2; ++k) {
                unsigned upper[2], lower[2];
                if constexpr (W == 4 && Grid::tiles) {
                    int col = j + (lane % 4) * 16;
                    const auto cell = p + (size_t(tile / 4) * cols + col) / 256 * 33 * 32;
                    unsigned param = cell[1024 + (tile % 4) * 8 + b];
                    auto load = *reinterpret_cast<const uint2 *>(cell + ((col % 256) / 64) * 256 +
                                                                 (tile % 4) * 64 +
                                                                 ((col % 64) / 16) * 16 + b * 2);
                    unsigned word = k ? load.y : load.x;
                    unsigned stride = param & 65535u;
                    unsigned base = ((int(param) >> 16) + 32896) * 65537u;
                    unsigned pair[4];
#pragma unroll
                    for (int i = 0; i < 4; ++i)
                        pair[i] = base + stride * ((word >> (4 * i)) & 0x000f000fu);
#pragma unroll
                    for (int i = 0; i < 2; ++i) {
                        lower[i] = __byte_perm(pair[2 * i], pair[2 * i + 1], 0x6240) ^ 0x80808080u;
                        upper[i] = __byte_perm(pair[2 * i], pair[2 * i + 1], 0x7351) ^ 0x80808080u;
                    }
                } else {
#pragma unroll
                    for (int t = 0; t < 2; ++t) {
                        // A ten-bit palette has only valid entries. Traps stay
                        // on the exception list and are handled explicitly.
                        unsigned v[4];
#pragma unroll
                        for (int i = 0; i < 4; ++i)
                            v[i] =
                                W == 4 ? r[k * 8 + t * 4 + i] : __ldg(w.rom + r[k * 8 + t * 4 + i]);
                        unsigned u = __byte_perm(v[0], v[1], 0x5410);
                        unsigned z = __byte_perm(v[2], v[3], 0x5410);
                        upper[t] = __byte_perm(u, z, 0x7531) ^ 0x80808080u;
                        lower[t] = __byte_perm(u, z, 0x6420) ^ 0x80808080u;
                    }
                }
#pragma unroll
                for (int d = 0; d < 3; ++d) {
                    uint4 a = __ldg(&digits[j / 64].a[k][d][lane]);
                    dot8(a, upper[0], upper[1], high[d]);
                    dot8(a, lower[0], lower[1], low[d]);
                }
            }
        }
#pragma unroll
        for (int i = 0; i < 4; ++i) {
            x[i] += high[0][i] + (high[1][i] << 8) + (high[2][i] << 16);
            y[i] += low[0][i] + (low[1][i] << 8) + (low[2][i] << 16);
        }
#pragma unroll
        for (int i = 0; i < 2; ++i) {
            Cursor &u = cursors[i];
            while (W == 10 && u.next < c + 128) {
                unsigned val = w.cell[u.at] >> 15;
                bad |= val;
#pragma unroll
                for (int k = 0; k < 2; ++k) {
                    unsigned a = stream::steps[u.next][b + 8 * k];
                    x[2 * k + i] += a * ((val >> 8) - 128);
                    y[2 * k + i] += a * ((val & 255) - 128);
                }
                ++u.at;
                u.next = u.at < u.stop ? int(w.cell[u.at] & 32767) : INT_MAX;
            }
        }
    }
    if constexpr (S) {
        if (__syncthreads_or(bad >= 65536 || unsure)) {
            if (bad >= 65536)
                atomicMax(error, 3);
            if (unsure)
                atomicExch(retry, 1);
            return;
        }

        // Add sections in order. Translate each local prefix envelope
        // by the incoming sums, replaying if either bound might fail.
        __shared__ int a[3][4][S * 32];
#pragma unroll
        for (int i = 0; i < 4; i++) {
            a[0][i][threadIdx.x] = x[i];
            a[1][i][threadIdx.x] = y[i];
            a[2][i][threadIdx.x] = peak[i];
        }
        __syncthreads();
        for (int i = part; i < 4; i += S) {
            long long u = 0, v = 0;
            for (int t = lane; t < S * 32; t += 32) {
                long long room = INT_MAX - a[2][i][t];
                if (u > room || u < -room || v > room || v < -room) {
                    atomicExch(retry, 1);
                    return;
                }
                u += a[0][i][t];
                v += a[1][i][t];
            }
            g.lane[b + 8 * (i / 2)].upper[row + (i % 2)] = u;
            g.lane[b + 8 * (i / 2)].lower[row + (i % 2)] = v;
        }
        return;
    }
    if (bad >= 65536 || unsure) {
        if (bad >= 65536)
            atomicMax(error, 3);
        if (unsure)
            atomicExch(retry, 1);
        return;
    }
#pragma unroll
    for (int i = 0; i < 4; ++i) {
        g.lane[b + 8 * (i / 2)].upper[row + (i % 2)] = x[i];
        g.lane[b + 8 * (i / 2)].lower[row + (i % 2)] = y[i];
    }
}
#endif
} // namespace book
