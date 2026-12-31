#ifndef XOS_BANK_TYPES_H
#define XOS_BANK_TYPES_H
#include "bank_io.h"

typedef struct {
    I reg, port, address;
} Pin;

typedef struct Machine Machine;
// Compact IDs, never CPU function addresses, can cross an execution boundary.
typedef unsigned Pair;

typedef struct {
    const Program *code;
    const Pin *in, *out;
    I base, next, fork, inputs, outputs;
    Pair pair;
    unsigned unrolled;
} Block;

typedef struct {
    unsigned size;
    I *ram;
    const I *rom;
    const uint16_t *medium;
} Port;

struct Machine {
    unsigned count, registers, ports, matched;
    Block *blocks;
    Port *bank;
    uint64_t watchdog;
};

#endif
