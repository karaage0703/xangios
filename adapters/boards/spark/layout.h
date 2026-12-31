#ifndef XOS_SPARK_LAYOUT_H
#define XOS_SPARK_LAYOUT_H
#define XOS_ENTRY 0x40000000
#define XOS_MAIL 0x40400000
#define XOS_STOP 0x10000000
#define XOS_FORK 0x10000008
#define XOS_FORK_REGS 256
#define XOS_MAX_LANES 20
#define XOS_STACK_SHIFT 16
#ifndef __ASSEMBLER__
#include "../../arch/bank_io.h"
#define XOS_HEAP 0x40500000UL
#define XOS_MEMORY 0x80000000UL
#define XOS_MEDIA 0x1080000000UL
#define XOS_CEILING (1UL << 39)
#define XOS_MAX_SOURCES 128
struct xos_boot {
    uint64_t watchdog;
    unsigned files;
    I regs[57], name[128];
    Buffer media[XOS_MAX_SOURCES + 1];
    uint64_t output;
    unsigned started, finished, matched;
    unsigned gpu, completed;
    I inputs[XOS_FORK_REGS];
};
_Static_assert(sizeof(struct xos_boot) < 65536, "boot page");
#endif
#endif
