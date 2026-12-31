#ifndef XOS_SPARK_KVM_H
#define XOS_SPARK_KVM_H

#include <stdint.h>

struct xos_region {
    void *memory;
    uint64_t base;
    uint64_t size;
    int readonly;
};

// Caller owns page-aligned RAM until return. Reserve SIGURG during the call.
// All CPUs enter EL1h at entry with x0=arg, x1=index, x2=cpus.
// Only a zero word written by CPU 0 to 0x10000000 returns success (0).
int xos_kvm(const struct xos_region *regions, unsigned count, uint64_t entry, uint64_t arg,
            unsigned cpus, unsigned timeout_seconds);

#endif
