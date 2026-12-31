// Development PC wiring for checked SUBLEQ programs and memory ports.
#include "io.h"
#ifdef XOS_GPU
#include "gpu.h"
#else
#include <omp.h>
#endif

#ifdef ARM_LOOP
extern int xos_run_checked(const unsigned char *, I *);
static inline int run_slot(const Program *p, I *c) {
    return xos_run_checked((const unsigned char *)p, c);
}
#else
static inline int run_slot(const Program *p, I *c) {
    for (unsigned pc = 0; pc < p->n;) {
        Op op = p->ops[pc];
        I v;
        if (__builtin_sub_overflow(c[op.b], c[op.a], &v))
            return 1;
        c[op.b] = v;
        pc = v <= 0 ? op.jump : pc + 1;
    }
    return 0;
}
#endif

static void *allocate(size_t n, size_t size) { return calloc(n, size); }
static void release(void *memory) { free(memory); }
static I *allocate_bank(unsigned n) { return calloc(n, sizeof(I)); }
#include "../../../adapters/arch/banked.h"

static int fork_lanes(const Machine *m, I *r, I entry) {
#ifdef XOS_GPU
    return gpu_launch(m, r, entry);
#else
    int fault = 0;
    if (getenv("TRACE"))
        fprintf(stderr, "dispatch %d\n", entry);
#pragma omp parallel reduction(max : fault)
    {
        I local[m->registers];
        memcpy(local, r, sizeof local);
        local[LANE] = omp_get_thread_num();
        local[LANES] = omp_get_num_threads();
        fault = clock_lane(m, local, entry, 1);
    }

    return fault;
#endif
}

int main(int argc, char **argv) {
    usage(argc, argv);
    Machine m = open_image(argv[1], block_limit());
    if (getenv("TRACE"))
        fprintf(stderr, "%u predecoded pairs\n", m.matched);
    I *r = calloc(m.registers, sizeof(I));
    REQUIRE(r);
    read_request(argv, argc, r, m.bank[0].ram, m.bank[0].size, m.bank[2].ram, m.bank[2].size);
#ifdef XOS_GPU
    const char *lanes = getenv("XOS_GPU_LANES");
    REQUIRE(!gpu_start(&m, lanes ? number(lanes) : XOS_GPU_DEFAULT));
#endif
    int error = clock_lane(&m, r, 0, 0);
#ifdef XOS_GPU
    if (getenv("TRACE"))
        gpu_report();
#endif
    if (error) {
        fprintf(stderr, "%s\n", error == 4 ? "watchdog limit exceeded" : "program rejected");
        return error;
    }
    return response(r, m.bank[1].ram, m.bank[1].size, number(argv[3]));
}
