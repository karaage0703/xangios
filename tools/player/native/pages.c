#include "pages.h"
#include <string.h>

// One player, seekable storage. Only the directory, metadata and sound clips
// need stable addresses. Copy each selected XSQT into a separate aligned slot.
enum { PAGE = 65536, SLOTS = 128, MODULE = 20 + 4 + 65535 * 6 + 2 };
enum { PACKED = 65600 };
static package_t archive;
static uint32_t expanded;
static uint32_t *offsets;
static uint8_t *compressed;
static uint8_t *cache;
static inflate_stream_t inflate_page;
static unsigned slots, loads, clock_tick, last;
static struct { uint32_t id, age; } slot[SLOTS];

unsigned pages_loaded(void) { return loads; }
unsigned pages_capacity(void) { return slots; }

static bool fetch(package_t src, uint32_t at, void *dst, size_t bytes)
{
    if (at > src.bytes || bytes > src.bytes - at) return false;
    if (src.file)
        return !fseek(src.file, at, SEEK_SET) && fread(dst, 1, bytes, src.file) == bytes;
    memcpy(dst, (const uint8_t *)src.memory + at, bytes);
    return true;
}

bool package_crc(package_t src, void *scratch, package_crc_t update, uint32_t *crc)
{
    if (!scratch || !update || !crc || !package_workspace(src)) return false;
    if (src.file && fseek(src.file, 0, SEEK_SET)) return false;
    uint32_t value = 0;
    for (size_t at = 0; at < src.bytes; at += PAGE) {
        size_t n = src.bytes - at < PAGE ? src.bytes - at : PAGE;
        if (src.file && fread(scratch, 1, n, src.file) != n) return false;
        value = update(value, src.file ? scratch : (const uint8_t *)src.memory + at, n);
    }
    *crc = value;
    return true;
}

static const uint8_t *page(uint32_t id)
{
    // The common case is a row or a glyph on the previous page.
    if (slot[last].age && slot[last].id == id) return cache + last * PAGE;
    unsigned n = 0;
    for (unsigned i = 0; i < slots; i++) {
        if (slot[i].age && slot[i].id == id) {
            last = i;
            slot[i].age = ++clock_tick;
            return cache + i * PAGE;
        }
        if (slot[i].age < slot[n].age) n = i;
    }
    uint8_t *out = cache + n * PAGE;
    uint32_t left = expanded - id * PAGE;
    slot[n].age = 0;
    size_t bytes = offsets[id + 1] - offsets[id];
    if (!fetch(archive, offsets[id], compressed, bytes) ||
        !inflate_page(out, left < PAGE ? left : PAGE, compressed, bytes)) return NULL;
    loads++;
    last = n;
    slot[n].id = id;
    slot[n].age = ++clock_tick;
    return out;
}

// Return a borrowed slice when possible. A row or module crossing a page
// boundary uses the caller's scratch. No borrowed slice survives another read.
static const uint32_t *read_span(uint32_t at, uint32_t bytes, uint32_t *scratch)
{
    if (at >= expanded || !bytes || bytes > expanded - at) return NULL;
    uint8_t *out = (uint8_t *)scratch;
    while (bytes) {
        const uint8_t *src = page(at / PAGE);
        if (!src) return NULL;
        uint32_t offset = at % PAGE, chunk = PAGE - offset;
        if (chunk >= bytes && out == (uint8_t *)scratch)
            return (const uint32_t *)(src + offset);
        if (chunk > bytes) chunk = bytes;
        memcpy(out, src + offset, chunk);
        at += chunk;
        out += chunk;
        bytes -= chunk;
    }
    return scratch;
}

static size_t layout(package_t src, uint32_t header[5])
{
    if (!!src.memory == !!src.file || src.bytes < 28 || src.bytes > 65560u + 16384u * PACKED ||
        !fetch(src, 0, header, 20) || memcmp(header, "XAZ4", 4))
        return 0;
    uint32_t size = header[1], w = header[2], h = header[3], prefix = header[4];
    if (size < 28 || (size & 3) || size > (1u << 30) ||
        !((w == 1280 && h == 720) || (w == 720 && h == 1280)) ||
        prefix < 28 || (prefix & 3) || prefix > size || prefix > 5 * 1024 * 1024)
        return 0;
    uint32_t count = (size + PAGE - 1) / PAGE;
    uint32_t index = 4 * (count + 1), first, end;
    if (src.bytes <= 20 + index || src.bytes > 20 + index + count * PACKED ||
        !fetch(src, 20, &first, 4) || first != 20 + index ||
        !fetch(src, 20 + index - 4, &end, 4) || end != src.bytes) return 0;
    return index + PACKED + prefix + MODULE + (count < SLOTS ? count : SLOTS) * PAGE;
}

size_t package_workspace(package_t src)
{
    uint32_t header[5];
    return layout(src, header);
}

bool load_package(package_t src, void *arena, size_t capacity, inflate_stream_t unpack)
{
    uint32_t header[5];
    size_t required = layout(src, header);
    if (!required || !arena || ((uintptr_t)arena & 3) || !unpack || capacity < required)
        return false;
    uint32_t count = (header[1] + PAGE - 1) / PAGE;
    uint32_t index = 4 * (count + 1);
    offsets = arena;
    if (!fetch(src, 20, offsets, index) || offsets[0] != 20 + index ||
        offsets[count] != src.bytes) return false;
    for (uint32_t i = 0; i < count; i++)
        if (offsets[i+1] <= offsets[i] || offsets[i+1] - offsets[i] > PACKED) return false;
    compressed = (uint8_t *)arena + index;
    uint32_t *data = (uint32_t *)(compressed + PACKED);
    uint32_t prefix = header[4];
    last = loads = clock_tick = 0;
    archive = src;
    expanded = header[1];
    inflate_page = unpack;
    memset(slot, 0, sizeof(slot));
    uint32_t *module = data + prefix / 4;
    cache = (uint8_t *)module + MODULE;
    slots = count < SLOTS ? count : SLOTS;
    const uint32_t *p = read_span(0, prefix, data);
    if (!p) return false;
    if (p != data) memcpy(data, p, prefix);
    return load_index(data, prefix, expanded, header[2], header[3], read_span, module);
}
