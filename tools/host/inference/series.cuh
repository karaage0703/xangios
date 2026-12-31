// Conditional subtraction sequence in Code.multiply, restricted to the
// unsigned magnitudes consumed by the 29 repeated carry blocks. The
// intermediate limbs are private. Return only the final signed cell 9.
namespace series {
template <int shift> static __device__ __forceinline__ I limb(I a, I b, int &fault) {
    unsigned x = a < 0 ? 0u - unsigned(a) : unsigned(a);
    unsigned y = b < 0 ? 0u - unsigned(b) : unsigned(b);
    if ((x | y) >= (1u << 29)) {
        fault = 2;
        return 0;
    }
    // z' = (z << k) + x * chunk. Composing all 29 iterations
    // from a zero accumulator yields x*y. Partial values are
    // nonnegative, monotone and bounded by 2^58, so the final
    // rounded quotient also bounds every earlier high limb.
    unsigned long long z = (unsigned long long)x * y;
    unsigned long long q = (z + (1ull << (shift - 1))) >> shift;
    if (q > INT_MAX) {
        fault = 3;
        return 0;
    }
    return (a < 0) != (b < 0) ? -int(q) : int(q);
}
static __device__ __forceinline__ I bucket(I a, int &fault) {
    if (a == INT_MIN) {
        fault = 3;
        return 0;
    }
    unsigned x = a < 0 ? 0u - unsigned(a) : unsigned(a);
    int q = (x - unsigned(-64)) >> 7;
    return min(65536, max(0, 32768 - (a < 0 ? q : -q)));
}
} // namespace series
