// The row decoder has proved disjoint ownership, in-bounds cursors,
// literal branches and enough fuel for every lane. Intermediate tile
// outputs are read only by the producing row. Retain them in registers.
// Check every signed subtraction in order, including intermediate sums.
namespace stream {
template <bool tiled = false> __global__ static void run(View v, int *error) {
    const int row = blockIdx.x * blockDim.x + threadIdx.x;
    if (row >= v.n)
        return;
    constexpr int W = 32;
    const uint16_t *p = v.wt + (tiled ? (row & ~31) : row) * v.cols;
    int x = 0, y = 0;
    bool bad = false;
    for (int col = 0; col < v.cols; col += W) {
        if (interrupted(col)) {
            atomicMax(error, 4);
            return;
        }
        int a[W], b[W], h[W], l[W], r[W];
#pragma unroll
        for (int j = 0; j < W; j++)
            r[j] = tiled ? p[j * v.cols + col + (row & 31)] : p[col + j];
#pragma unroll
        for (int j = 0; j < W; j++) {
            h[j] = tiled ? r[j] >> 8 : v.hi[r[j]];
            l[j] = tiled ? r[j] & 255 : v.lo[r[j]];
        }
#pragma unroll
        for (int j = 0; j < W; j++) {
            bad |= (unsigned)(h[j] | l[j]) > 255;
            a[j] = v.table[(col + j) * 256 + (h[j] & 255)];
            b[j] = v.table[(col + j) * 256 + (l[j] & 255)];
        }
#pragma unroll
        for (int j = 0; j < W; j++) {
            int q = (int)((unsigned)x - (unsigned)a[j]);
            int t = (int)((unsigned)y - (unsigned)b[j]);
            bad |= ((x ^ q) & (x ^ a[j])) < 0 || ((y ^ t) & (y ^ b[j])) < 0;
            x = q;
            y = t;
        }
    }
    if (bad) {
        atomicMax(error, 3);
        return;
    }
    v.upper[row] = x;
    v.lower[row] = y;
}
} // namespace stream
