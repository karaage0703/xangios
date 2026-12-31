// Only the anonymous copy is rearranged. Each CTA owns one 32x32
// tile. Read all 1024 values before writing the two ROM indices in
// transposed order, so a warp can fetch a column in contiguous words.
namespace stream {
__global__ static void transpose(View v, uint16_t *dst, int *error) {
    __shared__ unsigned tile[32][33];
    const unsigned base = blockIdx.y * 32 * v.cols + blockIdx.x * 32;
    const int x = threadIdx.x % 32, y = threadIdx.x / 32;
    if (__syncthreads_or(interrupted(0))) {
        atomicMax(error, 4);
        return;
    }
#pragma unroll
    for (int k = 0; k < 32; k += 4) {
        unsigned r = v.wt[base + (y + k) * v.cols + x];
        unsigned h = v.hi[r], l = v.lo[r];
        if ((h | l) > 255)
            atomicMax(error, 3);
        tile[y + k][x] = (h << 8) | l;
    }
    __syncthreads();
#pragma unroll
    for (int k = 0; k < 32; k += 4)
        dst[base + (y + k) * v.cols + x] = tile[x][y + k];
}
} // namespace stream
