#include "launcher.h"
#include "link.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "touch.h"
#include "miniz.h"
#include "bsp/esp-bsp.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

void sound_drain(void);
static const char *TAG = "xang";
static lv_obj_t *canvas;
#ifdef XANG_SHELL
void shell_prepare(void);
void shell_setup(void);
void shell_wait(char *name);
#endif

void runner_error(const char *format, ...)
{
    char message[160];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof(message), format, args);
    va_end(args);
    ESP_LOGE("XAR2", "%s", message);
}

static uint16_t *front, *back;
enum { BYTES = 1280 * 720 * sizeof(*front) };

#ifndef XANG_REPLAY
static QueueHandle_t inputs;
enum { EXIT_APP = -1, CANCEL = -2 };
static lv_obj_t *badge;
static bool touching; // Under the display lock.

// Show feedback on the physical display only, outside the app display list.
static void banner(const char *message, unsigned color)
{
    lv_label_set_text(badge, message);
    lv_obj_set_style_bg_color(badge, lv_color_hex(color), 0);
    lv_obj_align(badge, LV_ALIGN_TOP_RIGHT, -20, 28);
    lv_obj_remove_flag(badge, LV_OBJ_FLAG_HIDDEN);
}

static void feedback(link_status_t state)
{
    static const char *const text[] = {
        [AI_WAITING] = " AI connecting...  Touch to stop ",
        [AI_RUNNING] = " AI active  Touch to stop ",
        [AI_FAILED] = " AI unavailable  Manual control ",
        [AI_STOPPED] = " AI stopped "
    };
    ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
    if (state == AI_IDLE) {
        lv_obj_add_flag(badge, LV_OBJ_FLAG_HIDDEN);
    } else banner(text[state], state == AI_FAILED ? 0x982c26 : 0x106655);
    bsp_display_unlock();
}

static void gesture(lv_event_t *event)
{
    static lv_point_t start;
    static int64_t pressed;
    static bool cancel;
    if (lv_obj_has_flag(canvas, LV_OBJ_FLAG_HIDDEN)) return;
    lv_point_t pt;
    lv_indev_get_point(lv_indev_active(), &pt);
    bool inside = (unsigned)pt.x < screen_w && (unsigned)pt.y < screen_h;
    int code = lv_event_get_code(event);
    if (code == LV_EVENT_PRESSED) {
        cancel = link_active();
        if (inside) link_press();
        start = pt;
        pressed = esp_timer_get_time();
        touching = inside;
        return;
    }
    if (!touching) return;
    touching = false;
    int64_t held = esp_timer_get_time() - pressed;
    if (!inside) {
        if (!cancel) { link_release(); return; }
        pt = start;
    }
    bool drag = abs(pt.x - start.x) >= 12 || abs(pt.y - start.y) >= 12;
    int kind = drag ? 4 : held >= 600000 ? 5 : 1;
    if (kind == 5 && held >= 1000000 && start.x < 96 && start.y < 96) kind = EXIT_APP;
    else if (cancel) kind = CANCEL;
    input_t input = {kind, pt.x, pt.y, start.x, start.y};
    // Sending can wake the player immediately, including a local RAM handoff.
    link_release();
    if (xQueueSend(inputs, &input, 0) != pdTRUE)
        ESP_LOGW(TAG, "input queue full");
}
#endif

static void setup(void)
{
#ifdef XANG_SHELL
    shell_setup();
#else
    bsp_display_rotate(lv_display_get_default(), LV_DISPLAY_ROTATION_90);
#endif
    lv_obj_t *screen = lv_screen_active();
#ifndef XANG_SHELL
    lv_obj_set_style_bg_color(screen, lv_color_black(), 0);
#endif
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    canvas = lv_canvas_create(screen);
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_HIDDEN);
    lv_canvas_set_buffer(canvas, front, 1280, 720, LV_COLOR_FORMAT_RGB565);
    lv_obj_set_pos(canvas, 0, 0);
    lv_obj_remove_flag(canvas, LV_OBJ_FLAG_SCROLLABLE);
#ifndef XANG_REPLAY
    badge = lv_label_create(canvas);
    lv_obj_remove_flag(badge, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_text_color(badge, lv_color_white(), 0);
    lv_obj_set_style_bg_opa(badge, LV_OPA_COVER, 0);
    lv_obj_add_flag(badge, LV_OBJ_FLAG_HIDDEN);
    launcher_setup();
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_PRESS_LOCK);
    lv_obj_add_event_cb(canvas, gesture, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(canvas, gesture, LV_EVENT_RELEASED, NULL);
#endif
}

static void log_screen(unsigned sequence)
{
    ESP_LOGI(TAG, "screen event=%u crc32=%08x", sequence,
             (unsigned)esp_rom_crc32_le(0, (const uint8_t *)front, BYTES));
}

static unsigned timers, sequence;

static bool event(input_t input)
{
    int kind = input.kind, x = input.x, y = input.y;
    int64_t start = esp_timer_get_time();
    if (kind == 2) timers++;
    sequence++;
    if (!run_event(input, back) || (frame_changed && !bsp_display_lock(0))) {
        ESP_LOGE(TAG, "stopped event=%u kind=%d x=%d y=%d timer=%u stack=%u",
                 sequence, kind, x, y, timers, (unsigned)uxTaskGetStackHighWaterMark(NULL));
        return false;
    }
#ifndef XANG_REPLAY
    // Event 6 distinguishes a new restore from a previous result left in 587.
    if (ram[24] == 6 && ram[587] == 2) link_restored();
#endif
    if (frame_changed) {
        uint16_t *old = front;
        front = back;
        back = old;
        lv_canvas_set_buffer(canvas, front, screen_w, screen_h, LV_COLOR_FORMAT_RGB565);
        lv_obj_invalidate(canvas);
        bsp_display_unlock();
    }
    if (kind != 2 || timers <= 2 || timers == 10) {
        int64_t elapsed = esp_timer_get_time() - start;
        ESP_LOGI(TAG, "event=%u kind=%d x=%d y=%d timer=%u ram=%08x us=%lld stack=%u",
                 sequence, kind, x, y, timers, (unsigned)ram_hash(), (long long)elapsed,
                 (unsigned)uxTaskGetStackHighWaterMark(NULL));
#ifdef XANG_REPLAY
        if (sequence > 1) log_screen(sequence);
#endif
    }
    return true;
}

#ifdef XANG_REPLAY
extern const char replay_start[], replay_end[];

static void replay(void)
{
    const char *p = replay_start;
    unsigned line = 0;
    while (p < replay_end) {
        line++;
        input_t input;
        if (!replay_next(&p, &input)) goto invalid;
        if (!event(input)) {
            ESP_LOGE(TAG, "replay stopped line=%u", line);
            return;
        }
        vTaskDelay(1);
    }
    ESP_LOGI(TAG, "replay done events=%u ram=%08x stack=%u", line,
             (unsigned)ram_hash(), (unsigned)uxTaskGetStackHighWaterMark(NULL));
    return;
invalid:
    ESP_LOGE(TAG, "invalid replay line=%u", line);
}
#else
enum exit_reason { CLOSED, PAUSED, FAILED };

static enum exit_reason play(bool allow_usb)
{
    link_status_t shown = AI_IDLE;
    int64_t dismiss = 0;
    const int64_t interval = 100000;
    int64_t due = esp_timer_get_time() + interval;
    for (;;) {
        if (ram[590] == -1) {
            link_end();
#ifdef XANG_SHELL
            if (!event((input_t){.kind=7, .x=3})) return FAILED;
            ram[590] = 0;
            return PAUSED;
#else
            return CLOSED;
#endif
        }
        if (dismiss && esp_timer_get_time() >= dismiss && !link_active()) {
            dismiss = 0;
            link_end();
        }
        if (shown != link_status()) {
            shown = link_status();
            feedback(shown);
            dismiss = shown == AI_FAILED || shown == AI_STOPPED ? esp_timer_get_time() + 2500000 : 0;
        }
        bool ticking = ram[30] == 1;
        int64_t left = due - esp_timer_get_time();
        TickType_t wait = portMAX_DELAY;
        if (ticking)
            wait = left <= 0 ? 0 : 1 + (left * configTICK_RATE_HZ - 1) / 1000000;
        if ((allow_usb || dismiss) && wait > pdMS_TO_TICKS(20)) wait = pdMS_TO_TICKS(20);
        input_t input;
        if (xQueueReceive(inputs, &input, wait) == pdTRUE) {
            if (input.kind == EXIT_APP) return CLOSED;
            if (link_active()) {
                if (!link_stop(false, event)) return FAILED;
                continue;
            }
            if (input.kind == CANCEL) continue;
            if (shown != AI_IDLE) link_end();
            int previous = ram[590];
            if (!event(input)) return FAILED;
            if (!previous && ram[590] == 1 &&
                (input.kind == 1 || input.kind == 5)) {
                if (allow_usb) {
                    link_reset_input();
                    if (!link_begin(false, event)) return FAILED;
                } else if (!event((input_t){.kind=7, .x=2})) return FAILED;
            }
            if (!ticking) due = esp_timer_get_time() + interval;
        } else if (ticking && esp_timer_get_time() >= due) {
            // Schedule from this start. Never queue missed ticks ahead of input.
            due = esp_timer_get_time() + interval;
            if (!event((input_t){.kind = 2})) return FAILED;
            if (esp_timer_get_time() >= due) vTaskDelay(1);
        }
        if (allow_usb && ram[590] != -1 && !link_poll(event)) return FAILED;
    }
}
#endif

// Each page is one complete zlib stream. Reject truncated input, excess
// output and trailing bytes before exposing the page to the renderer.
static bool unpack(void *out, size_t size, const void *in, size_t bytes)
{
    tinfl_decompressor state;
    size_t consumed = bytes, written = size;
    tinfl_init(&state);
    return tinfl_decompress(&state, in, &consumed, out, out, &written,
                            TINFL_FLAG_PARSE_ZLIB_HEADER |
                            TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF) == TINFL_STATUS_DONE &&
           consumed == bytes && written == size;
}

static size_t checked, total;
static uint32_t checksum(uint32_t crc, const uint8_t *data, size_t bytes)
{
#ifndef XANG_REPLAY
    unsigned before = (uint64_t)checked * 100 / total;
    checked += bytes;
    unsigned percent = (uint64_t)checked * 100 / total;
    if (percent != before) launcher_progress(percent);
#endif
    return esp_rom_crc32_le(crc, data, bytes);
}

static void reveal(void)
{
    ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
#ifndef XANG_REPLAY
    touching = false;
    lv_obj_add_flag(badge, LV_OBJ_FLAG_HIDDEN);
    launcher_hide();
    xQueueReset(inputs);
#endif
    bsp_display_rotate(lv_display_get_default(),
                       screen_w == 1280 ? LV_DISPLAY_ROTATION_90 : LV_DISPLAY_ROTATION_0);
    lv_obj_remove_flag(canvas, LV_OBJ_FLAG_HIDDEN);
    bsp_display_unlock();
}

static void *workspace;
static const char *start(package_t src)
{
    size_t capacity = package_workspace(src);
    if (!capacity) return "Invalid XAZ4 app.";
    workspace = heap_caps_malloc(capacity, MALLOC_CAP_SPIRAM);
    if (!workspace) return "Not enough PSRAM.";
    total = src.bytes;
    checked = 0;
    if (!package_crc(src, workspace, checksum, &image_crc)) return "Cannot read app.";
    ESP_LOGI(TAG, "image bytes=%u crc32=%08x", (unsigned)src.bytes, (unsigned)image_crc);
    if (!load_package(src, workspace, capacity, unpack)) return "Invalid app or compressed page.";
    ESP_LOGI(TAG, "workspace=%u pages=%u", (unsigned)capacity, pages_capacity());
    sequence = timers = 0;
    if (!event((input_t){0})) return "App failed to start.";
    log_screen(1);
    return NULL;
}

#ifndef XANG_REPLAY
static void hide(void)
{
    ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
    if (touching) link_release();
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_HIDDEN);
    bsp_display_rotate(lv_display_get_default(), LV_DISPLAY_ROTATION_90);
    xQueueReset(inputs);
    bsp_display_unlock();
}

static void close_app(package_t *src)
{
    if (!src->file) return;
    sound_drain();
    fclose(src->file);
    *src = (package_t){0};
    free(workspace);
    workspace = NULL;
}

static void launch(void)
{
    const char *message = NULL;
    char slug[NAME_BYTES] = {0};
    package_t current = {0};
    char name[NAME_BYTES] = {0};
#ifdef XANG_SHELL
    shell_wait(name);
#endif
    for (;;) {
        bool resume = current.file != NULL;
        package_t selected = launcher_choose(message, name, &resume, slug);
#ifdef XANG_SHELL
        bool direct = *name != 0;
#endif
        *name = 0;
        message = NULL;
        if (selected.file) {
            close_app(&current);
            current = selected;
            message = start(current);
            if (message) {
                ESP_LOGE(TAG, "%s", message);
                close_app(&current);
#ifdef XANG_SHELL
                if (direct) goto return_to_shell;
#endif
                continue;
            }
        } else if (!resume) {
#ifdef XANG_SHELL
            goto return_to_shell;
#else
            continue;
#endif
        }
        bool allow_usb = false;
#ifdef XANG_USB_AGENT
        allow_usb = link_install();
        link_reset_input();
        if (!link_announce(slug)) ESP_LOGW(TAG, "USB app announcement failed");
#endif
        reveal();
        enum exit_reason reason = play(allow_usb);
        link_end();
        hide();
#ifdef XANG_SHELL
        if (reason == PAUSED) {
            sound_drain();
            goto return_to_shell;
        }
#endif
        close_app(&current);
        if (reason == FAILED) message = "App stopped. Check the app file and storage.";
#ifdef XANG_SHELL
        continue;
return_to_shell:
        message = NULL;
        ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
        launcher_hide();
        bsp_display_unlock();
        link_reset_input();
        shell_wait(name);
#endif
    }
}
#endif

void app_main(void)
{
    ESP_ERROR_CHECK(xos_start() ? ESP_FAIL : ESP_OK);
    ram = heap_caps_malloc(CELLS * sizeof(*ram), MALLOC_CAP_SPIRAM);
    front = heap_caps_calloc(1, BYTES, MALLOC_CAP_SPIRAM);
    back = heap_caps_malloc(BYTES, MALLOC_CAP_SPIRAM);
    ESP_ERROR_CHECK(ram && front && back ? ESP_OK : ESP_ERR_NO_MEM);
#ifndef XANG_REPLAY
    inputs = xQueueCreate(16, sizeof(input_t));
    ESP_ERROR_CHECK(inputs ? ESP_OK : ESP_ERR_NO_MEM);
#endif
#ifdef XANG_SHELL
    ESP_ERROR_CHECK(link_install() ? ESP_OK : ESP_FAIL);
    shell_prepare();
#endif
    touch_start(setup);
    layer_cache = heap_caps_malloc(BYTES, MALLOC_CAP_SPIRAM);
#ifdef XANG_REPLAY
    extern const uint32_t xar_start[], xar_end[];
    package_t src = {.memory=xar_start, .bytes=(uintptr_t)xar_end - (uintptr_t)xar_start};
    const char *error = start(src);
    if (error) { ESP_LOGE(TAG, "%s", error); return; }
    reveal();
    replay();
#else
    launcher_mount();
    launch();
#endif
}
