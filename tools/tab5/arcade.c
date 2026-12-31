// Touch launcher for the 720 x 1280 Tab5. All moves run in private SUBLEQ RAM.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "esp_random.h"
#include "lvgl.h"
#include "ports.h"
#include "touch.h"

extern const uint8_t app_lights[], app_lines[], app_rise[];
extern int xos_run(const uint8_t *program, xos_cell *cells);

enum { LIGHTS, LINES, RISE, HOME };
enum { INK = 0x101625, PANEL = 0x212c42, MILK = 0xf7f6ed, MUTED = 0xb2bfd2,
       LIME = 0xd3f581, SKY = 0x9dd7ff, PEACH = 0xffa88a };
#define SMALL (&lv_font_montserrat_22)
#define BODY (&lv_font_montserrat_28)
#define MEDIUM (&lv_font_montserrat_36)
#define LARGE (&lv_font_montserrat_48)

static const struct {
    const char *name, *caption, *hint;
    const uint8_t *slot;
    uint32_t tint;
} game[] = {
    {"Crosslight", "Lights puzzle   /   1 player",
     "Turn off every light. A tap flips the tile\nand its neighbors in a cross.", app_lights, LIME},
    {"In Line", "Three in a row   /   2 players",
     "Take turns on one screen. Match three\nacross, down or diagonally.", app_lines, SKY},
    {"Rise & Fall", "Higher or lower   /   1 player",
     "Is the next number higher or lower?\nGet 4 out of 7 right. Ties don't count.", app_rise, PEACH}
};

static int active;
static xos_cell state[24];
static lv_obj_t *tile[9], *mark[9], *status, *detail, *again;
static lv_obj_t *digit[7], *choices[2];

static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, int r, uint32_t color)
{
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, h);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_radius(obj, r, 0);
    return obj;
}

static lv_obj_t *text(lv_obj_t *parent, const char *str, const lv_font_t *font,
                      uint32_t color, lv_align_t align, int x, int y)
{
    lv_obj_t *l = lv_label_create(parent);
    lv_label_set_text(l, str);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(color), 0);
    lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_remove_flag(l, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_align(l, align, x, y);
    return l;
}

static void action(lv_obj_t *obj, lv_event_cb_t cb, int value)
{
    lv_obj_add_flag(obj, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_bg_opa(obj, LV_OPA_70, LV_STATE_PRESSED);
    lv_obj_add_event_cb(obj, cb, LV_EVENT_CLICKED, (void *)(intptr_t)value);
}

static int input(lv_event_t *e)
{
    return (int)(intptr_t)lv_event_get_user_data(e);
}

static void navigate(lv_event_t *e);

// Run one input on a copy, so an interpreter error cannot damage a game.
static int step(int id, xos_cell *ram, int key, int draw)
{
    xos_cell io[24];
    memcpy(io, ram, sizeof io);
    io[0] = 0;
    io[1] = -1;
    io[2] = 1;
    io[3] = key;
    io[4] = draw;
    if (xos_run(game[id].slot, io))
        return -1;
    memcpy(ram, io, sizeof io);
    return 0;
}

static void menu(lv_obj_t *root)
{
    text(root, "xangiOS", BODY, LIME, LV_ALIGN_TOP_LEFT, 48, 73);
    text(root, "S U B L E Q", SMALL, MUTED, LV_ALIGN_TOP_RIGHT, -48, 78);
    text(root, "Pocket Arcade", LARGE, MILK, LV_ALIGN_TOP_LEFT, 46, 143);
    for (int g = 0; g < HOME; ++g) {
        lv_obj_t *card = box(root, 40, 270 + 253 * g, 640, 225, 30, game[g].tint);
        action(card, navigate, g);
        lv_obj_t *icon = box(card, 32, 45, 135, 135, 23, INK);
        if (g == RISE) {
            for (int j = 0; j < 4; ++j)
                box(icon, 24 + 23*j, 91 - 22*j, 17, 20 + 22*j, 3, PEACH);
        } else {
            for (int j = 0; j < 9; ++j) {
                int x = 23 + (j % 3) * 32, y = 23 + (j / 3) * 32;
                if (g == LIGHTS)
                    box(icon, x, y, 25, 25, 5, (j & 1) || j == 4 ? LIME : PANEL);
                else if (j % 4 == 0)
                    box(icon, x, y, 25, 25, 13, SKY);
                else if (j % 2)
                    text(icon, "X", SMALL, PEACH, LV_ALIGN_TOP_LEFT, x + 5, y);
            }
        }
        text(card, game[g].name, LARGE, INK, LV_ALIGN_LEFT_MID, 193, -23);
        text(card, game[g].caption, SMALL, INK, LV_ALIGN_LEFT_MID, 195, 35);
        text(card, ">", MEDIUM, INK, LV_ALIGN_RIGHT_MID, -32, 0);
    }
}

// A large, crisp numeral without a bitmap font for the entire alphabet.
static void number(int n)
{
    static const uint8_t masks[] = {0, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f};
    for (int i = 0; i < 7; i++) {
        int lit = n >= 1 && n <= 9 && (masks[n] & (1 << i));
        lv_obj_set_style_bg_color(digit[i], lv_color_hex(lit ? PEACH : PANEL), 0);
    }
}

static void refresh(void)
{
    const int result = state[5];
    const char *msg;
    char info[64];
    if (active == RISE) {
        number(state[8]);
        msg = result == 1 ? "You win!" : result == 2 ? "Round over" :
              state[11] == 1 ? "Correct!" : state[11] == 2 ? "Missed it" :
              state[11] == 3 ? "Tie! Guess again" : "Numbers 1 to 9";
        if (state[9])
            snprintf(info, sizeof info, "Previous  %d     /     Score  %d     /     Played  %d of 7",
                     (int)state[9], (int)state[10], (int)state[7]);
        else
            snprintf(info, sizeof info, "Score  0     /     Played  0 of 7");
        for (int i = 0; i < 2; ++i) {
            if (result)
                lv_obj_add_flag(choices[i], LV_OBJ_FLAG_HIDDEN);
            else
                lv_obj_remove_flag(choices[i], LV_OBJ_FLAG_HIDDEN);
        }
    } else {
        if (active == LIGHTS)
            msg = result ? "All clear!" : "Tap any tile";
        else
            msg = result == 1 ? "X wins!" : result == 2 ? "O wins!" :
                  result == 3 ? "Draw" : state[17] == 1 ? "X to play" : "O to play";
        snprintf(info, sizeof info, "Moves  %d%s", (int)state[7],
                 state[6] && !result ? "     /     Choose an empty tile" : "");
        for (int i = 0; i < 9; i++) {
            int v = state[8+i];
            uint32_t bg = !v ? PANEL : active == LIGHTS ? LIME : v == 1 ? SKY : PEACH;
            const char *symbol = active == LIGHTS ? (v ? "+" : "-") : !v ? "" : v == 1 ? "X" : "O";
            lv_obj_set_style_bg_color(tile[i], lv_color_hex(bg), 0);
            lv_obj_set_style_text_color(mark[i], lv_color_hex(v ? INK : MUTED), 0);
            lv_label_set_text(mark[i], symbol);
        }
    }
    lv_label_set_text(status, msg);
    lv_label_set_text(detail, info);
    lv_label_set_text(again, result ? "Play again" : "New game");
}

static void move(int key)
{
    if (state[5] && key) return;
    if (step(active, state, key, 1 + esp_random() % 9) != 0) {
        lv_label_set_text(status, "Game error");
        lv_label_set_text(detail, "Return to the menu");
        return;
    }
    refresh();
}

static void play(lv_event_t *e)
{
    move(input(e));
}

static void board(lv_obj_t *root)
{
    const uint32_t tint = game[active].tint;
    text(root, game[active].name, MEDIUM, MILK, LV_ALIGN_TOP_RIGHT, -44, 73);
    text(root, game[active].hint, BODY, MUTED, LV_ALIGN_TOP_MID, 0, 180);
    status = text(root, "", LARGE, tint, LV_ALIGN_TOP_MID, 0, 286);
    if (active == RISE) {
        static const int offsets[][2] = {
            {25, 0}, {150, 25}, {150, 175}, {25, 300}, {0, 175}, {0, 25}, {25, 150}
        };
        lv_obj_t *card = box(root, 140, 380, 440, 434, 34, PANEL);
        for (int i = 0; i < 7; i++) {
            int h = (i % 3 == 0);
            digit[i] = box(card, 132 + offsets[i][0], 54 + offsets[i][1],
                           h ? 124 : 26, h ? 26 : 124, 10, PEACH);
        }
        for (int i = 0; i < 2; ++i) {
            choices[i] = box(root, 60 + 310*i, 852, 290, 126, 20, i ? SKY : PEACH);
            action(choices[i], play, i + 1);
            text(choices[i], i ? "Lower" : "Higher", MEDIUM, INK, LV_ALIGN_CENTER, 0, 0);
        }
    } else {
        for (int i = 0; i < 9; i++) {
            tile[i] = box(root, 60 + 204*(i%3), 380 + 204*(i/3), 192, 192, 22, PANEL);
            action(tile[i], play, i+1);
            mark[i] = text(tile[i], "", LARGE, INK, LV_ALIGN_CENTER, 0, 0);
        }
    }
    detail = text(root, "", BODY, MUTED, LV_ALIGN_TOP_MID, 0, 1010);
    lv_obj_t *btn = box(root, 60, 1090, 600, 112, 24, tint);
    action(btn, play, 0);
    again = text(btn, "New game", MEDIUM, INK, LV_ALIGN_CENTER, 0, 0);
    move(0);
}

static void show(int page)
{
    active = page;
    lv_obj_t *root = lv_screen_active();
    lv_obj_clean(root);
    lv_obj_remove_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(root, lv_color_hex(INK), 0);
    if (page == HOME) {
        menu(root);
        return;
    }
    lv_obj_t *back = box(root, 40, 46, 190, 96, 20, PANEL);
    action(back, navigate, HOME);
    text(back, "< Menu", BODY, MILK, LV_ALIGN_CENTER, 0, 0);
    board(root);
}

static void navigate(lv_event_t *e)
{
    show(input(e));
}

// Replay short games once at power-on, without touching the player's page.
// The USB trace lets a board test check the shipped slots before the first tap.
static void trace_games(void)
{
    static const char *const keys[]  = {"01249", "0112579", "01212121"};
    static const char *const draws[] = {"11111", "1111111", "18181818"};
    for (int g = 0; g < HOME; ++g) {
        xos_cell page[24] = {0};
        for (int i = 0; keys[g][i]; ++i) {
            if (step(g, page, keys[g][i] - '0', draws[g][i] - '0')) {
                printf("arcade: %s failed at %d\n", game[g].name, i);
                break;
            }
            printf("arcade: %d %d", g, i);
            for (int j = 0; j < 24; ++j)
                printf(" %d", (int)page[j]);
            putchar('\n');
        }
    }
}

static void start(void)
{
    show(HOME);
    printf("xangiOS: Pocket Arcade ready\n");
}

void arcade_start(void)
{
    trace_games();
    touch_start(start);
}
