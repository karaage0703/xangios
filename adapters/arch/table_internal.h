#ifndef XANGIOS_TABLE_INTERNAL_H
#define XANGIOS_TABLE_INTERNAL_H

#include "ports.h"

typedef unsigned char byte;
typedef __UINT32_TYPE__ u32;
typedef __SIZE_TYPE__ size_type;

/* Internal entry point. Only call after validating the entire image. */
extern int xos_run_checked(const byte *program, xos_cell *cells);

static u32 half(const byte *p) {
    return p[0] | ((u32)p[1] << 8);
}

static u32 word(const byte *p) {
    return half(p) | (half(p + 2) << 16);
}

/* Returns zero on failure, otherwise the number of programs. Checking even
 * instructions skipped by forward branches keeps the loader and model alike. */
static u32 validate(const byte *image, size_type size) {
    __UINTPTR_TYPE__ base = (__UINTPTR_TYPE__)image;
    if (!base || (base & 3) || size < 12 || size > __UINT32_MAX__ ||
        size > __UINTPTR_MAX__ - base)
        return 0;
    if (image[0] != 'X' || image[1] != 'S' || image[2] != 'Q' || image[3] != 'T' ||
        word(image + 4) != 1)
        return 0;
    u32 count = word(image + 8);
    if (count == 0 || count > (size - 12) / 8)
        return 0;
    u32 offset = 12 + 8 * count;
    for (u32 id = 0; id < count; ++id) {
        const byte *entry = image + 12 + id * 8;
        u32 bytes = word(entry + 4);
        if (word(entry) != offset || bytes < 4 || bytes > size - offset)
            return 0;
        const byte *body = image + offset;
        u32 n = word(body);
        if (n == 0 || n > 65535)
            return 0;
        const byte *op = body + 4;
        u32 remaining = bytes - 4;
        for (u32 pc = 0; pc < n; ++pc, op += 6, remaining -= 6) {
            if (remaining < 6)
                return 0;
            u32 dest = half(op + 4);
            if (half(op) >= 24 || half(op + 2) >= 24 || dest <= pc || dest > n)
                return 0;
        }
        if (remaining)
            return 0;
        offset += bytes;
        while (offset & 3) {
            if (offset >= size || image[offset] != 0)
                return 0;
            ++offset;
        }
    }
    return offset == size ? count : 0;
}

static const byte *program(const byte *image, u32 id) {
    return image + word(image + 12 + id * 8);
}

#endif
