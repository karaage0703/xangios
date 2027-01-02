#pragma once
#include "runner.h"

// USB is optional. The player task owns the USB reader.
typedef bool (*link_event_t)(input_t);
void link_press(void);
void link_release(void);
void link_reset_input(void);
bool link_open(char *name);
void link_menu(void);
bool link_active(void);
bool link_install(void);
bool link_announce(const char *slug);
bool link_begin(bool screen_only, link_event_t event);
typedef enum { AI_IDLE, AI_WAITING, AI_RUNNING, AI_FAILED, AI_STOPPED } link_status_t;
link_status_t link_status(void);
void link_restored(void);
void link_end(void);
bool link_stop(bool failed, link_event_t event);
bool link_poll(link_event_t event);
