// USB Serial/JTAG is dedicated to the bridge. All UI and RAM access runs
// under the display lock (setup, LVGL callbacks and the receive timer).
#include "ai.h"
#include "touch.h"
#include "lvgl.h"
#include "freertos/FreeRTOS.h"
#include "driver/usb_serial_jtag.h"
#include <stdio.h>
#include <stdlib.h>

static xos_cell ram[24];
static struct ai_reader reader;
static char request[AI_REQUEST_SIZE];
static lv_obj_t *count, *question, *keyboard, *send, *edit, *status;
static lv_obj_t *scroll, *reply, *edit_label;
static lv_font_t body;

static const char *const kana[] = {
    "あ","い","う","え","お","か","き","く","け","こ","\n",
    "さ","し","す","せ","そ","た","ち","つ","て","と","\n",
    "な","に","ぬ","ね","の","は","ひ","ふ","へ","ほ","\n",
    "ま","み","む","め","も","ら","り","る","れ","ろ","\n",
    "や","ゆ","よ","わ","を","ん","ゃ","ゅ","ょ","っ","\n",
    "が","ぎ","ぐ","げ","ご","ざ","じ","ず","ぜ","ぞ","\n",
    "だ","づ","で","ど","ば","び","ぶ","べ","ぼ","\n",
    "ぱ","ぴ","ぷ","ぺ","ぽ","ぁ","ぃ","ぇ","\n",
    "abc","ー","、","。","?"," ",LV_SYMBOL_LEFT,LV_SYMBOL_RIGHT,LV_SYMBOL_BACKSPACE,""
};
static lv_buttonmatrix_ctrl_t widths[sizeof kana / sizeof kana[0]];

// The keyboard icon on LVGL's Latin layout emits CANCEL, never AI_SEND.
static void show_kana(lv_event_t *e)
{
    (void)e;
    lv_keyboard_set_textarea(keyboard, question);
    lv_keyboard_set_mode(keyboard, LV_KEYBOARD_MODE_USER_1);
}

static void focus(lv_event_t *e)
{
    lv_obj_t *field = lv_event_get_target(e);
    lv_keyboard_set_mode(keyboard, field == count ? LV_KEYBOARD_MODE_NUMBER :
                                                   LV_KEYBOARD_MODE_TEXT_LOWER);
    lv_keyboard_set_textarea(keyboard, field);
}

static void render(const char *message)
{
    bool editing = ram[AI_STATE] == AI_EDIT;
    lv_obj_set_state(count, LV_STATE_DISABLED, !editing);
    lv_obj_set_state(question, LV_STATE_DISABLED, !editing);
    lv_obj_set_flag(keyboard, LV_OBJ_FLAG_HIDDEN, !editing);
    lv_obj_set_flag(send, LV_OBJ_FLAG_HIDDEN, !editing);
    lv_obj_set_flag(edit, LV_OBJ_FLAG_HIDDEN, editing);
    lv_label_set_text(edit_label, ram[AI_STATE] == AI_WAIT ? "Stop waiting" : "Edit question");
    lv_label_set_text(status, message);
}

static void ready(void)
{
    if (!ai_event(ram, AI_SELECT, AI_LLAMA, 0, 0)) {
        lv_label_set_text(status, "Controller unavailable");
        return;
    }
    char text[12];
    snprintf(text, sizeof text, "%d", (int)ram[AI_COUNT]);
    lv_textarea_set_text(count, text);
    lv_keyboard_set_textarea(keyboard, question);
    lv_keyboard_set_mode(keyboard, LV_KEYBOARD_MODE_TEXT_LOWER);
    render("Ready   " LV_SYMBOL_KEYBOARD "  Kana");
}

static void submit(lv_event_t *e)
{
    (void)e;
    int tokens = atoi(lv_textarea_get_text(count));
    size_t n = ai_request(request, ram, lv_textarea_get_text(question), tokens);
    if (!n) {
        lv_label_set_text(status, "Question: 1-512 bytes   Count: 1-1048576");
        return;
    }
    reader.used = 0;
    lv_label_set_text(reply, "");
    if (usb_serial_jtag_write_bytes(request, n, pdMS_TO_TICKS(100)) != (int)n) {
        ai_event(ram, AI_IO_ERROR, 0, 0, 0);
        render("USB write failed");
        return;
    }
    render("Waiting for reply");
}

static void resume_edit(lv_event_t *e)
{
    (void)e;
    if (ai_event(ram, AI_RESET, 0, 0, 0)) {
        lv_keyboard_set_textarea(keyboard, question);
        lv_keyboard_set_mode(keyboard, LV_KEYBOARD_MODE_TEXT_LOWER);
        render("Ready   " LV_SYMBOL_KEYBOARD "  Kana");
    }
}

static void poll_usb(lv_timer_t *timer)
{
    (void)timer;
    unsigned char bytes[512];
    int n = usb_serial_jtag_read_bytes(bytes, sizeof bytes, 0);
    for (int i = 0; i < n; ++i) {
        if (!ai_read(&reader, bytes[i]) ||
            !ai_event(ram, AI_RECEIVE, reader.id, reader.status, reader.length) ||
            ram[AI_ACTION] != AI_DISPLAY) continue;
        lv_label_set_text(reply, reader.text);
        lv_obj_scroll_to_y(scroll, 0, LV_ANIM_OFF);
        render(ram[AI_STATE] == AI_ANSWER ? "Reply" : "Provider error");
    }
}

static lv_obj_t *button(lv_obj_t *screen, const char *title, lv_event_cb_t callback)
{
    lv_obj_t *btn = lv_button_create(screen);
    lv_obj_set_size(btn, 248, 76);
    lv_obj_align(btn, LV_ALIGN_TOP_RIGHT, -20, 410);
    lv_obj_add_event_cb(btn, callback, LV_EVENT_CLICKED, NULL);
    lv_obj_t *label = lv_label_create(btn);
    lv_label_set_text(label, title);
    lv_obj_center(label);
    return btn;
}

static void setup(void)
{
    lv_obj_t *screen = lv_screen_active();
    body = lv_font_montserrat_28;
    body.fallback = &lv_font_source_han_sans_sc_16_cjk;
    lv_obj_t *title = lv_label_create(screen);
    lv_label_set_text(title, "llama.cpp (USB)");
    lv_obj_set_pos(title, 20, 42);

    lv_obj_t *label = lv_label_create(screen);
    lv_label_set_text(label, "Count");
    lv_obj_set_pos(label, 385, 42);
    count = lv_textarea_create(screen);
    lv_textarea_set_one_line(count, true);
    lv_textarea_set_accepted_chars(count, "0123456789");
    lv_textarea_set_max_length(count, 7);
    lv_obj_set_width(count, 200);
    lv_obj_set_pos(count, 500, 20);
    lv_obj_add_event_cb(count, focus, LV_EVENT_CLICKED, NULL);

    question = lv_textarea_create(screen);
    lv_obj_set_style_text_font(question, &body, 0);
    lv_textarea_set_placeholder_text(question, "Type a question (up to 512 bytes)");
    lv_textarea_set_max_length(question, 512);
    lv_obj_set_size(question, 680, 272);
    lv_obj_set_pos(question, 20, 116);
    lv_obj_add_event_cb(question, focus, LV_EVENT_CLICKED, NULL);
    status = lv_label_create(screen);
    lv_obj_set_width(status, 410);
    lv_obj_set_pos(status, 20, 410);
    send = button(screen, "Send", submit);
    edit = button(screen, "Edit question", resume_edit);
    edit_label = lv_obj_get_child(edit, 0);

    scroll = lv_obj_create(screen);
    lv_obj_set_size(scroll, 680, 748);
    lv_obj_set_pos(scroll, 20, 512);
    reply = lv_label_create(scroll);
    lv_obj_set_width(reply, LV_PCT(100));
    lv_obj_set_style_text_font(reply, &body, 0);
    lv_label_set_text(reply, "");
    keyboard = lv_keyboard_create(screen);
    lv_obj_set_size(keyboard, 720, 748);
    lv_obj_align(keyboard, LV_ALIGN_BOTTOM_MID, 0, -20);
    for (size_t i = 0; i < sizeof widths / sizeof widths[0]; ++i) widths[i] = 1;
    lv_keyboard_set_map(keyboard, LV_KEYBOARD_MODE_USER_1, kana, widths);
    lv_obj_set_style_text_font(keyboard, &body, LV_PART_ITEMS);
    lv_obj_add_event_cb(keyboard, show_kana, LV_EVENT_CANCEL, NULL);
    ready();
    lv_timer_create(poll_usb, 20, NULL);
}

int ai_start(void)
{
    usb_serial_jtag_driver_config_t config = {
        .tx_buffer_size = 2048, .rx_buffer_size = 16384,
    };
    if (usb_serial_jtag_driver_install(&config) != ESP_OK) return -1;
    touch_start(setup);
    return 0;
}
