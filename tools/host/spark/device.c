// Development KVM adapter. Only an entry PC and fixed mailbox cells cross
// the boundary. No address from a running guest becomes a host pointer.
#include "device.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

#define REQUIRE(c)                                                                                 \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            fprintf(stderr, "GPU setup rejected at %d\n", __LINE__);                               \
            exit(2);                                                                               \
        }                                                                                          \
    } while (0)
static struct xos_boot *mailbox;
static Machine machine;
static unsigned char *storage;
static uint64_t cursor;
static void *allocate(size_t n, size_t size) { return calloc(n, size); }
static void release(void *p) { free(p); }
static I *allocate_bank(unsigned n) {
    REQUIRE(n && n <= (XOS_MEDIA - cursor) / sizeof(I));
    I *p = (I *)(storage + (cursor - XOS_ENTRY));
    cursor += n * sizeof(I);
    return p;
}
// Called only before starting KVM, using the host's original file mappings.
static Buffer image_file(const void *data, int index) {
    const Buffer *files = data;
    REQUIRE(index >= -1 && index < (int)mailbox->files);
    return files[index + 1];
}
#define XOS_LOADER_ONLY
#include "../../../adapters/arch/banked.h"

void xos_attach(struct xos_boot *boot, unsigned char *ram, const Buffer *files, unsigned lanes) {
    mailbox = boot;
    storage = ram;
    cursor = XOS_MEMORY;
    machine = open_image(files, boot->watchdog);
    REQUIRE(machine.registers <= XOS_FORK_REGS && !gpu_start(&machine, lanes));
}
int xos_dispatch(I entry) {
    if (!mailbox || mailbox->completed || gpu_launch(&machine, mailbox->inputs, entry)) {
        fprintf(stderr, "GPU dispatch rejected\n");
        return 1;
    }
    mailbox->completed = 1;
    return 0;
}
