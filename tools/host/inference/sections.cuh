// For a narrow batch of rows, use eight warps per group of 32 rows.
// Each warp replays a contiguous section of the same two SUBLEQ scans.
// Even the widest accepted table has fewer than 2^23 columns. Its local
// sums and prefix extrema fit in 64 bits for every possible 32-bit cell.
namespace stream {
struct Sections {
    static constexpr int parts = 8;
    long long sum[6][32 * parts];

    template <bool tiled>
    __device__ bool scan(View v, int row, int tid, int *error) {
        const int section = tid / 32, lane = tid % 32;
        // decode requires cols to be a multiple of 512.
        const int first = v.cols / parts * section, last = first + v.cols / parts;
        const uint16_t *p = v.wt + (tiled ? (row & ~31) : row) * v.cols;
        long long x = 0, y = 0, xmin = 0, xmax = 0, ymin = 0, ymax = 0;
        bool bad = false;
        constexpr int W = 16;
        for (int col = first; col < last; col += W) {
            if (interrupted(col - first)) {
                atomicMax(error, 4);
                return false;
            }
            unsigned data[W];
            int hi[W], lo[W], a[W], b[W];
#pragma unroll
            for (int j = 0; j < W; ++j) {
                int i = col + j;
                data[j] = tiled ? p[(i & 31) * v.cols + (i & ~31) + lane] : p[i];
            }
#pragma unroll
            for (int j = 0; j < W; ++j) {
                hi[j] = tiled ? data[j] >> 8 : v.hi[data[j]];
                lo[j] = tiled ? data[j] & 255 : v.lo[data[j]];
            }
#pragma unroll
            for (int j = 0; j < W; ++j) {
                bad |= (unsigned)(hi[j] | lo[j]) > 255;
                a[j] = v.table[(col + j) * 256 + (hi[j] & 255)];
                b[j] = v.table[(col + j) * 256 + (lo[j] & 255)];
            }
#pragma unroll
            for (int j = 0; j < W; ++j) {
                x -= a[j];
                y -= b[j];
                xmin = x < xmin ? x : xmin;
                xmax = x > xmax ? x : xmax;
                ymin = y < ymin ? y : ymin;
                ymax = y > ymax ? y : ymax;
            }
        }
        if (bad) {
            atomicMax(error, 3);
            return false;
        }
        sum[0][tid] = x;
        sum[1][tid] = y;
        sum[2][tid] = xmin;
        sum[3][tid] = xmax;
        sum[4][tid] = ymin;
        sum[5][tid] = ymax;
        return true;
    }

    __device__ void finish(View v, int row, int lane, int *error) const {
        long long x = 0, y = 0;
        for (int k = 0; k < parts; ++k) {
            int i = k * 32 + lane;
            // The incoming values shift every prefix by the same amount.
            // A transient overflow must trap even when the final sum fits.
            if (x + sum[2][i] < INT_MIN || x + sum[3][i] > INT_MAX ||
                y + sum[4][i] < INT_MIN || y + sum[5][i] > INT_MAX) {
                atomicMax(error, 3);
                return;
            }
            x += sum[0][i];
            y += sum[1][i];
        }
        v.upper[row] = (int)x;
        v.lower[row] = (int)y;
    }
};

#ifdef __CUDACC__
template <bool tiled> static __global__ void sections(View v, int *error) {
    __shared__ Sections partial;
    int tid = threadIdx.x, row = blockIdx.x * 32 + (tid & 31);
    bool ok = partial.scan<tiled>(v, row, tid, error);
    if (__syncthreads_or(!ok))
        return;
    if (tid < 32)
        partial.finish(v, row, tid, error);
}
#endif
} // namespace stream
