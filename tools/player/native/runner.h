#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "ports.h"

enum { CELLS = 16384 };
extern int screen_w, screen_h;
typedef struct { int kind, x, y, sx, sy; } input_t;
extern xos_cell *ram;
extern bool frame_changed;
extern uint16_t *layer_cache;
// Indexed XAR2 backend. read() returns aligned bytes valid until its next
// call or NULL, with scratch large enough for exactly the requested span.
// module is an independent 393236-byte (largest padded XSQT) work buffer.
typedef const uint32_t *(*image_read_t)(uint32_t at, uint32_t bytes, uint32_t *scratch);
bool load_index(const uint32_t *data, size_t prefix, size_t bytes, uint32_t width,
                uint32_t height, image_read_t read, uint32_t *module);
bool run_event(input_t input, uint16_t *pixels);
extern uint32_t image_crc;
uint32_t ram_hash(void);
// Parse one event from a NUL-terminated replay, advancing on success.
bool replay_next(const char **cursor, input_t *input);

// Negative sound selectors address 16 kHz mono PCM in the live image.
typedef struct { const int16_t *pcm; int count; } sound_clip_t;
const sound_clip_t *sound_clip(int selector);

// Provided by the platform. Volume zero stops all voices, including queued ones.
void runner_error(const char *format, ...);
bool snapshot(uint32_t image_crc, bool save);
void play_sound(int hz, int ms, int volume);
