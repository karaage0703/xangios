/* Optional control protocol over the existing 24-cell SUBLEQ interpreter.
 * The only program that selects an operation or a slot is slot zero. */
#include "table_internal.h"

typedef __UINTPTR_TYPE__ address;

static int separate(const void *a, size_type n, const void *b, size_type m) {
    address x = (address)a, y = (address)b;
    if (!x || !y || ((x | y) & 3) ||
        n > __UINTPTR_MAX__ - x || m > __UINTPTR_MAX__ - y)
        return 0;
    return x + n <= y || y + m <= x;
}

static int fits(size_type words) {
    return words >= 24 && words <= __INT32_MAX__ &&
           words <= __SIZE_MAX__ / sizeof(xos_cell);
}

/* No runtime library, including on RV32I. */
static void copy(xos_cell *out, const xos_cell *in, size_type n) {
    for (size_type i = 0; i < n; ++i)
        out[i] = in[i];
}

static int run(const byte *image, size_type size, xos_cell *work,
               size_type words, u32 fuel, const struct xos_stage *stages, size_type nstages,
               u32 *copies, u32 *remaining) {
    if (!fuel || !fits(words) ||
        !separate(image, size, work, words * sizeof(*work)))
        return XOS_TRANSFER_ARGUMENT;
    u32 count = validate(image, size);
    if (!count || ((stages || remaining) && count != 1))
        return XOS_TRANSFER_IMAGE;
    const byte *control = program(image, 0);
    xos_cell c[24];
    for (unsigned i = 0; i < 24; ++i)
        c[i] = 0;
    while (fuel--) {
        /* Preserve the continuation (3) and the twelve registers (12..23). */
        c[0] = 0;
        c[1] = -1;
        c[2] = 1;
        for (unsigned i = 4; i < 12; ++i)
            c[i] = 0;
        if (c[3] < 0 || xos_run_checked(control, c))
            return XOS_TRANSFER_CONTROL;
        size_type src = (u32)c[5], dst = (u32)c[6], n = (u32)c[7];
        switch (c[4]) {
        case -1:
            if (remaining)
                *remaining = fuel;
            return XOS_TRANSFER_OK;
        case -2:
            return XOS_TRANSFER_REJECT; /* Explicit rejection. Private work may hold diagnostics. */
        case -3:
            if (src >= words || dst >= 12)
                return XOS_TRANSFER_BOUNDS;
            c[12 + dst] = work[src];
            break;
        case -4:
            if (dst >= words)
                return XOS_TRANSFER_BOUNDS;
            work[dst] = c[8];
            break;
        case -5:
            for (unsigned i = 0; i < 24; ++i)
                work[i] = 0;
            work[1] = -1;
            work[2] = 1;
            break;
        case 0:
            if (n > words || src > words - n || dst > words - n)
                return XOS_TRANSFER_BOUNDS;
            if (copies) {
                if (n > *copies)
                    return XOS_TRANSFER_COPY_LIMIT;
                *copies -= n;
            }
            if (dst > src) {
                for (size_type i = n; i; --i)
                    work[dst + i - 1] = work[src + i - 1];
            } else if (src != dst) {
                copy(work + dst, work + src, n);
            }
            break;
        default:
            if (stages) {
                if (c[4] <= 0 || (u32)c[4] > nstages)
                    return XOS_TRANSFER_SLOT;
                const struct xos_stage *s = &stages[c[4] - 1];
                /* A leaf can only call raw slots within its own XSQT.
                 * Never inherit the root's stage bindings. */
                int status = run(s->image, s->size, work + s->start, s->words,
                                 s->fuel, 0, 0, copies, 0);
                if (copies && status == XOS_TRANSFER_LIMIT)
                    return -c[4];
                if (status)
                    return status;
                break;
            }
            if ((u32)c[4] >= count || xos_run_checked(program(image, (u32)c[4]), work))
                return XOS_TRANSFER_SLOT;
        }
    }
    return XOS_TRANSFER_LIMIT;
}

int xos_transfer_work(const byte *image, size_type size, xos_cell *work,
                      size_type words, u32 fuel) {
    return run(image, size, work, words, fuel, 0, 0, 0, 0);
}

static int chain(const byte *root, size_type size, xos_cell *work,
                 size_type words, u32 fuel, const struct xos_stage *stages, size_type count,
                 u32 *copies) {
    if (!fits(words) || !count || count > __SIZE_MAX__ / sizeof(*stages) ||
        (__UINTPTR_TYPE__)stages % _Alignof(struct xos_stage) ||
        !separate(stages, count * sizeof(*stages), work, words * sizeof(*work)))
        return XOS_TRANSFER_ARGUMENT;
    for (size_type i = 0; i < count; ++i) {
        const struct xos_stage *s = &stages[i];
        if (!s->fuel || !fits(s->words) || s->words > words || s->start > words - s->words ||
            !separate(s->image, s->size, work, words * sizeof(*work)))
            return XOS_TRANSFER_ARGUMENT;
    }
    return run(root, size, work, words, fuel, stages, count, copies, 0);
}

int xos_chain_work(const byte *root, size_type size, xos_cell *work,
                   size_type words, u32 fuel, const struct xos_stage *stages, size_type count) {
    return chain(root, size, work, words, fuel, stages, count, 0);
}

int xos_app_work(const byte *image, size_type size, xos_cell *work,
                 size_type words, u32 fuel, const struct xos_stage *stages, size_type count,
                 u32 copies) {
    if (!stages && !count)
        return run(image, size, work, words, fuel, 0, 0, &copies, 0);
    return chain(image, size, work, words, fuel, stages, count, &copies);
}

int xos_module_work(const byte *image, size_type size, xos_cell *work,
                    size_type words, u32 budget[2]) {
    if (!fits(words) ||
        !separate(budget, 2 * sizeof(u32), work, words * sizeof(*work)) ||
        !separate(budget, 2 * sizeof(u32), image, size))
        return XOS_TRANSFER_ARGUMENT;
    u32 transfers = budget[0], copies = budget[1];
    int status = run(image, size, work, words, transfers, 0, 0, &copies, &transfers);
    if (!status) {
        budget[0] = transfers;
        budget[1] = copies;
    }
    return status;
}

int xos_transfer(const byte *image, size_type size, xos_cell *ram,
                 xos_cell *scratch, size_type words, u32 fuel) {
    if (!fuel || !fits(words))
        return XOS_TRANSFER_ARGUMENT;
    size_type bytes = words * sizeof(*ram);
    if (!separate(ram, bytes, scratch, bytes) ||
        !separate(image, size, scratch, bytes) ||
        !separate(image, size, ram, bytes))
        return XOS_TRANSFER_ARGUMENT;
    copy(scratch, ram, words);
    int status = xos_transfer_work(image, size, scratch, words, fuel);
    if (status)
        return status;
    copy(ram, scratch, words);
    return XOS_TRANSFER_OK;
}
