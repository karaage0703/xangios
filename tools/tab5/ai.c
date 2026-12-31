#include "ai.h"
#include <stdint.h>
#include <string.h>

extern const unsigned char ai_image[], ai_end[];

// The display lock serializes the callbacks. Only successful frames are
// copied out of this private workspace. One word carries one USB byte.
enum { DATA = 24, WIRE = DATA + 512, FUEL = 400000 };
static xos_cell work[DATA + AI_RESPONSE_SIZE];

static bool transfer(size_t words)
{
    return xos_transfer_work(ai_image, (uintptr_t)ai_end - (uintptr_t)ai_image,
                             work, words, FUEL) == XOS_TRANSFER_OK;
}

bool ai_event(xos_cell ram[24], int event, int arg, int value, int length)
{
    ram[AI_EVENT] = event;
    ram[AI_ARG] = arg;
    ram[AI_VALUE] = value;
    ram[AI_LENGTH] = length;
    ram[AI_ACTION] = 0;
    memcpy(work, ram, DATA * sizeof(*work));
    if (!transfer(DATA)) return false;
    memcpy(ram, work, DATA * sizeof(*work));
    return true;
}

size_t ai_request(char out[AI_REQUEST_SIZE], xos_cell ram[24], const char *question, int count)
{
    ram[AI_ACTION] = 0;
    size_t n = strlen(question);
    if (n > WIRE - DATA) return 0;
    memcpy(work, ram, DATA * sizeof(*work));
    work[AI_EVENT] = AI_SEND;
    work[AI_VALUE] = count;
    work[AI_LENGTH] = (int)n;
    for (size_t i = 0; i < n; ++i) work[DATA + i] = (unsigned char)question[i];
    if (!transfer(WIRE + AI_REQUEST_SIZE) || work[AI_ACTION] != AI_TRANSMIT ||
        (unsigned)work[AI_LENGTH] >= AI_REQUEST_SIZE) return 0;
    n = work[AI_LENGTH];
    for (size_t i = 0; i < n; ++i) out[i] = (char)work[WIRE + i];
    out[n] = 0;
    memcpy(ram, work, DATA * sizeof(*work));
    return n;
}

bool ai_read(struct ai_reader *r, unsigned char byte)
{
    if (byte != '\n') {
        // Saturate on overflow. Never interpret a suffix as a new frame.
        if (r->used < sizeof r->line) r->line[r->used++] = byte;
        return false;
    }
    size_t n = r->used;
    r->used = 0;
    if (n >= sizeof r->line) return false;
    memset(work, 0, DATA * sizeof(*work));
    work[AI_EVENT] = AI_PARSE;
    work[AI_LENGTH] = (int)n;
    for (size_t i = 0; i < n; ++i) work[DATA + i] = (unsigned char)r->line[i];
    if (!transfer(DATA + n) || (unsigned)work[AI_LENGTH] >= sizeof r->text) return false;
    r->id = work[AI_ARG];
    r->status = work[AI_VALUE];
    r->length = work[AI_LENGTH];
    for (int i = 0; i < r->length; ++i) r->text[i] = (char)work[DATA + i];
    r->text[r->length] = 0;
    return true;
}
