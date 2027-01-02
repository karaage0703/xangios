#include "link.h"
#include "assist.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
#include "driver/usb_serial_jtag.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "miniz.h"

enum { WORDS = CELLS, BYTES = WORDS * sizeof(xos_cell), CAP = BYTES + 1024 };
static bool installed, pending, accepted;
static unsigned session, turn;
static bool screen_only;
static link_status_t status;
link_status_t link_status(void) { return status; }
static atomic_bool active;
static int64_t deadline;
static atomic_uint presses;
static unsigned owner;
static char line[96];
static size_t used;

// Invalidate both in-flight replies and direct commands on finger down.
static atomic_bool down;
void link_press(void) { down = true; atomic_fetch_add(&presses, 1); }
void link_release(void) { atomic_fetch_add(&presses, 1); down = false; }

void link_reset_input(void)
{
    used = 0;
    owner = atomic_load(&presses);
    if (!installed) return;
    char data[256];
    // Bound the drain even if the sender never stops.
    for (int left = 32768; left > 0;) {
        int n = usb_serial_jtag_read_bytes(data, sizeof data, 0);
        if (n <= 0) break;
        left -= n;
    }
}

static bool complete(unsigned char c)
{
    if (c == '\n') {
        bool valid = used < sizeof line;
        if (valid) line[used] = 0;
        used = 0;
        return valid;
    }
    if (c < 32 || c > 126) used = sizeof line;
    else if (used < sizeof line) line[used++] = c;
    return false;
}

void link_menu(void)
{
    if (!link_install()) return;
    link_reset_input();
    usb_serial_jtag_write_bytes("@MENU1\n", 7, pdMS_TO_TICKS(80));
}

bool link_open(char *name)
{
    unsigned char c;
    if (!installed) return false;
    if (!usb_serial_jtag_is_connected()) { link_reset_input(); return false; }
    for (int i = 0; i < 96 && usb_serial_jtag_read_bytes(&c, 1, 0) == 1; i++) {
        if (!complete(c)) continue;
        if (!strcmp(line, "PING")) usb_serial_jtag_write_bytes("@MENU1\n", 7, pdMS_TO_TICKS(80));
        if (!strncmp(line, "XO1 ", 4) &&
            (app_name(line + 4) || !strcmp(line + 4, "-"))) {
            strcpy(name, line + 4);
            return true;
        }
    }
    return false;
}

bool link_active(void) { return active; }

static bool send_bytes(const void *data, size_t len)
{
    const unsigned char *src = data;
    while (len) {
        size_t chunk = len > 512 ? 512 : len;
        if (owner != atomic_load(&presses) ||
            usb_serial_jtag_write_bytes(src, chunk, pdMS_TO_TICKS(80)) != (int)chunk) return false;
        src += chunk;
        len -= chunk;
    }
    return true;
}

// A new host can attach in the middle of a game without restarting it.
static char announcement[64];
bool link_announce(const char *slug)
{
    int n = snprintf(announcement, sizeof announcement, "@APP1 %08x %s\n", (unsigned)image_crc, slug);
    if (installed && n > 0 && (size_t)n < sizeof announcement &&
        usb_serial_jtag_write_bytes(announcement, n, pdMS_TO_TICKS(80)) == n) return true;
    status = AI_FAILED;
    return false;
}

// Generic assistance shares only the current display list. Never use the
// full snapshot as a fallback if the redacted copy cannot be allocated.
static bool request(void)
{
    xos_cell *frame = NULL;
    if (screen_only) {
        unsigned count = ram[27];
        if (count > 512) return false;
        frame = heap_caps_calloc(WORDS, sizeof(*frame), MALLOC_CAP_SPIRAM);
        if (!frame) return false;
        frame[27] = ram[27];
        frame[28] = ram[28];
        memcpy(frame + 8192, ram + 8192, count * 8 * sizeof(*frame));
    }
    tdefl_compressor *encoder = heap_caps_malloc(sizeof(*encoder), MALLOC_CAP_SPIRAM);
    uint8_t *buffer = heap_caps_malloc(CAP, MALLOC_CAP_SPIRAM);
    size_t in = BYTES, out = CAP;
    bool ok = encoder && buffer &&
        tdefl_init(encoder, NULL, NULL, TDEFL_WRITE_ZLIB_HEADER | TDEFL_DEFAULT_MAX_PROBES) == TDEFL_STATUS_OKAY &&
        tdefl_compress(encoder, frame ? frame : ram, &in, buffer, &out, TDEFL_FINISH) == TDEFL_STATUS_DONE && in == BYTES;
    free(frame);
    free(encoder);
    if (ok) {
        char header[96], hex[512];
        unsigned crc = esp_rom_crc32_le(0, buffer, out);
        int size = snprintf(header, sizeof header, "\n@XOS1 %08x %u %u %u %08x ",
                            (unsigned)image_crc, session, ++turn, screen_only ? 3u : 1u, crc);
        ok = size > 0 && (size_t)size < sizeof header && send_bytes(header, size);
        for (size_t at = 0; ok && at < out;) {
            int n = 0;
            while (at < out && n < (int)sizeof hex) {
                unsigned v = buffer[at++];
                hex[n++] = "0123456789abcdef"[v >> 4];
                hex[n++] = "0123456789abcdef"[v & 15];
            }
            ok = send_bytes(hex, n);
        }
        if (ok) ok = send_bytes("\n", 1);
    }
    free(buffer);
    pending = true;
    accepted = false;
    deadline = esp_timer_get_time() + 5000000;
    return ok;
}

void link_end(void)
{
    if (active && installed) {
        char stop[48];
        int n = snprintf(stop, sizeof stop, "\n@END1 %u\n", session);
        usb_serial_jtag_write_bytes(stop, n, 0);
    }
    status = AI_IDLE;
    active = false;
    pending = false;
}

bool link_stop(bool failed, link_event_t event)
{
    link_end();
    if (screen_only) {
        status = failed ? AI_FAILED : AI_STOPPED;
        return true;
    }
    return event((input_t){.kind=7, .x=failed ? 2 : 0});
}

bool link_install(void)
{
    if (!installed) {
        usb_serial_jtag_driver_config_t config = {.tx_buffer_size=2048, .rx_buffer_size=1024};
#ifdef XANG_SHELL
        config.rx_buffer_size = 32768;
        config.tx_buffer_size = 4096;
#endif
        installed = usb_serial_jtag_driver_install(&config) == ESP_OK;
    }
    return installed;
}

void link_restored(void)
{
    if (active) link_end();
    atomic_fetch_add(&presses, 1);
}

bool link_begin(bool generic, link_event_t event)
{
    screen_only = generic;
    status = generic ? AI_WAITING : AI_IDLE;
    if (!link_install()) return link_stop(true, event);
    session = esp_random();
    active = true;
    turn = 0;
    pending = false;
    used = 0;
    deadline = esp_timer_get_time();
    return true;
}

static bool direct(unsigned *v, link_event_t event)
{
    if (active && !link_stop(false, event)) return false;
    if (down || owner != atomic_load(&presses) || v[0] == 9) return true;
    if (v[0] == 8) return link_begin(true, event);
    if (v[0] == 3) {
        ram[590] = -1;
        return true;
    }
    xos_cell previous = ram[590];
    if (!event((input_t){v[0], v[1], v[2], v[3], v[4]})) return false;
    // A direct host tap on the app's handoff button works like a local tap.
    return previous || ram[590] != 1 || (v[0] != 1 && v[0] != 5) || link_begin(false, event);
}

static bool reply(char *p, link_event_t event)
{
    unsigned v[7];
    if (!strcmp(p, "PING")) {
        usb_serial_jtag_write_bytes(announcement, strlen(announcement), pdMS_TO_TICKS(80));
        return true;
    }
    if (pc_command(p, image_crc, screen_w, screen_h, v)) return direct(v, event);
    if (!active || !pending || strncmp(p, "@ACT1 ", 6)) return true;
    if (!fields(p + 6, v, 7)) return !screen_only || link_stop(true, event);
    if (v[0] != session || v[1] != turn || owner != atomic_load(&presses)) return true;
    unsigned k = v[2];
    if (!valid_action(v + 2, screen_w, screen_h)) return link_stop(true, event);
    if (k == 8) {
        if (accepted) return true;
        accepted = true;
        deadline = esp_timer_get_time() + 30000000;
        if (screen_only) {
            status = AI_RUNNING;
            return true;
        }
        return turn != 1 || event((input_t){.kind=7, .x=1});
    }
    if (!accepted || k == 0 || k == 9) return link_stop(k != 9, event);
    if (k != 1 && k != 2 && k != 4 && k != 5) return link_stop(true, event);
    pending = false;
    // Wait never advances the guest clock. It simply defers the next observation.
    xos_cell previous = ram[590];
    if (k != 2 && !event((input_t){k, v[3], v[4], v[5], v[6]})) return false;
    if (!active) return true;
    // A model tap on an app's own handoff button cannot grant access to RAM.
    // Decline the nested request so the app does not keep waiting for an ACK.
    if (screen_only && previous == 0 && ram[590] == 1) {
        link_stop(false, event);
        return event((input_t){.kind=7, .x=0});
    }
    if (!screen_only && ram[590] == -1) {
        link_end();
        return true;
    }
    if (!screen_only && ram[590] != 1) return link_stop(false, event);
    deadline = esp_timer_get_time() + (k == 2 ? 1000000 : 400000);
    return true;
}

bool link_poll(link_event_t event)
{
    if (!installed) return true;
    bool connected = usb_serial_jtag_is_connected();
    if (!connected || down || owner != atomic_load(&presses)) {
        link_reset_input();
        return !active || link_stop(!connected, event);
    }
    if (active && !screen_only && ram[590] == 0) return link_stop(false, event);
    if (active && pending && esp_timer_get_time() >= deadline) return link_stop(true, event);
    char data[256];
    int n = usb_serial_jtag_read_bytes(data, sizeof data, 0);
    if (n < 0) return !active || link_stop(true, event);
    for (int i = 0; i < n; i++) {
        if (down || owner != atomic_load(&presses) || ram[590] == -1) return true;
        if (complete(data[i])) {
            if (!reply(line, event)) return false;
        } else if (data[i] == '\n' && active && screen_only && pending) {
            return link_stop(true, event);
        }
    }
    if (active && !pending && esp_timer_get_time() >= deadline)
        return request() || link_stop(owner == atomic_load(&presses), event);
    return true;
}
