#include "digits.h"
// Each warp owns one row. Both prefix sums have to fit up through
// +/-128*x, including the last update of the negative accumulator.
namespace digits {
__global__ static void run(View v, int *error) {
    unsigned row = (blockIdx.x * blockDim.x + threadIdx.x) >> 5;
    if (row >= (unsigned)v.n)
        return;
    if (__any_sync(0xffffffff, interrupted(0))) {
        atomicMax(error, 4);
        return;
    }
    int x = v.input[row];
    // The lane for j emits ((j+1)*x, -j*x) at indices 127-j,
    // 128+j. Every intermediate magnitude is at most 128*abs(x).
    // Both final accumulator updates must fit, even the unused -128*x.
    if (x < -16777215 || x > 16777215) {
        atomicMax(error, 3);
        return;
    }
    I *dst = v.table + row * 256;
    int lane = threadIdx.x & 31;
    int a = x;
    int b = 0 - x;
    // Compute the first 32 pairs with a prefix scan over the two
    // subtraction chains. The last lane supplies the next group step.
#pragma unroll
    for (int k = 1; k < 32; k *= 2) {
        int u = __shfl_up_sync(0xffffffff, a, k);
        int w = __shfl_up_sync(0xffffffff, b, k);
        if (lane >= k) {
            a -= w;
            b -= u;
        }
    }
    const int down = __shfl_sync(0xffffffff, b, 31);
    const int up = __shfl_sync(0xffffffff, a, 31);
#pragma unroll
    for (int k = 0; k < 128; k += 32) {
        dst[127 - k - lane] = a;
        dst[128 + k + lane] = b - (0 - x);
        if (k != 96) {
            a -= down;
            b -= up;
        }
    }
}
} // namespace digits
