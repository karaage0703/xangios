// Tab5 port for the development shell. No model, text editing or skin logic here.
#include "ports.h"
#include "touch.h"
#include "tab5_keys.h"
#include "bsp/esp-bsp.h"
#include "driver/usb_serial_jtag.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "miniz.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <stdio.h>
#include <stdatomic.h>
#include "freertos/queue.h"
#include <string.h>
#ifdef XANG_SHELL
#include "tools/tab5/player/main/assist.h"
#endif

extern const unsigned char layout_start[], layout_end[];
enum { W=400, H=740, LCD_W=1280, LCD_H=720, LIMIT=640000 };
static uint16_t *source, *surface;
static unsigned char *compressed;
static lv_obj_t *canvas, *status, *keys, *line, *dock;
static lv_point_t press;
static xos_cell ram[40];
static int sequence;
static bool connected, playing;
static int64_t seen;
#ifdef XANG_SHELL
#define SHELL_TITLE "xangiOS  /  AI Shell"
static atomic_uint picker_due;

static bool online(void)
{
    return seen && esp_timer_get_time() - seen <= 9000000;
}
#else
#define SHELL_TITLE "xangiOS   /   Muse"
#endif

static void send_event(const char *type, int a, int b, int c)
{
    char buf[96];
    int n = snprintf(buf, sizeof buf, "XT1 %s %d %d %d\n", type, a, b, c);
    if (n > 0 && n < sizeof buf) usb_serial_jtag_write_bytes(buf, n, pdMS_TO_TICKS(30));
}

// Called only under the display lock. Keep the current layout across events.
static bool route(int op, int a, int b, int ctrl)
{
    ram[24] = op;
    ram[26] = a;
    ram[27] = b;
    ram[31] = ctrl;
    return xos_transfer_work(layout_start, (uintptr_t)layout_end-(uintptr_t)layout_start,
                             ram, sizeof ram/sizeof *ram, 5000) == XOS_TRANSFER_OK;
}

// The USB reader may be inflating the next frame. Only touch the visible
// buffer under the LVGL lock so a local swap never needs a host round trip.
static void swap_panes(int side)
{
    for (int y = 0; y < LCD_H; ++y) {
        uint16_t *row = surface + y * LCD_W;
        for (int x = 0; x < LCD_W / 2; ++x) {
            uint16_t pixel = row[x];
            row[x] = row[x + LCD_W / 2];
            row[x + LCD_W / 2] = pixel;
        }
    }
    lv_obj_set_x(dock, side * (LCD_W / 2));
    lv_obj_invalidate(canvas);
    send_event("side", side, 0, 0);
}

static void key(bool online, uint8_t mod, uint8_t usage)
{
    if (!bsp_display_lock(1000)) return;
    if (!usage) {
        connected = online;
        lv_label_set_text(keys, online ? "TAB5 KEYBOARD" : "NO KEYBOARD");
        if (!playing) send_event("kbd", online, 0, 0);
    } else if (!playing && !(mod & 0xcc)) {
        bool shift = mod & 0x22;
        int c = 0;
        if (usage >= 4 && usage <= 29) c = (shift ? 'A' : 'a') + usage - 4;
        else if (usage >= 30 && usage <= 39)
            c = (shift ? "!@#$%^&*()" : "1234567890")[usage-30];
        else if (usage >= 45 && usage <= 56)
            c = (shift ? "_+{}|~:\"~<>?" : "-=[]\\#;'`,./")[usage-45];
        if (route(2, usage, c, !!(mod & 0x11))) {
            if (ram[28] == 2) send_event("key", ram[29], ram[30], shift);
            if (ram[28] == 3) send_event("draft", ram[29], 0, 0);
            if (ram[28] == 4) swap_panes(ram[29]);
        }
    }
    bsp_display_unlock();
}

static void touch(lv_event_t *event)
{
    if (playing) return;
    lv_point_t p;
    lv_indev_get_point(lv_indev_active(), &p);
    if (lv_event_get_code(event) == LV_EVENT_PRESSED) { press = p; return; }
    if (lv_event_get_code(event) != LV_EVENT_RELEASED || !sequence) return;
    int dy = (p.y - press.y)*5/8;
    if (abs(dy) > 8) { send_event("wheel", dy, 0, 0); return; }
    if (route(1, p.x*5/8, p.y*5/8, 0) && ram[28] == 1)
        send_event("tap", ram[29], ram[30], sequence);
}

static lv_obj_t *label(const char *text, int x, int y)
{
    lv_obj_t *obj = lv_label_create(dock);
    lv_obj_set_style_text_font(obj, &lv_font_montserrat_22, 0);
    lv_label_set_text(obj, text);
    lv_obj_set_pos(obj, x, y);
    return obj;
}

static void heartbeat(lv_timer_t *t)
{
    if (playing) return;
    send_event("alive", sequence, connected, 0);
    if (esp_timer_get_time() - seen > 9000000) lv_label_set_text(status, "USB   /   waiting");
}

#ifdef XANG_SHELL
static void play_clicked(lv_event_t *event)
{
    (void)event;
    if (playing || picker_due) return;
    // A recently unplugged PC can still look online. Keep local apps usable
    // even if the bridge never replies. Zero is reserved for no request.
    bool linked = online();
    unsigned due = (unsigned)(esp_timer_get_time() / 1000) + (linked ? 2000 : 0);
    picker_due = due ? due : 1;
    if (linked) send_event("local", 0, 0, 0);
}
#endif

#ifdef XANG_SHELL
void shell_setup(void)
#else
static void setup(void)
#endif
{
    bsp_display_rotate(lv_display_get_default(), LV_DISPLAY_ROTATION_90);
    lv_obj_t *screen = lv_screen_active();
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x101020), 0);
    lv_obj_set_style_text_color(screen, lv_color_hex(0x62f5ce), 0);
    canvas = lv_canvas_create(screen);
    lv_canvas_set_buffer(canvas, surface, LCD_W, LCD_H, LV_COLOR_FORMAT_RGB565);
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_flag(canvas, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(canvas, touch, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(canvas, touch, LV_EVENT_RELEASED, NULL);
    line = lv_obj_create(screen);
    lv_obj_remove_style_all(line);
    lv_obj_set_size(line, 2, 648);
    lv_obj_set_pos(line, 639, 36);
    lv_obj_set_style_bg_opa(line, LV_OPA_40, 0);
    dock = lv_obj_create(screen);
    lv_obj_remove_style_all(dock);
    lv_obj_set_size(dock, LCD_W / 2, LCD_H);
    lv_obj_remove_flag(dock, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    status = label("USB   /   waiting", 26, 42);
    keys = label("NO KEYBOARD", 400, 42);
    label("Tab   Next      Enter   Apply / Send      Esc   Cancel", 25, 610);
    label("Ctrl+J  AI / IME     Ctrl+L  Kana / ABC     Ctrl+S  Swap", 25, 645);
    label("Draft only      Ctrl+D   DOS style      Ctrl+U   /undo", 25, 680);
#ifdef XANG_SHELL
    lv_obj_t *button = lv_button_create(dock);
    lv_obj_set_pos(button, 26, 94);
    lv_obj_set_size(button, 196, 62);
    lv_obj_set_style_bg_color(button, lv_color_hex(0x126357), 0);
    lv_obj_add_event_cb(button, play_clicked, LV_EVENT_CLICKED, NULL);
    lv_obj_t *caption = lv_label_create(button);
    lv_label_set_text(caption, "Apps");
    lv_obj_center(caption);
#endif
    lv_timer_create(heartbeat, 2000, NULL);
}

// Map a row of the 800x450 logical display to the native 1280x720 surface.
static void blit(int col, int y, int start, int rows)
{
    for (int dy = (y*8+4)/5; dy < ((y+rows)*8+4)/5; dy++) {
        uint16_t *src = source + (start + dy*5/8-y)*W;
        uint16_t *out = surface + dy*LCD_W + col*640;
        for (int x = 0; x < 640; x++) out[x] = src[x*5/8];
    }
}

static bool render(int id, int top, int pending)
{
    ram[25] = top;
    if (!route(0, 0, 0, 0) || ram[32]<0 || ram[33]<=0 || ram[34]<0 ||
        ram[35]<0 || ram[36]<0 || ram[37]<0 ||
        ram[32]+ram[33]>400 || ram[34]>H || ram[34]*ram[33]>450*400 ||
        ram[35]+ram[37]>H || ram[36]+ram[37]>450 || ram[38]<0 || ram[38]>1) return false;
    uint16_t bg = source[0];
    for (int i=0; i<LCD_W*LCD_H; ++i) surface[i]=bg;
    const int width = ram[33]*8/5;
    const int left = (1-ram[38])*(LCD_W/2) + ram[32]*8/5;
    for (int y=0; y < ram[34]*width/W; y++) {
        uint16_t *out = surface + y*LCD_W + left;
        uint16_t *src = source + (y*W/width)*W;
        for (int x=0; x<width; x++) out[x] = src[x*W/width];
    }
    blit(ram[38], ram[36], ram[35], ram[37]);
    bool dark = ((bg>>5)&63) < 32;
    lv_color_t ink = lv_color_hex(dark ? 0x92daca : 0x244248);
    lv_obj_set_style_text_color(lv_screen_active(), ink, 0);
    lv_obj_set_style_bg_color(line, ink, 0);
#ifdef XANG_SHELL
    lv_label_set_text(status, SHELL_TITLE);
#else
    lv_label_set_text(status, pending ? "Muse   /   working" : SHELL_TITLE);
#endif
    lv_obj_invalidate(canvas);
    sequence = id;
    seen = esp_timer_get_time();
    return true;
}

static bool receive(void *dst, int count)
{
    unsigned char *p = dst;
    while (count) {
        int n = usb_serial_jtag_read_bytes(p, count, pdMS_TO_TICKS(1500));
        if (n <= 0) return false;
        count -= n;
        p += n;
    }
    return true;
}

static void reader(void *arg)
{
    char buf[80];
    for (;;) {
        size_t i = 0;
        char c;
#ifdef XANG_SHELL
        unsigned due = picker_due;
        if (due && (int32_t)((unsigned)(esp_timer_get_time() / 1000) - due) >= 0) return;
        if (usb_serial_jtag_read_bytes(&c, 1, pdMS_TO_TICKS(80)) != 1) continue;
        bool valid = true;
        while (c != '\n') {
            if (!c || i == sizeof buf-1) valid = false;
            else buf[i++] = c;
            if (!receive(&c, 1)) { valid = false; break; }
        }
        if (!valid) continue;
#else
        while (receive(&c, 1) && c != '\n') {
            if (i < sizeof buf-1) buf[i++] = c;
        }
#endif
        buf[i] = 0;
#ifdef XANG_SHELL
        if (!strcmp(buf, "XAL1")) {
            if (!picker_due) continue;
            return;
        }
        if (!strncmp(buf, "XO1 ", 4)) {
            if (picker_due) continue;
            if (!app_name(buf + 4)) { send_event("app", -1, 0, 0); continue; }
            strcpy(arg, buf + 4);
            return;
        }
#endif
        int id, size, top, pending;
        if (!strcmp(buf, "PING")) {
            if (bsp_display_lock(1000)) {
#ifdef XANG_SHELL
                if (!online())
#else
                if (sequence && esp_timer_get_time() - seen > 9000000)
#endif
                    lv_label_set_text(status, SHELL_TITLE);
                seen = esp_timer_get_time();
                bsp_display_unlock();
            }
            continue;
        }
        if (sscanf(buf, "XP1 %d %d %d %d", &id,&size,&top,&pending)!=4 ||
            id < 1 || size < 1 || size > LIMIT || top < 111 || top >= 700) continue;
        bool ok = receive(compressed,size) &&
            tinfl_decompress_mem_to_mem(source, W*H*2, compressed,size,
                                        TINFL_FLAG_PARSE_ZLIB_HEADER)==W*H*2;
        if (ok && bsp_display_lock(2000)) {
            ok = render(id,top,pending);
            bsp_display_unlock();
        } else ok = false;
        send_event(ok ? "ack" : "retry", id, 0, 0);
    }
}

#ifdef XANG_SHELL
// The player's main task owns RX in both modes. No competing reader task.
void shell_prepare(void)
{
#else
void shell_start(void)
{
    usb_serial_jtag_driver_config_t usb = {.tx_buffer_size=4096,.rx_buffer_size=32768};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
#endif
    source = heap_caps_calloc(W*H,2,MALLOC_CAP_SPIRAM);
    surface = heap_caps_calloc(LCD_W*LCD_H,2,MALLOC_CAP_SPIRAM);
    compressed = heap_caps_malloc(LIMIT,MALLOC_CAP_SPIRAM);
    ESP_ERROR_CHECK(source && surface && compressed ? ESP_OK : ESP_ERR_NO_MEM);
#ifdef XANG_SHELL
}

void shell_wait(char *name)
{
    if (playing) {
        ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
        playing = false;
        seen = 0;
        lv_label_set_text(status, "USB   /   waiting");
        send_event("app", 0, 0, 0);
        heartbeat(NULL);
        bsp_display_unlock();
    } else tab5_keys_start(key);
    *name = 0;
    reader(name);
    ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
    playing = true;
    picker_due = 0;
    send_event("app", 1, 0, 0);
    bsp_display_unlock();
}
#else
    touch_start(setup);
    tab5_keys_start(key);
    ESP_ERROR_CHECK(xTaskCreate(reader,"shell_usb",32768,NULL,4,NULL)==pdPASS ? ESP_OK : ESP_FAIL);
}
#endif
