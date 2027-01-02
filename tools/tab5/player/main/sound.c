#include "runner.h"
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

#include <string.h>

enum { RATE = 48000, BLOCK = 240, VOICES = 4, CODEC_VOLUME = 50 };
typedef struct {
    const int16_t *pcm;
    SemaphoreHandle_t drained;
    int hz, volume, frames, pos, phase;
} voice_t;
static QueueHandle_t tones;

static int sample(voice_t *v)
{
    int i = v->pos++;
    if (v->pcm) {
        // Three output frames per source sample. Hold the last endpoint.
        int a = v->pcm[i / 3];
        int b = i / 3 + 1 < v->frames / 3 ? v->pcm[i / 3 + 1] : a;
        // Interpolation has denominator 3. Scale full volume to 1/6.
        return (3 * a + (b - a) * (i % 3)) * v->volume / 1800;
    }
    int edge = i < v->frames / 2 ? i : v->frames - i - 1;
    int wave = (v->phase < RATE / 2 ? v->phase : RATE - v->phase) - RATE / 4;
    int value = wave * v->volume / 200;
    v->phase = (v->phase + v->hz) % RATE;
    return edge < BLOCK ? value * edge / BLOCK : value;
}

static int mix(voice_t *voices, int *count, int16_t *samples)
{
    // At most four peaks of 6000, safely within signed 16-bit range.
    int n = 0;
    while (n < BLOCK && *count) {
        int value = 0, live = 0;
        for (int i = 0; i < *count; i++) {
            value += sample(&voices[i]);
            if (voices[i].pos < voices[i].frames) {
                if (live != i) voices[live] = voices[i];
                live++;
            }
        }
        *count = live;
        samples[2*n] = samples[2*n+1] = value;
        n++;
    }
    return n;
}

static void sound_task(void *arg)
{
    (void)arg;
    // BSP speaker init starts the default 48 kHz I2S duplex channels.
    esp_codec_dev_handle_t speaker = bsp_audio_codec_speaker_init();
    esp_codec_dev_sample_info_t format = {.sample_rate = RATE, .channel = 2, .bits_per_sample = 16};
    int status = speaker ? esp_codec_dev_open(speaker, &format) : ESP_FAIL;
    if (status == ESP_CODEC_DEV_OK)
        status = esp_codec_dev_set_out_vol(speaker, CODEC_VOLUME);
    voice_t voices[VOICES], next;
    int16_t samples[BLOCK * 2];
    int count = 0;
    for (;;) {
        // Check commands every 5 ms of audio. New events replace the oldest voice.
        while (xQueueReceive(tones, &next, count ? 0 : portMAX_DELAY) == pdTRUE) {
            if (!next.volume) {
                count = 0;
                if (next.drained) xSemaphoreGive(next.drained);
                continue;
            }
            if (count == VOICES) {
                count--;
                memmove(voices, voices + 1, count * sizeof(*voices));
            }
            voices[count++] = next;
        }
        if (!count) continue;
        voice_t newest = voices[count - 1];
        int n = mix(voices, &count, samples);
        int err = status == ESP_CODEC_DEV_OK ?
            esp_codec_dev_write(speaker, samples, n * 2 * sizeof(*samples)) : status;
        if (err != ESP_CODEC_DEV_OK) {
            ESP_LOGE("xang", "sound failed error=%d", err);
            count = 0;
        } else if (!newest.pos && newest.pcm) {
            ESP_LOGI("xang", "sound ok samples=%d volume=%d", newest.frames / 3, newest.volume);
        } else if (!newest.pos) {
            ESP_LOGI("xang", "sound ok hz=%d ms=%d volume=%d", newest.hz,
                     newest.frames / (RATE / 1000), newest.volume);
        }
    }
}

void play_sound(int hz, int ms, int volume)
{
    if (volume <= 0) {
        if (tones) {
            voice_t stop = {0};
            xQueueReset(tones);
            xQueueSend(tones, &stop, 0);
        }
        return;
    }
    voice_t voice = {.volume = volume > 100 ? 100 : volume};
    if (hz < 0) {
        const sound_clip_t *clip = sound_clip(hz);
        if (!clip) return;
        voice.pcm = clip->pcm;
        voice.frames = clip->count * 3;
    } else {
        if (!hz || ms <= 0) return;
        voice.hz = hz > 12000 ? 12000 : hz;
        voice.frames = (ms > 2000 ? 2000 : ms) * (RATE / 1000);
    }
    if (!tones) {
        tones = xQueueCreate(VOICES + 1, sizeof(voice_t));
        if (!tones || xTaskCreate(sound_task, "xang_audio", 8192, NULL, 4, NULL) != pdPASS) {
            if (tones) vQueueDelete(tones);
            tones = NULL;
            ESP_LOGE("xang", "sound task allocation failed");
            return;
        }
    }
    if (xQueueSend(tones, &voice, 0) != pdTRUE)
        ESP_LOGW("xang", "sound queue full");
}

// The main task owns the image. Wait for the consumer to drop every PCM
// pointer before freeing it; resetting the pending queue alone is insufficient.
void sound_drain(void)
{
    if (!tones) return;
    static SemaphoreHandle_t ack;
    if (!ack) ack = xSemaphoreCreateBinary();
    ESP_ERROR_CHECK(ack ? ESP_OK : ESP_ERR_NO_MEM);
    voice_t stop = {.drained = ack};
    xQueueReset(tones);
    ESP_ERROR_CHECK(xQueueSend(tones, &stop, portMAX_DELAY) == pdTRUE ? ESP_OK : ESP_FAIL);
    ESP_ERROR_CHECK(xSemaphoreTake(ack, portMAX_DELAY) == pdTRUE ? ESP_OK : ESP_FAIL);
}
