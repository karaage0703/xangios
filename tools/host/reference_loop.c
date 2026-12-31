/* Development host only. transfer.c validates every XSQT row first. */
#include "../../adapters/arch/ports.h"

static unsigned half(const unsigned char *p) {
    return p[0] | ((unsigned)p[1] << 8);
}

int xos_run_checked(const unsigned char *p, xos_cell *cells) {
    unsigned n = half(p);
    for (unsigned pc = 0; pc < n;) {
        const unsigned char *ins = p + 4 + pc * 6;
        unsigned b = half(ins + 2);
        xos_cell v;
        if (__builtin_sub_overflow(cells[b], cells[half(ins)], &v))
            return -1;
        cells[b] = v;
        pc = v <= 0 ? half(ins + 4) : pc + 1;
    }
    return 0;
}
