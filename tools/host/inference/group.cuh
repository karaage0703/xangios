// Complete copies of the checked pair stream share the same
// immutable weights. The digit tables and both output intervals stay private.
// If even one table is not affine, replay each original stream unchanged.
namespace stream {
constexpr int limit = 20480, chunk = 128;
#ifdef XOS_COMPACT
constexpr int batch = 16;
#else
constexpr int batch = 8;
#endif
static __device__ __align__(16) int steps[limit][batch], bound[limit / chunk][batch], invalid;
// Single-position projections consume one scalar per column. Keep these
// contiguous so each warp can fetch four neighboring steps in one load.
// A producer writes both layouts before the consumer kernel is launched.
static __device__ __align__(16) int single[limit];
struct Group {
    View lane[batch];
};
static __global__ void reset() {
    for (int j = 0; j < batch; j++)
        bound[threadIdx.x][j] = 0;
    if (!threadIdx.x)
        invalid = 0;
}
static __global__ void certify(Group v) {
    int i = (blockIdx.x * blockDim.x + threadIdx.x) >> 5, b = blockIdx.y;
    int lane = threadIdx.x & 31;
    const I *src = v.lane[b].table + 256 * i;
    int step = src[127];
    if (step < -16777215 || step > 16777215) {
        if (!lane)
            atomicExch(&invalid, 1);
        return;
    }
    if (!lane) {
        steps[i][b] = step;
        if (!b)
            single[i] = step;
        atomicAdd(&bound[i / chunk][b], abs(step));
    }
    int fail = 0;
#pragma unroll
    for (int j = 0; j < 256; j += 32)
        fail |= src[j + lane] ^ ((128 - j - lane) * step);
    if (__any_sync(0xffffffff, fail != 0) && !lane)
        atomicExch(&invalid, 1);
}
template <int B, int W, bool tiled> static __global__ void scans(Group g, int *error, int *retry) {
    if (invalid) {
        if (!blockIdx.x && !threadIdx.x && !blockIdx.y)
            *retry = 1;
        return;
    }
    View v = g.lane[0];
    int row = blockIdx.x * blockDim.x + threadIdx.x;
    if (row >= v.n)
        return;
    int pos = blockIdx.y * B;
    unsigned x[B] = {}, y[B] = {};
    const uint16_t *p = v.wt + (tiled ? (row & ~31) : row) * v.cols;
    bool bad = false, unsure = false;
    // The distance to either signed limit must cover every subtraction
    // in the next 128 columns, including intermediate values that cancel.
    for (int col = 0; col < v.cols; col += chunk) {
        if (interrupted(col)) {
            atomicMax(error, 4);
            return;
        }
#pragma unroll
        for (int b = 0; b < B; b++) {
            unsigned amount = bound[col / chunk][pos + b], left = x[b] ^ 0x80000000u,
                     right = y[b] ^ 0x80000000u;
            unsure |=
                amount > 16777215 || min(min(left, ~left), min(right, ~right)) < 128u * amount;
        }
#pragma unroll 1
        for (int c = col; c < col + chunk; c += W) {
            unsigned data[W];
#pragma unroll
            for (int j = 0; j < W; j++) {
                int i = c + j;
                data[j] = tiled ? p[(i & 31) * v.cols + (i & ~31) + (row & 31)] : p[i];
            }
#pragma unroll
            for (int j = 0; j < W; j++) {
                unsigned h = tiled ? data[j] >> 8 : v.hi[data[j]],
                         l = tiled ? data[j] & 255 : v.lo[data[j]];
                if (!tiled)
                    bad |= (h | l) > 255;
#pragma unroll
                for (int b = 0; b < B; b++) {
                    // Load a previously certified table cell by its compressed
                    // representation. Both accumulator instructions remain ordered.
                    unsigned step = steps[c + j][pos + b];
                    x[b] -= (128u - h) * step;
                    y[b] -= (128u - l) * step;
                }
            }
        }
    }
    if (bad) {
        atomicMax(error, 3);
        return;
    }
    if (unsure) {
        atomicExch(retry, 1);
        return;
    }
#pragma unroll
    for (int b = 0; b < B; b++) {
        g.lane[pos + b].upper[row] = x[b];
        g.lane[pos + b].lower[row] = y[b];
    }
}
} // namespace stream

namespace stream {
static bool sequence(const Machine *m, I entry, unsigned width, Group *out, bool compact = false) {
    if (entry < 0 || entry > INT32_MAX - 24 * batch || (uint64_t)entry + 24 * batch > m->count)
        return false;
    Machine shadow = *m;
    shadow.watchdog /= batch;
    auto &v = out->lane[0];
    const Block *first = m->blocks + entry;
    for (int i = 0; i < batch; i++) {
        I pc = entry + 24 * i;
        const Block *here = m->blocks + pc;
        auto &q = out->lane[i];
        if (!piece(&shadow, pc, width, &q, i + 1 < batch ? pc + 24 : HALT, compact))
            return false;
        if (q.n != v.n || q.cols != v.cols || q.n % 32 || q.cols > limit || q.n / 32 > 65535 ||
            here[14].in[0].port != first[14].in[0].port ||
            here[13].in[0].port != first[13].in[0].port || q.hi != v.hi || q.lo != v.lo ||
            q.upper - v.upper != i * v.n || q.lower - v.lower != i * v.n ||
            q.table - v.table != i * v.cols * (compact ? 1 : 256))
            return false;
    }
    const auto &last = out->lane[batch - 1];
    return last.upper + v.n <= v.lower && last.lower + v.n <= v.table;
}
} // namespace stream
