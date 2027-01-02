#include "runner.h"
#include <string.h>
#include <errno.h>
#include <stdlib.h>

enum { MAILBOX = 576, RECORDS = 8192, MAX_RECORDS = 512, ASSET_WORDS = 5 };
xos_cell *ram;
int screen_w, screen_h;
uint32_t image_crc;
bool frame_changed;
uint16_t *layer_cache;
static xos_cell previous[MAX_RECORDS * 8];
static int previous_count = -1, previous_bg;
static const uint32_t *image, *offsets, *assets;
static uint32_t asset_count;
static image_read_t span;
static uint32_t *module_buffer;
static sound_clip_t clips[32];
static int clip_count;
static bool sound_active;

const sound_clip_t *sound_clip(int selector)
{
    return selector < 0 && selector >= -clip_count ? &clips[-selector - 1] : NULL;
}

static const uint32_t *asset(uint32_t id)
{
    return id && id <= asset_count ? assets + (id - 1) * ASSET_WORDS : NULL;
}

static bool glyph(uint32_t id)
{
    const uint32_t *g = asset(id);
    return g && g[0] && g[1] == 32 && !g[2] && g[3] == 16;
}

// The transfer driver checks instructions at dispatch.
bool load_index(const uint32_t *data, size_t prefix, size_t bytes, uint32_t width,
                uint32_t height, image_read_t read, uint32_t *module)
{
    clip_count = 0;
    if (!data || !ram || prefix < 28 || prefix > bytes || (prefix & 3) ||
        !read || !module || ((uintptr_t)data & 3) ||
        !((width == 1280 && height == 720) || (width == 720 && height == 1280)) ||
        memcmp(data, "XAR2", 4) || data[1] != bytes || data[2] != CELLS)
        return false;
    uint32_t count = data[3];
    if (!count || count > 1024 || count > prefix / 4 - 6) return false;
    screen_w = width;
    screen_h = height;
    span = read;
    module_buffer = module;
    image = data;
    offsets = image + 4;
    uint32_t first = offsets[0];
    if (first < prefix || first > bytes || (first & 3) || offsets[count] != bytes)
        return false;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t start = offsets[i], end = offsets[i + 1];
        if (end > bytes || (end & 3) || end < start || end - start < 24)
            return false;
        uint32_t header[6];
        const uint32_t *m = span(start, sizeof(header), header);
        if (!m || memcmp(m, "XSQT", 4) || m[1] != 1 || m[2] != 1 || m[3] != 20 ||
            !m[5] || m[5] > 65535 || m[4] != 4 + 6 * m[5] ||
            end - start != 20 + ((m[4] + 3) & ~3u))
            return false;
    }
    asset_count = offsets[count + 1];
    if (asset_count > (prefix / 4 - count - 6) / ASSET_WORDS) return false;
    assets = offsets + count + 2;
    uint32_t begin = (count + 6 + asset_count * ASSET_WORDS) * 4;
    // The UI annotations are only used by hosts that expose them. Still
    // validate their extent so no asset can alias the metadata or padding.
    if (prefix - begin < 4) return false;
    uint32_t length = image[begin / 4];
    uint32_t metadata = length & 0x7fffffff;
    if (!metadata || metadata > 256 * 1024) return false;
    begin += 4 + ((metadata + 3) & ~3u);
    if (begin > prefix) return false;
    uint32_t sounds = 0;
    if (length & 0x80000000u) {
        const uint8_t *raw = (const uint8_t *)image;
        for (uint32_t pad = (-metadata) & 3u; pad; pad--)
            if (raw[begin - pad]) return false;
        if (prefix - begin < 8 || memcmp(image + begin / 4, "SFX1", 4)) return false;
        sounds = image[begin / 4 + 1];
        if (!sounds || sounds > sizeof(clips) / sizeof(*clips)) return false;
        begin += 8;
        for (uint32_t i = 0; i < sounds; i++) {
            if (prefix - begin < 4) return false;
            uint32_t n = image[begin / 4];
            begin += 4;
            if (!n || n > 48000 || n > (prefix - begin) / 2) return false;
            clips[i] = (sound_clip_t){(const int16_t *)(image + begin / 4), (int)n};
            if ((n & 1) && image[begin / 4 + n / 2] >> 16) return false;
            begin += (n + 1) / 2 * 4;
        }
    }
    if (begin != prefix) return false;
    bool digits = false;
    for (uint32_t i = 1; i <= asset_count; i++) {
        const uint32_t *s = asset(i);
        uint32_t w = s[0], h = s[1], pos = s[4];
        if (!w && !h) continue;
        if (w > (unsigned)screen_w || !h || (w && h > (unsigned)screen_h) ||
            (pos & 3) || pos < begin || pos > first ||
            (w ? w * h : h) > (first - pos) / 4)
            return false;
        if (w) continue;
        for (uint32_t j = 0; j < h; j++) {
            uint32_t tmp;
            const uint32_t *value = span(pos + j * 4, 4, &tmp);
            if (!value) return false;
            int32_t token = *value;
            if (token >= -3 && token < 0) digits = true;
            else if (token <= 0 || !glyph(token)) return false;
        }
    }
    if (digits)
        for (unsigned i = 1; i <= 10; i++)
            if (!glyph(i)) return false;
    clip_count = sounds;
    sound_active = false;
    previous_count = -1;
    memset(ram, 0, CELLS * sizeof(*ram));
    return true;
}

uint32_t ram_hash(void)
{
    uint32_t hash = 2166136261u;
    for (int i = 0; i < CELLS; i++)
        for (int shift = 0; shift < 32; shift += 8)
            hash = (hash ^ (uint8_t)((uint32_t)ram[i] >> shift)) * 16777619u;
    return hash;
}

static bool execute(int kind)
{
    uint32_t instructions = kind ? 5000000 : 80000000;
    uint32_t transfers = 20000, copies = 40960000;
    unsigned id = 0;
    for (unsigned n = 0; n < 32; n++) {
        memset(ram + MAILBOX, 0, 4 * sizeof(*ram));
        if (id >= image[3]) {
            runner_error("invalid module=%u dispatch=%u", id, n + 1);
            return false;
        }
        const uint32_t *module = span(offsets[id], offsets[id + 1] - offsets[id], module_buffer);
        if (!module) {
            runner_error("module=%u read failed", id);
            return false;
        }
        uint32_t size = module[5], fuel = instructions / size;
        if (fuel > transfers)
            fuel = transfers;
        uint32_t budget[] = {fuel, copies};
        int status = fuel ? xos_module_work((const unsigned char *)module,
            offsets[id + 1] - offsets[id], ram, CELLS, budget) : XOS_TRANSFER_LIMIT;
        if (status) {
            runner_error("module=%u dispatch=%u status=%d size=%u fuel=%u remaining=%u/%u/%u",
                     id, n + 1, status, (unsigned)size, (unsigned)fuel,
                     (unsigned)instructions, (unsigned)transfers, (unsigned)copies);
            return false;
        }
        uint32_t used = fuel - budget[0];
        transfers -= used;
        instructions -= size * used;
        copies = budget[1];
        if (ram[MAILBOX + 1]) {
            runner_error("module=%u unsupported page op=%d", id, (int)ram[MAILBOX + 1]);
            return false;
        }
        id = ram[MAILBOX];
        if (!id) {
            memset(ram + MAILBOX, 0, 4 * sizeof(*ram));
            return true;
        }
    }
    runner_error("dispatch limit=32 next=%u", id);
    return false;
}

static inline uint16_t rgb565(uint32_t rgb)
{
    return ((rgb >> 8) & 0xf800) | ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 31);
}

static int clip(int64_t v, int limit)
{
    return v < 0 ? 0 : v > limit ? limit : (int)v;
}

static void fill(uint16_t *pixels, int64_t x, int64_t y, int w, int h, uint16_t color)
{
    int left = clip(x, screen_w), right = clip(x + w, screen_w);
    int top = clip(y, screen_h), bottom = clip(y + h, screen_h);
    if (left >= right) return;
    for (int row = top; row < bottom; row++) {
        uint16_t *dst = pixels + row * screen_w;
        for (int col = left; col < right; col++) dst[col] = color;
    }
}

static bool blit(uint16_t *pixels, const uint32_t *s, int64_t x, int64_t y,
                 int scale, bool tint, uint16_t color)
{
    x -= (int64_t)(int32_t)s[2] * scale / 100;
    y -= (int64_t)(int32_t)s[3] * scale / 100;
    int left = clip(x, screen_w), right = clip(x + s[0] * scale / 100, screen_w);
    int top = clip(y, screen_h), bottom = clip(y + s[1] * scale / 100, screen_h);
    if (left >= right || top >= bottom) return true;
    int dx = left - x, dy = top - y;
    // Reuse the horizontal sampling map across rows. Skip it for native size.
    uint16_t sample[1280];
    uint32_t scratch[1280];
    if (scale != 100)
        for (int i = 0; i < right - left; i++) sample[i] = (dx + i) * 100 / scale;
    for (int row = top; row < bottom; row++, dy++) {
        uint32_t at = s[4] + (dy * 100 / scale) * s[0] * 4;
        const uint32_t *line = span(at, s[0] * 4, scratch);
        if (!line) return false;
        uint16_t *dst = pixels + row * screen_w + left;
        for (int i = 0; i < right - left; i++) {
            uint32_t p = line[scale == 100 ? dx + i : sample[i]];
            if (p != UINT32_MAX) dst[i] = tint ? color : rgb565(p);
        }
    }
    return true;
}

// Same expansion for measurement (pixels == NULL) and painting.
static bool text_run(uint16_t *pixels, const uint32_t *s, const xos_cell *r, int64_t *position)
{
    int64_t x = *position;
    uint16_t color = rgb565(r[7]);
    for (uint32_t i = 0; i < s[1]; i++) {
        uint32_t tmp;
        const uint32_t *value = span(s[4] + i * 4, 4, &tmp);
        if (!value) return false;
        int32_t token = *value;
        uint32_t ids[10];
        int n = 0;
        if (token > 0) {
            ids[n++] = token;
        } else {
            int value = r[3 - token];
            if (value < 0) continue;
            do {
                ids[n++] = 1 + value % 10;
                value /= 10;
            } while (value);
        }
        while (n) {
            const uint32_t *g = asset(ids[--n]);
            if (pixels && !blit(pixels, g, x, r[2], 100, true, color)) return false;
            x += g[0];
        }
    }
    *position = x;
    return true;
}

// Bresenham minor-axis position after k major steps, including midpoint ties.
// Evaluating only visible slices avoids walking long off-screen segments.
static int64_t minor_at(int64_t start, int64_t delta, uint64_t k, uint64_t length)
{
    if (!length) return start;
    uint64_t distance = delta < 0 ? -delta : delta;
    int64_t step = (k * distance + length / 2) / length;
    return delta < 0 ? start - step : start + step;
}

static void line(uint16_t *pixels, int64_t x, int64_t y, int64_t end_x, int64_t end_y,
                 int width, uint16_t color)
{
    int64_t dx = end_x - x, dy = end_y - y;
    bool steep = (dy < 0 ? -dy : dy) > (dx < 0 ? -dx : dx);
    int64_t a = steep ? y : x, b = steep ? x : y;
    int64_t major = steep ? dy : dx, minor = steep ? dx : dy;
    int64_t length = major < 0 ? -major : major;
    int64_t lo = width / 2, hi = width - 1 - lo;
    int limit = steep ? screen_h : screen_w;
    int first = clip(a + (major < 0 ? major : 0) - lo, limit);
    int last = clip(a + (major > 0 ? major : 0) + hi + 1, limit);
    for (int i = first; i < last; i++) {
        // All squares covering this slice overlap or touch on the minor axis.
        int64_t from = major < 0 ? a - i - lo : i - a - hi;
        int64_t to = from + width - 1;
        int64_t p = minor_at(b, minor, from < 0 ? 0 : from, length);
        int64_t q = minor_at(b, minor, to > length ? length : to, length);
        int bound = steep ? screen_w : screen_h;
        int begin = clip((p < q ? p : q) - lo, bound);
        int end = clip((p > q ? p : q) + hi + 1, bound);
        for (int j = begin; j < end; j++)
            pixels[steep ? i * screen_w + j : j * screen_w + i] = color;
    }
}

static bool dispatch(input_t input)
{
    int sequence = ram[596];
    ram[24] = input.kind;
    ram[25] = input.x;
    ram[26] = input.y;
    ram[584] = input.kind == 4 ? input.sx : 0;
    ram[585] = input.kind == 4 ? input.sy : 0;
    if (!execute(input.kind)) return false;
    if ((unsigned)ram[30] > 1 || (unsigned)ram[27] > MAX_RECORDS) {
        runner_error("invalid frame timer=%d records=%d", (int)ram[30], (int)ram[27]);
        return false;
    }
    if (ram[588] <= 0) {
        if (sound_active) play_sound(0, 0, 0);
        sound_active = false;
    } else if (sequence != ram[596]) {
        int selector = ram[594];
        if (selector < 0 && !sound_clip(selector)) {
            runner_error("invalid sound selector=%d", selector);
            return false;
        }
        play_sound(selector, selector < 0 ? 0 : ram[595], ram[588]);
        sound_active = true;
    }
    return true;
}

bool run_event(input_t input, uint16_t *pixels)
{
    if (!pixels || (input.kind != 0 && input.kind != 1 && input.kind != 2 &&
                    input.kind != 4 && input.kind != 5 && input.kind != 7) ||
        (unsigned)input.x >= (unsigned)screen_w || (unsigned)input.y >= (unsigned)screen_h ||
        (unsigned)input.sx >= (unsigned)screen_w || (unsigned)input.sy >= (unsigned)screen_h)
        return false;
    if (!dispatch(input)) return false;
    int request = ram[586];
    if (request == 1 || request == 2) {
        ram[586] = 0;
        ram[587] = snapshot(image_crc, request == 1) ? request : -1;
        // Handoff requests belong to the live session, never to a saved game.
        if (ram[587] == 2) ram[590] = 0;
        // Compare audio counters only within a dispatch, never across a restore.
        if (!dispatch((input_t){.kind = 6})) return false;
        ram[586] = 0;
    }
    int kind = input.kind;
    // Skip the LCD copy when the guest only advanced its internal clock.
    size_t length = (size_t)ram[27] * 8 * sizeof(*ram);
    frame_changed = !kind || ram[27] != previous_count || ram[28] != previous_bg ||
                    memcmp(previous, ram + RECORDS, length) != 0;
    if (!frame_changed) return true;
    // Cache the early layers while only the overlay records change.
    const size_t bytes = screen_w * screen_h * sizeof(*pixels);
    const int layers = 3 * ram[27] / 4;
    bool reuse = layer_cache && kind && previous_count == ram[27] && previous_bg == ram[28] &&
                 memcmp(previous, ram + RECORDS, layers * 8 * sizeof(*ram)) == 0;
    // Do not publish a partial frame if reading a cold page fails.
    previous_count = -1;
    if (reuse) memcpy(pixels, layer_cache, bytes);
    else fill(pixels, 0, 0, screen_w, screen_h, rgb565(ram[28]));
    for (int i = reuse ? layers : 0; i < ram[27]; i++) {
        if (!reuse && layer_cache && i == layers) memcpy(layer_cache, pixels, bytes);
        const xos_cell *r = ram + RECORDS + i * 8;
        const uint32_t *s;
        switch (r[0]) {
        case 0:
            continue;
        case 1:
            fill(pixels, r[1], r[2], r[3], r[4], rgb565(r[5]));
            continue;
        case 2:
            if (!r[3]) continue;
            s = asset(r[3]);
            if (!s || !s[0] || r[4] < 1 || r[4] > 400) break;
            if (!blit(pixels, s, r[1], r[2], r[4], false, 0)) return false;
            continue;
        case 3:
            if (!r[3]) continue;
            s = asset(r[3]);
            if (!s || s[0] || !s[1]) break;
            int64_t x = 0;
            if (!text_run(NULL, s, r, &x)) return false;
            x = r[1] - x / 2;
            if (!text_run(pixels, s, r, &x)) return false;
            continue;
        case 4:
            if (r[5] <= 0) break;
            line(pixels, r[1], r[2], r[3], r[4], r[5], rgb565(r[6]));
            continue;
        }
        runner_error("invalid record index=%d op=%d a=%d", i, (int)r[0], (int)r[3]);
        return false;
    }
    previous_count = ram[27];
    previous_bg = ram[28];
    memcpy(previous, ram + RECORDS, length);
    return true;
}

bool replay_next(const char **cursor, input_t *input)
{
    const char *p = *cursor;
    int v[5] = {0};
    int fields = 3;
    for (int i = 0; i < fields; i++) {
        char *end;
        if (*p != '-' && (*p < '0' || *p > '9')) return false;
        errno = 0;
        long value = strtol(p, &end, 10);
        if (errno || end == p || value < INT32_MIN || value > INT32_MAX) return false;
        v[i] = value;
        p = end;
        if (!i && value == 4) fields = 5;
        if (i + 1 < fields && *p++ != ' ') return false;
    }
    if (*p == '\r') p++;
    if (*p && *p++ != '\n') return false;
    if (v[0] == 2) {
        if (v[1] || v[2]) return false;
    } else if (v[0] != 1 && v[0] != 4 && v[0] != 5) return false;
    for (int i = 1; i < fields; i += 2)
        if ((unsigned)v[i] >= (unsigned)screen_w || (unsigned)v[i + 1] >= (unsigned)screen_h) return false;
    *input = (input_t){v[0], v[1], v[2], v[3], v[4]};
    *cursor = p;
    return true;
}
