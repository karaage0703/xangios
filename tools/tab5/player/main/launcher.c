#include "launcher.h"
#include "link.h"
#include "catalog.h"
#include "bsp/esp-bsp.h"
#include "esp_vfs_fat.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include <string.h>

#if CONFIG_BSP_SD_FORMAT_ON_MOUNT_FAIL
#error "The player must never format a microSD card"
#endif
#if CONFIG_FATFS_LFN_NONE
#error "Enable FAT long names with CONFIG_FATFS_LFN_HEAP"
#endif
#if CONFIG_FATFS_VOLUME_COUNT < 2
#error "Reserve one FAT volume each for internal apps and microSD"
#endif
#define INTERNAL "/internal"
#define CARD BSP_SD_MOUNT_POINT "/apps"

enum { PREV = ROWS, NEXT, REFRESH, SOURCE, SHELL, RESUME, BUTTONS };
static lv_obj_t *panel, *notice, *buttons[BUTTONS], *captions[BUTTONS], *heading;
static QueueHandle_t choices;
static bool internal_ready, card_ready, card, waiting;
static unsigned skip;

static void clicked(lv_event_t *event)
{
    if (!waiting) return;
    int which = (intptr_t)lv_event_get_user_data(event);
    if (xQueueSend(choices, &which, 0) == pdTRUE) waiting = false;
}

static lv_obj_t *label(const char *text, int x, int y, unsigned color)
{
    lv_obj_t *obj = lv_label_create(panel);
    lv_label_set_text(obj, text);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    return obj;
}

static void button(int id, const char *text, int x, int y, int w, unsigned color)
{
    lv_obj_t *obj = buttons[id] = lv_button_create(panel);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, 66);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_text_color(obj, lv_color_white(), 0);
    lv_obj_add_event_cb(obj, clicked, LV_EVENT_CLICKED, (void *)(intptr_t)id);
    captions[id] = lv_label_create(obj);
    lv_label_set_text(captions[id], text);
    lv_obj_center(captions[id]);
    lv_obj_add_flag(obj, LV_OBJ_FLAG_HIDDEN);
}

void launcher_setup(void)
{
    choices = xQueueCreate(1, sizeof(int));
    ESP_ERROR_CHECK(choices ? ESP_OK : ESP_ERR_NO_MEM);
    panel = lv_obj_create(lv_screen_active());
    lv_obj_remove_style_all(panel);
    lv_obj_set_size(panel, 1280, 720);
    lv_obj_set_style_bg_color(panel, lv_color_hex(0x101820), 0);
    lv_obj_set_style_bg_opa(panel, LV_OPA_COVER, 0);
    lv_obj_remove_flag(panel, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(panel, LV_OBJ_FLAG_HIDDEN);
    heading = label("xangiOS    /    Apps", 48, 34, 0x68f5d2);
    notice = label("", 48, 88, 0xe8ebf2);
    for (int i = 0; i < ROWS; i++) button(i, "", 48, 148 + i * 78, 896, 0x234057);
    button(PREV, "Previous", 976, 148, 256, 0x255d66);
    button(NEXT, "Next", 976, 226, 256, 0x255d66);
    button(REFRESH, "Refresh", 976, 304, 256, 0x255d66);
    button(SOURCE, "microSD", 976, 382, 256, 0x255d66);
    button(RESUME, "Resume", 976, 460, 256, 0x106655);
    button(SHELL, "Shell", 976, 538, 256, 0x106655);
    label("Hold the top left for 1 second to exit an app. Save before switching.", 48, 646, 0xa8c5cd);
}

void launcher_mount(void)
{
    // The PC owns the FAT volume. Boot and use the shell without probing the SD bus.
    const esp_vfs_fat_mount_config_t config = {.max_files = 4};
    internal_ready = esp_vfs_fat_spiflash_mount_ro(INTERNAL, "apps", &config) == ESP_OK;
}

static void show(int i, bool visible)
{
    if (visible) lv_obj_remove_flag(buttons[i], LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(buttons[i], LV_OBJ_FLAG_HIDDEN);
}

static package_t named(const char *name, char *slug)
{
    char file[NAME_BYTES];
    snprintf(file, sizeof file, "%.32s.bin", name);
    package_t src = {0};
    if (internal_ready) src = catalog_open(INTERNAL, file);
    if (!src.file) {
        if (!card_ready) card_ready = bsp_sdcard_mount() == ESP_OK;
        if (card_ready) src = catalog_open(CARD, file);
    }
    if (src.file) strcpy(slug, name);
    return src;
}

package_t launcher_choose(const char *message, char *name,
                          bool *resume, char slug[NAME_BYTES])
{
    if (*name) {
        *resume = false;
        return named(name, slug);
    }
    for (;;) {
        catalog_t list = {0};
        const char *dir = card ? CARD : INTERNAL;
        bool mounted = card ? card_ready : internal_ready;
        if (!mounted) message = card ? "No microSD. Insert a FAT card and restart."
                                     : "Connect USB to install apps, or choose microSD.";
        else if (!catalog_page(dir, skip, &list)) {
            list.count = 0;
            list.more = false;
            message = card ? "Cannot read /apps. Check the microSD and restart."
                           : "Cannot read internal apps. Install them again over USB.";
        } else if (!list.count && skip) { skip = 0; continue; }
        else if (!list.count) message = card ? "Add XAZ4 .bin files to /apps on the microSD."
                                             : "Connect USB to install apps, or choose microSD.";
        ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
        lv_obj_remove_flag(panel, LV_OBJ_FLAG_HIDDEN);
        lv_label_set_text_fmt(heading, "xangiOS    /    Apps    /    %s    /    %u",
                              card ? "microSD" : "Internal", skip / ROWS + 1);
        lv_label_set_text(captions[SOURCE], card ? "Internal" : "microSD");
        show(SOURCE, true);
        if (message) lv_label_set_text(notice, message);
        else lv_label_set_text(notice, card ? "Choose an app from /apps" : "Choose an installed app");
        for (unsigned i = 0; i < ROWS; i++) {
            show(i, i < list.count);
            if (i < list.count) {
                char *name = list.names[i];
                size_t end = strlen(name) - 4;
                name[end] = 0;
                lv_label_set_text(captions[i], name);
                name[end] = '.';
            }
        }
        show(PREV, skip != 0);
        show(NEXT, list.more);
        show(REFRESH, mounted);
        show(RESUME, *resume);
#ifdef XANG_SHELL
        show(SHELL, true);
#endif
        xQueueReset(choices);
        waiting = true;
        bsp_display_unlock();
        int which;
#ifdef XANG_USB_AGENT
        link_menu();
        while (xQueueReceive(choices, &which, pdMS_TO_TICKS(20)) != pdTRUE) {
            if (!link_open(name)) continue;
            ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
            bool local = !waiting;
            waiting = false;
            bsp_display_unlock();
            if (local) { *name = 0; continue; }
            *resume = false;
            if (!strcmp(name, "-")) return (package_t){0};
            return named(name, slug);
        }
#else
        if (xQueueReceive(choices, &which, portMAX_DELAY) != pdTRUE) continue;
#endif
        message = NULL;
        if (which == SHELL) { *resume = false; return (package_t){0}; }
        if (which == RESUME && *resume) return (package_t){0};
        if (which == SOURCE) {
            card = !card;
            skip = 0;
            if (card && !card_ready) card_ready = bsp_sdcard_mount() == ESP_OK;
        } else if (which == PREV && skip) skip -= ROWS;
        else if (which == NEXT && list.more) skip += ROWS;
        else if (which == REFRESH) skip = 0;
        else if ((unsigned)which < list.count) {
            package_t src = catalog_open(dir, list.names[which]);
            if (src.file) {
                strcpy(slug, list.names[which]);
                slug[strlen(slug) - 4] = 0;
                *resume = false;
                launcher_progress(0);
                return src;
            }
            message = "Cannot open this app. Check the XAZ4 file.";
        }
    }
}

void launcher_progress(unsigned percent)
{
    ESP_ERROR_CHECK(bsp_display_lock(0) ? ESP_OK : ESP_FAIL);
    lv_label_set_text_fmt(notice, "Checking app    %u%%", percent);
    bsp_display_unlock();
}

void launcher_hide(void)
{
    lv_obj_add_flag(panel, LV_OBJ_FLAG_HIDDEN);
}
