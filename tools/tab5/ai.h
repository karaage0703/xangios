#pragma once
#include "ports.h"
#include <stdbool.h>
#include <stddef.h>

// Word layout shared with tools.xang.ai_panel.
enum { AI_STATE, AI_PROVIDER, AI_SERIAL, AI_COUNT, AI_EVENT, AI_ARG, AI_VALUE, AI_LENGTH, AI_ACTION };
enum { AI_EDIT, AI_WAIT, AI_ANSWER, AI_ERROR };
enum { AI_SELECT = 1, AI_SEND, AI_RECEIVE, AI_RESET, AI_IO_ERROR, AI_PARSE };
enum { AI_TRANSMIT = 1, AI_DISPLAY };
enum { AI_LLAMA = 4 };
enum { AI_REQUEST_SIZE = 1056, AI_RESPONSE_SIZE = 8208 };

struct ai_reader {
    char line[AI_RESPONSE_SIZE];
    size_t used;
    char text[4097];
    int id, status, length;
};

bool ai_event(xos_cell ram[24], int event, int arg, int value, int length);
size_t ai_request(char out[AI_REQUEST_SIZE], xos_cell ram[24], const char *question, int count);
bool ai_read(struct ai_reader *reader, unsigned char byte);
