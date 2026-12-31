// Host-only Muse Q4_K conversion. One block produces 256 little-endian words.
#include <math.h>
#include <stdint.h>
#include <string.h>

#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "requires a little-endian build host"
#endif

int project(const uint8_t *src, uint16_t *out, int blocks, int scale) {
    int failed = 0;
#pragma omp parallel for reduction(| : failed) num_threads(4)
    for (int n = 0; n < blocks; ++n) {
        const uint8_t *r = src + n * 144;
        _Float16 f[2];
        memcpy(f, r, 4);
        float delta = f[0], offset = f[1];
        if (!(delta >= 0 && delta < 16 && offset >= 0 && offset < 16)) {
            failed = 1;
            continue;
        }
        const uint8_t *s = r + 4;
        for (int group = 0; group < 8; ++group) {
            int g = group % 4;
            int p = group < 4 ? s[g] & 63 : ((s[g] >> 6) << 4) | (s[8 + g] & 15);
            int q = group < 4 ? s[g + 4] & 63 : ((s[g + 4] >> 6) << 4) | (s[8 + g] >> 4);
            float step = delta * p, neg = offset * q;
            // Round the slope once, then compensate at the midpoint of [0,15].
            int a = lrintf(step * scale);
            int b = lrintf(neg * scale + (a - step * scale) * 7.5f);
            for (int j = 0; j < 32; ++j) {
                int k = (r[16 + group / 2 * 32 + j] >> (group % 2 * 4)) & 15;
                int index = n * 256 + group * 32 + j;
                if (scale) {
                    int w = a * k - b;
                    // After biasing by 128 the high digit must still fit a byte.
                    if (w < -32768 || w >= 32640)
                        failed = 1;
                    out[index] = (uint16_t)w;
                } else {
                    float value = step * k - neg;
                    uint32_t bits;
                    memcpy(&bits, &value, 4);
                    uint16_t bf = (bits + 32767 + ((bits >> 16) & 1)) >> 16;
                    if ((bf & 0x7fff) >= 0x4180) // outside the BF16 gain table
                        failed = 1;
                    out[index] = bf;
                }
            }
        }
    }
    return failed;
}
