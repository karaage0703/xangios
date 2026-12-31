// Single-request xangiOS boot. The board exposes read-only media and an exit register.
#include "layout.h"
#include "../../arch/table_internal.h"

static _Noreturn void stop(unsigned error) {
    __asm__ volatile("dsb sy" ::: "memory");
    *(volatile unsigned *)XOS_STOP = error;
    for (;;)
        __asm__ volatile("wfe");
}
#define REQUIRE(c)                                                                                 \
    do {                                                                                           \
        if (!(c))                                                                                  \
            stop(__LINE__);                                                                        \
    } while (0)

static uintptr_t heap = XOS_HEAP, bank_next = XOS_MEMORY;
static void *allocate(size_t n, size_t bytes) {
    REQUIRE(n && bytes && n <= (XOS_MEMORY - heap) / bytes);
    uintptr_t start = heap;
    heap = (heap + n * bytes + 15) & ~15UL;
    return (void *)start;
}
static void release(void *p) { (void)p; }
static I *allocate_bank(unsigned n) {
    REQUIRE(n <= (XOS_MEDIA - bank_next) / sizeof(I));
    uintptr_t start = bank_next;
    bank_next += (uint64_t)n * sizeof(I);
    return (I *)start;
}
static Buffer image_file(const void *dev, int index) {
    const struct xos_boot *boot = dev;
    REQUIRE(index >= -1 && index < (int)boot->files);
    Buffer b = boot->media[index + 1];
    uintptr_t start = (uintptr_t)b.data;
    REQUIRE(start >= XOS_MEDIA && start < XOS_CEILING && b.bytes <= XOS_CEILING - start);
    return b;
}
static inline int run_slot(const Program *p, I *r) {
    return xos_run_checked((const unsigned char *)p, r);
}
#include "../../arch/banked.h"

// CPU 0 publishes a new generation after all lanes finished the previous
// dispatch. Each lane has private registers and one completion cache line.
enum { REGISTERS = 1024 };
static struct {
    unsigned generation;
    int error;
    I cells[REGISTERS];
} __attribute__((aligned(128))) lane[XOS_MAX_LANES];
static unsigned generation, width;
static const Machine *machine;
static const I *initial;
static I start_pc;
static int run_lane(unsigned n) {
    I *r = lane[n].cells;
    for (unsigned i = 0; i < machine->registers; i++)
        r[i] = initial[i];
    r[LANE] = n;
    r[LANES] = width;
    return clock_lane(machine, r, start_pc, 1);
}
static void worker(unsigned n) {
    unsigned current = 0;
    for (;;) {
        unsigned next;
        while ((next = __atomic_load_n(&generation, __ATOMIC_ACQUIRE)) == current)
            __asm__ volatile("yield");
        current = next;
        lane[n].error = run_lane(n);
        __atomic_store_n(&lane[n].generation, current, __ATOMIC_RELEASE);
    }
}
static struct xos_boot *device;
static int fork_lanes(const Machine *m, I *r, I entry) {
    if (device) {
        for (unsigned i = 0; i < m->registers; ++i)
            device->inputs[i] = r[i];
        device->completed = 0;
        __asm__ volatile("dsb sy" ::: "memory");
        *(volatile unsigned *)XOS_FORK = (unsigned)entry;
        __asm__ volatile("dsb sy" ::: "memory");
        return device->completed == 1 ? 0 : 3;
    }
    unsigned next = __atomic_load_n(&generation, __ATOMIC_RELAXED) + 1;
    machine = m;
    initial = r;
    start_pc = entry;
    __atomic_store_n(&generation, next, __ATOMIC_RELEASE);
    int error = run_lane(0);
    for (unsigned i = 1; i < width; i++) {
        while (__atomic_load_n(&lane[i].generation, __ATOMIC_ACQUIRE) != next)
            __asm__ volatile("yield");
        if (lane[i].error)
            error = lane[i].error;
    }
    return error;
}
void xos_board(struct xos_boot *boot, unsigned cpu, unsigned cpus) {
    REQUIRE((uintptr_t)boot == XOS_MAIL && cpu < cpus && cpus <= XOS_MAX_LANES);
    if (cpu)
        worker(cpu);
    REQUIRE(!xos_start());
    boot->started = 1;
    width = cpus;
    REQUIRE(boot->files <= XOS_MAX_SOURCES);
    Buffer image = image_file(boot, -1);
    REQUIRE(image.bytes >= 24 && word(image.data) == 0x32495358 &&
            word((const byte *)image.data + 20) == boot->files);
    Machine m = open_image(boot, boot->watchdog);
    boot->matched = m.matched;
    if (boot->gpu) {
        REQUIRE(cpus == 1 && m.registers <= XOS_FORK_REGS);
        device = boot;
        boot->gpu = 2;
    }
    REQUIRE(m.registers <= REGISTERS && (uintptr_t)m.bank[0].ram == XOS_MEMORY);
    I *r = allocate(m.registers, sizeof(I));
    r[LANES] = 1;
    r[MODE] = boot->regs[MODE];
    r[REQUEST] = boot->regs[REQUEST];
    r[LIMIT] = boot->regs[LIMIT];
    r[SIZE] = boot->regs[SIZE];
    r[MODEL_SIZE] = boot->regs[MODEL_SIZE];
    REQUIRE((unsigned)r[MODE] <= 3 && (unsigned)r[SIZE] <= m.bank[0].size &&
            (unsigned)r[MODEL_SIZE] <= 128 && (unsigned)r[MODEL_SIZE] <= m.bank[2].size);
    for (int i = 0; i < r[MODEL_SIZE]; i++)
        m.bank[2].ram[i] = boot->name[i];
    int error = clock_lane(&m, r, 0, 0);
    if (error)
        stop(error);
    REQUIRE((unsigned)r[RESULT] <= m.bank[1].size);
    boot->regs[REQUEST] = r[REQUEST];
    boot->regs[RESULT] = r[RESULT];
    boot->regs[SCORE] = r[SCORE];
    boot->output = (uintptr_t)m.bank[1].ram;
    boot->finished = 1;
    stop(0);
}
