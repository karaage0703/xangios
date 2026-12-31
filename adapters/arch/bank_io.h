/* Word/byte transport shared by arm64 boot and the development machine. */
#ifndef XOS_BANK_IO_H
#define XOS_BANK_IO_H
#include <stdint.h>
#include <stddef.h>
typedef int32_t I;
typedef struct {
    uint16_t a, b, jump;
} Op;
typedef struct {
    unsigned n;
    Op ops[];
} Program;
typedef struct {
    const void *data;
    size_t bytes;
} Buffer;
enum { LANE = 48, LANES, MODE, REQUEST, LIMIT, SIZE, RESULT, SCORE, MODEL_SIZE };
enum { HALT = -1, VALUE = -1, REGISTER = -2 };

#endif
