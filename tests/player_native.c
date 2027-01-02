// SDK-free replay adapter for the native player.
#include "pages.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

static bool unpack(void *dst, size_t size, const void *src, size_t bytes)
{
    uLongf out = size, in = bytes;
    return uncompress2(dst, &out, src, &in) == Z_OK && out == size && in == bytes;
}

void runner_error(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    vfprintf(stderr, format, args);
    va_end(args);
    fputc('\n', stderr);
}

void play_sound(int hz, int ms, int volume)
{
    (void)hz;
    (void)ms;
    (void)volume;
}

bool snapshot(uint32_t crc, bool save)
{
    static xos_cell copy[CELLS];
    static uint32_t owner;
    static bool valid;
    if (save) {
        memcpy(copy, ram, sizeof(copy));
        owner = crc;
        valid = true;
    } else {
        if (!valid || owner != crc) return false;
        memcpy(ram, copy, sizeof(copy));
    }
    return true;
}

static void *read_file(const char *path, size_t *bytes)
{
    FILE *file = fopen(path, "rb");
    if (!file) return NULL;
    long length = fseek(file, 0, SEEK_END) ? -1 : ftell(file);
    char *data = NULL;
    if (length >= 0 && (unsigned long)length < SIZE_MAX && !fseek(file, 0, SEEK_SET)) {
        *bytes = length;
        data = malloc(*bytes + 1);
        if (data && fread(data, 1, *bytes, file) == *bytes)
            data[*bytes] = 0;
        else {
            free(data);
            data = NULL;
        }
    }
    fclose(file);
    return data;
}

static bool replay(const char *p, size_t bytes)
{
    const char *end = p + bytes;
    size_t count = 0;
    size_t length = screen_w * screen_h * sizeof(uint16_t);
    uint16_t *pixels = malloc(length);
    if (!pixels) return false;
    bool ok = run_event((input_t){0}, pixels);
    while (ok && p < end) {
        input_t input;
        count++;
        ok = replay_next(&p, &input) && run_event(input, pixels);
    }
    if (ok)
        printf("events=%zu ram=%08x rgb565=%08lx\n", count, (unsigned)ram_hash(),
               crc32(0, (const Bytef *)pixels, length));
    else
        runner_error("stopped at event %zu", count);
    free(pixels);
    return ok;
}

static uint32_t checksum(uint32_t crc, const uint8_t *p, size_t n)
{
    return crc32_z(crc, p, n);
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        runner_error("usage: %s APP.bin replay.txt", argv[0]);
        return 2;
    }
    size_t replay_bytes = 0;
    FILE *file = fopen(argv[1], "rb");
    long bytes = file && !fseek(file, 0, SEEK_END) ? ftell(file) : -1;
    package_t app = {.file = file, .bytes = bytes > 0 ? (size_t)bytes : 0};
    char *inputs = read_file(argv[2], &replay_bytes);
    size_t capacity = package_workspace(app);
    uint32_t *data = capacity ? malloc(capacity) : NULL;
    ram = malloc(CELLS * sizeof(*ram));
    int result = 1;
    if (!file || !inputs || !ram || (capacity && !data))
        runner_error("file read or allocation failed");
    else if (!capacity)
        runner_error("invalid app header, expected XAZ4");
    else if (!package_crc(app, data, checksum, &image_crc) ||
             !load_package(app, data, capacity, unpack))
        runner_error("invalid compressed stream or XAR2 image");
    else {
        if (replay(inputs, replay_bytes)) result = 0;
    }
    free(ram);
    free(data);
    free(inputs);
    if (file) fclose(file);
    return result;
}
