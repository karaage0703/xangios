#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include "catalog.h"

static xos_cell cells[CELLS];
static uint32_t arena[14 * 1024 * 1024 / 4];
static uint16_t pixels[720 * 1280];

void runner_error(const char *format, ...) { (void)format; }
bool snapshot(uint32_t crc, bool save) { (void)crc; (void)save; return false; }
void play_sound(int a, int b, int c) { (void)a; (void)b; (void)c; }

static bool inflate_exact(void *out, size_t n, const void *in, size_t bytes)
{
    uLongf actual = n, input = bytes;
    return uncompress2(out, &actual, in, &input) == Z_OK && actual == n && input == bytes;
}

static bool draw(int i)
{
    cells[27] = 1;
    cells[8192] = 2;
    cells[8195] = i + 1;
    cells[8196] = 100;
    return run_event((input_t){.kind=2}, pixels);
}

static uint32_t checksum(uint32_t value, const uint8_t *p, size_t bytes)
{
    return crc32_z(value, p, bytes);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    catalog_t first, next;
    assert(catalog_page(argv[1], 0, &first) && first.count == ROWS && first.more);
    assert(catalog_page(argv[1], ROWS, &next) && next.count == 2 && !next.more);
    for (unsigned i = 0; i < next.count; i++)
        for (unsigned j = 0; j < first.count; j++)
            assert(strcmp(next.names[i], first.names[j]));
    assert(!catalog_open(argv[1], "../apps/large.bin").file);
    assert(!catalog_open(argv[1], "one.bin").file);
    package_t card = catalog_open(argv[1], "large.bin");
    FILE *f = card.file;
    assert(f && fseek(f, 0, SEEK_END) == 0);
    long n = ftell(f);
    assert(n > 0xf00000);
    rewind(f);
    uint32_t *file = malloc(n);
    assert(file && fread(file, 1, n, f) == (size_t)n);
    package_t src = {.memory=file, .bytes=n}, short_file = {.memory=file, .bytes=n-1};
    ram = cells;
    size_t capacity = package_workspace(src);
    assert(capacity == file[4] + 393236 + 128 * 65536 + 65540 + 65600);
    assert(capacity <= sizeof arena);
    assert(!package_workspace((package_t){0}));
    assert(!package_workspace(short_file));
    assert(!load_package(short_file, arena, capacity, inflate_exact));
    assert(!load_package(src, arena, capacity - 1, inflate_exact));
    for (unsigned i = 1; i <= 6; ++i) {
        uint32_t old = file[i];
        file[i] = i == 4 ? old - 4 : UINT32_MAX;
        assert(!load_package(src, arena, capacity, inflate_exact));
        file[i] = old;
    }
    // Corrupt a cold bitmap page. Only drawing that texture should fail.
    unsigned char *bad = (unsigned char *)file + file[5 + 9];
    *bad ^= 1;
    assert(load_package(src, arena, capacity, inflate_exact));
    assert(run_event((input_t){0}, pixels));
    assert(!draw(0));
    assert(!draw(0));
    *bad ^= 1;
    src = card;
    uint32_t crc;
    assert(package_crc(src, arena, checksum, &crc));
    assert(crc == crc32_z(0, (const Bytef *)file, n));
    FILE *short_read = tmpfile();
    assert(short_read && fwrite(file, 1, file[5], short_read) == file[5]);
    package_t missing = {.file=short_read, .bytes=n};
    assert(!package_crc(missing, arena, checksum, &crc));
    assert(!load_package(missing, arena, capacity, inflate_exact));
    fclose(short_read);
    cells[590] = 1;
    assert(package_workspace(src) == capacity);
    assert(load_package(src, arena, capacity, inflate_exact));
    assert(!cells[590] && run_event((input_t){0}, pixels) && pages_loaded() == 2);
    for (unsigned i = 0; i < 1023; ++i) {
        assert(draw(i));
        for (unsigned y = 0; y < 512; ++y) {
            for (unsigned x = 0; x < 512; ++x) {
                unsigned page = (65532 + i * 1048576 + 4 * (y * 512 + x)) / 65536;
                unsigned c = page << 10;
                unsigned rgb = ((c >> 8) & 0xf800) | ((c >> 5) & 0x7e0) | ((c >> 3) & 31);
                assert(pixels[y * 1280 + x] == rgb);
            }
        }
    }
    assert(pages_capacity() == 128 && pages_loaded() > 16368);
    printf("validated %u pixels, %u inflations, %u slots\n",
           1023 * 512 * 512, pages_loaded(), pages_capacity());
    fclose(f);
    free(file);
}
