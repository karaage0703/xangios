/* XSQT v1 for both CPU adapters. The image is immutable for the whole call. */
#include "table_internal.h"

extern const byte xos_table[], xos_end[];

int xos_run_table(const byte *image, size_type size, u32 id, xos_cell cells[24]) {
    if (id >= validate(image, size))
        return -1;
    return xos_run_checked(program(image, id), cells);
}

int xos_start(void) {
    size_type size = (__UINTPTR_TYPE__)xos_end - (__UINTPTR_TYPE__)xos_table;
    xos_cell cells[24];
    for (int i = 0; i < 24; ++i)
        cells[i] = 0;
    cells[0] = 3;
    cells[1] = 5;
    cells[2] = 1;
    if (xos_run_table(xos_table, size, 0, cells))
        return -1;
    return cells[0] == 4 && cells[1] == -1 && cells[2] == 0 ? 0 : -1;
}
