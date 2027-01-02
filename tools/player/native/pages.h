#pragma once
#include "runner.h"
#include <stdio.h>

// Exactly one backing store. Replay fixtures can live in read-only flash.
// Keep the source open and unchanged while the single player uses it.
typedef struct {
    FILE *file;
    const void *memory;
    size_t bytes;
} package_t;
typedef uint32_t (*package_crc_t)(uint32_t, const uint8_t *, size_t);
typedef bool (*inflate_stream_t)(void *, size_t, const void *, size_t);

// Reject invalid dimensions, sizes and directory bounds before allocating.
// load_package copies and checks every offset before following any of them.
size_t package_workspace(package_t source);
// Scratch may reuse the arena before load. CRC covers the stored bytes.
bool package_crc(package_t source, void *scratch, package_crc_t update, uint32_t *crc);
// Keep arena and CELLS words of ram alive. The decompressor must check
// the zlib checksum, exact output length and exact input consumption.
bool load_package(package_t source, void *arena, size_t capacity, inflate_stream_t unpack);
unsigned pages_loaded(void);
unsigned pages_capacity(void);
