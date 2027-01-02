#include "runner.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_rom_crc.h"
#ifndef XANG_REPLAY
#include "miniz.h"
#include "nvs_flash.h"
#endif

enum { RAM_BYTES = CELLS * sizeof(xos_cell) };

#ifdef XANG_REPLAY
bool snapshot(uint32_t crc, bool save)
{
    static xos_cell *copy;
    static uint32_t owner;
    if (save) {
        if (!copy) copy = heap_caps_malloc(RAM_BYTES, MALLOC_CAP_SPIRAM);
        if (!copy) return false;
        memcpy(copy, ram, RAM_BYTES);
        owner = crc;
    } else {
        if (!copy || owner != crc) return false;
        memcpy(ram, copy, RAM_BYTES);
    }
    return true;
}
#else
typedef struct {
    uint32_t version, owner, checksum;
    uint8_t stream[RAM_BYTES + 1024];
} record_t;

static esp_err_t store(nvs_handle_t handle, const char *key, uint32_t crc, record_t *record)
{
    tdefl_compressor *encoder = heap_caps_malloc(sizeof(*encoder), MALLOC_CAP_SPIRAM);
    if (!encoder) return ESP_ERR_NO_MEM;
    size_t in = RAM_BYTES, out = sizeof(record->stream);
    bool ok = tdefl_init(encoder, NULL, NULL, TDEFL_WRITE_ZLIB_HEADER |
                         TDEFL_DEFAULT_MAX_PROBES) == TDEFL_STATUS_OKAY &&
              tdefl_compress(encoder, ram, &in, record->stream, &out,
                             TDEFL_FINISH) == TDEFL_STATUS_DONE && in == RAM_BYTES;
    free(encoder);
    if (!ok) return ESP_FAIL;
    record->version = 1;
    record->owner = crc;
    record->checksum = esp_rom_crc32_le(0, (const uint8_t *)ram, RAM_BYTES);
    esp_err_t err = nvs_set_blob(handle, key, record, offsetof(record_t, stream) + out);
    return err == ESP_OK ? nvs_commit(handle) : err;
}

static esp_err_t restore(nvs_handle_t handle, const char *key, uint32_t crc, record_t *record)
{
    size_t size = sizeof(*record);
    esp_err_t err = nvs_get_blob(handle, key, record, &size);
    if (err != ESP_OK) return err;
    if (size <= offsetof(record_t, stream) || record->version != 1 || record->owner != crc)
        return ESP_ERR_INVALID_RESPONSE;
    uint8_t *tmp = heap_caps_malloc(RAM_BYTES, MALLOC_CAP_SPIRAM);
    if (!tmp) return ESP_ERR_NO_MEM;
    if (tinfl_decompress_mem_to_mem(tmp, RAM_BYTES, record->stream,
            size - offsetof(record_t, stream), TINFL_FLAG_PARSE_ZLIB_HEADER) == RAM_BYTES &&
            esp_rom_crc32_le(0, tmp, RAM_BYTES) == record->checksum)
        memcpy(ram, tmp, RAM_BYTES);
    else
        err = ESP_ERR_INVALID_CRC;
    free(tmp);
    return err;
}

bool snapshot(uint32_t crc, bool save)
{
    char key[10];
    snprintf(key, sizeof(key), "s%08x", (unsigned)crc);
    nvs_handle_t handle;
    // Never erase or reformat the shared partition on failure.
    esp_err_t err = nvs_flash_init();
    if (err == ESP_OK)
        err = nvs_open("xang_player", save ? NVS_READWRITE : NVS_READONLY, &handle);
    if (err == ESP_OK) {
        record_t *record = heap_caps_malloc(sizeof(*record), MALLOC_CAP_SPIRAM);
        if (!record) err = ESP_ERR_NO_MEM;
        else if (save) err = store(handle, key, crc, record);
        else err = restore(handle, key, crc, record);
        free(record);
        nvs_close(handle);
    }
    if (err != ESP_OK)
        ESP_LOGE("xang", "%s %s failed: %s", save ? "save" : "load", key, esp_err_to_name(err));
    return err == ESP_OK;
}
#endif
