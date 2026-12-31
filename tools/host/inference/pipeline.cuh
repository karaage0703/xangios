// Included inside the matched two-block decoder. A chunk is allowed only
// when at least one scalar iteration will follow it. In the prefix the
// block counter stays positive and the return PC is unchanged. The final
// iteration still executes all pins and branches, including the loop exit.
// We can read ahead inside this pair: it has no writes outside its registers
// and the same lane owns each mutable row for the entire dispatch.
{
    constexpr int W = 8;
    const Port wt = *p0_0, high = *p0_1, low = *p0_2, a = *p1_0, b1 = *p1_1;
    if (x8 == *pc && x22 == 1 && x30 == 255 && x31 == 256 && x32 == 1 && x33 == -1 &&
        high.size >= 65536 && low.size >= 65536) {
        while (x7 > W && budget >= 2 * W + 2 && x24 >= 0 && (unsigned)x24 + W <= wt.size &&
               x25 >= INT_MIN + W * 256 && x26 >= INT_MIN + W * 256) {
            int code[W], s[W], t[W], lhs[W], rhs[W];
            bool bad = false;
#pragma unroll
            for (int j = 0; j < W; ++j)
                code[j] = wt.medium[x24 + j];
#pragma unroll
            for (int j = 0; j < W; ++j) {
                s[j] = high.rom[code[j]];
                t[j] = low.rom[code[j]];
            }
#pragma unroll
            for (int j = 0; j < W; ++j) {
                // A positive result at op 0 takes the rejecting path:
                // clearing the high cell, then subtracting 1 addresses -1.
                bad |= s[j] > 255;
                long long i = (long long)s[j] - 255 - (x25 - 256 * j);
                long long k = (long long)t[j] - (x26 - 256 * j);
                bad |= (unsigned long long)i >= a.size || (unsigned long long)k >= b1.size ||
                       s[j] < INT_MIN + 255;
                s[j] = (int)i;
                t[j] = (int)k;
            }
            if (bad)
                return 3;
#pragma unroll
            for (int j = 0; j < W; ++j) {
                lhs[j] = a.rom[s[j]];
                rhs[j] = b1.rom[t[j]];
            }
#pragma unroll
            for (int j = 0; j < W; ++j) {
                // Keep both chains of signed subtractions in program
                // order. Check intermediate overflow, even if it would
                // cancel before the last column.
                int v = (int)((unsigned)x5 - (unsigned)lhs[j]);
                int z = (int)((unsigned)x6 - (unsigned)rhs[j]);
                bad |= ((x5 ^ v) & (x5 ^ lhs[j])) < 0;
                bad |= ((x6 ^ z) & (x6 ^ rhs[j])) < 0;
                x5 = v;
                x6 = z;
            }
            if (bad)
                return 3;
            // Each iteration decrements 7, advances the three bounded
            // cursors and clears 23. 3,4,27,28,29 are overwritten at entry.
            x7 -= W;
            x24 += W;
            x25 -= 256 * W;
            x26 -= 256 * W;
            x23 = 0;
            budget -= 2 * W;
            if ((budget & 2047) < 2 * W && XOS_INTERRUPTED(0))
                return 4;
        }
    }
}
