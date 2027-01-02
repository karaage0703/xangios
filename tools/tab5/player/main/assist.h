#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

// XO1 takes a basename, never a path or an extension.
static inline bool app_name(const char *name)
{
    size_t n = strlen(name);
    return n && n <= 32 && *name != '-' && *name != '_' &&
           strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") == n;
}

static inline bool fields(const char *p, unsigned *v, unsigned count)
{
    for (unsigned i = 0; i < count; i++) {
        unsigned n = 0;
        if (*p < '0' || *p > '9') return false;
        while (*p >= '0' && *p <= '9') {
            unsigned d = *p++ - '0';
            if (n > (UINT32_MAX - d) / 10) return false;
            n = n * 10 + d;
        }
        if (*p++ != (i + 1 == count ? 0 : ' ')) return false;
        v[i] = n;
    }
    return true;
}

static inline bool valid_action(const unsigned *v, unsigned w, unsigned h)
{
    if (v[0] == 1 || v[0] == 4 || v[0] == 5)
        return v[1] < w && v[2] < h && v[3] < w && v[4] < h &&
               (v[0] == 4 || (!v[3] && !v[4]));
    return !v[1] && !v[2] && !v[3] && !v[4];
}

static inline bool pc_command(const char *p, uint32_t crc, unsigned w, unsigned h, unsigned v[5])
{
    if (strncmp(p, "@PC1 ", 5)) return false;
    p += 5;
    for (int i = 7; i >= 0; i--)
        if (*p++ != "0123456789abcdef"[(crc >> (4 * i)) & 15]) return false;
    return *p++ == ' ' && fields(p, v, 5) && valid_action(v, w, h) &&
           (v[0] == 1 || v[0] == 3 || v[0] == 4 || v[0] == 5 || v[0] == 8 || v[0] == 9);
}
