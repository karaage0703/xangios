// An exact alternative to a palette when each group of 256 ROM results
// lies on an integer grid of at most sixteen points. The portable XSI
// still uses the original two lookups and all sixteen bits of each word.
namespace book {
struct Grid {
    static constexpr size_t size = 256, words = 33;
    static bool matches(stream::View v) {
        for (int i = 0; i < 65536; ++i) {
            int q = int(int16_t(i)) + 128;
            if (v.hi[i] != (q >> 8) + 128 || v.lo[i] != (q & 255))
                return false;
        }
        return true;
    }
    // Keep adjacent words of each 8-row MMA tile together. Store
    // digit pairs four nibbles apart for parallel reconstruction.
#ifdef XOS_PROPOSALS
    static constexpr bool tiles = true;
#else
    static constexpr bool tiles = false;
#endif
    static __host__ __device__ constexpr int offset(int lane, int j) {
        if constexpr (tiles)
            return j / 8 * 256 + lane / 8 * 64 + (j % 8 / 2) * 16 + lane % 8 * 2 + j % 2;
        return j * 32 + lane;
    }
    static __host__ __device__ constexpr int digit_at(int k) {
        return tiles ? (k & 1) | ((k & 2) << 1) | ((k & 4) >> 1) : k;
    }
    static bool encode(const uint16_t *src, unsigned *dst, int lane = 0) {
        int lo = INT_MAX, hi = INT_MIN;
        for (unsigned j = 0; j < size; ++j) {
            int v = int16_t(src[j]);
            lo = std::min(lo, v);
            hi = std::max(hi, v);
        }
        // A word above this threshold would index digit 256 and fault.
        if (hi > 32639)
            return false;
        // GCD handles absent endpoints and missing intermediate values.
        int stride = hi - lo;
        for (unsigned j = 0; j < size && stride > 1; ++j) {
            int diff = (int16_t(src[j]) - lo) % stride;
            while (diff) {
                int next = stride % diff;
                stride = diff;
                diff = next;
            }
            if (hi - lo == 15 * stride)
                break;
            if (hi - lo > 15 * stride)
                return false;
        }
        if (!stride)
            stride = 1;
        const unsigned scale = (65536 + stride - 1) / stride;
        for (int j = 0; j < 32; ++j) {
            unsigned word = 0;
            for (int k = 0; k < 8; ++k) {
                unsigned diff = int16_t(src[8 * j + digit_at(k)]) - lo;
                unsigned digit = (diff * scale) >> 16;
                if (digit > 15 || digit * stride != diff)
                    return false;
                word |= digit << (4 * k);
            }
            dst[offset(lane, j)] = word;
        }
        dst[32 * 32 + lane] = (unsigned(lo) << 16) | unsigned(stride);
        return true;
    }
    static bool pack(stream::View v, unsigned *dest) {
        int bad = 0;
#pragma omp parallel for schedule(static) num_threads(6) reduction(| : bad)
        for (int r = 0; r < v.n; r += 32) {
            for (int j = 0; j < v.cols; j += 256) {
                auto out = dest + (size_t(r / 32) * v.cols + j) / size * words * 32;
                for (int l = 0; l < 32; ++l)
                    bad |= !encode(v.wt + size_t(r + l) * v.cols + j, out, l);
            }
        }
        return !bad;
    }
    template <int N>
    static __device__ __forceinline__ void decode(const unsigned *data, int row, int cols, int col,
                                                  unsigned *out) {
        const auto p = data + (size_t(row / 32) * cols + col) / size * words * 32;
        unsigned param = p[32 * 32 + row % 32];
        int stride = param & 65535, base = (int(param) >> 16) + 32896;
#pragma unroll
        for (int j = 0; j < N; j += 8) {
            unsigned word = p[offset(row % 32, (col % 256 + j) / 8)];
#pragma unroll
            for (int k = 0; k < 8; ++k)
                out[j + digit_at(k)] = base + stride * int((word >> (4 * k)) & 15);
        }
    }
};
} // namespace book
