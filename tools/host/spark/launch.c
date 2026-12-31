// Linux transports a request to a private Arm64 VM. The guest interprets
// both the boot table and the installed model. No inference fallback here.
#define _GNU_SOURCE
#include "kvm.h"
#ifdef XOS_GPU
#include "device.h"
#endif
#if defined(XOS_GPU) && defined(XOS_PREDECODE)
#define XOS_RESIDENT
#endif
#include "../inference/io.h"
#include "../../../adapters/boards/spark/layout.h"

static unsigned setting(const char *key, unsigned fallback, unsigned bound) {
    const char *value = getenv(key);
    unsigned n = value ? (unsigned)number(value) : fallback;
    REQUIRE(n && n <= bound);
    return n;
}
int main(int argc, char **argv) {
    usage(argc, argv);
    char path[4096];
    REQUIRE(snprintf(path, sizeof(path), "%s/xos.bin", argv[1]) < (int)sizeof(path));
    Buffer firmware = file(path, NULL);
    unsigned resident = 0;
    unsigned capacity = 0;
    if (getenv("XOS_RESIDENT_MIB")) {
#ifdef XOS_RESIDENT
        REQUIRE(!strcmp(argv[2], "text"));
        resident = setting("XOS_RESIDENT_MIB", 0, INT_MAX);
#else
        REQUIRE(0 && "resident mode needs a predecoded GPU image");
#endif
    }
    REQUIRE(firmware.bytes <= 0x200000);
    size_t ram_size = XOS_MEDIA - XOS_ENTRY;
    unsigned char *ram = mmap(NULL, ram_size, PROT_READ | PROT_WRITE,
                              MAP_ANONYMOUS | MAP_PRIVATE | MAP_NORESERVE, -1, 0);
    REQUIRE(ram != MAP_FAILED);
    // Avoid materializing the sparse guest address space in crash reports.
    REQUIRE(!madvise(ram, ram_size, MADV_DONTDUMP));
    memcpy(ram, firmware.data, firmware.bytes);
    __builtin___clear_cache((char *)ram, (char *)ram + firmware.bytes);
    struct xos_boot *boot = (void *)(ram + (XOS_MAIL - XOS_ENTRY));
    boot->watchdog = block_limit();
    struct xos_region regions[XOS_MAX_SOURCES + 2] = {{ram, XOS_ENTRY, ram_size, 0}};
    uint64_t base = XOS_MEDIA;
#ifdef XOS_GPU
    Buffer files[XOS_MAX_SOURCES + 1];
#endif
    int direct[XOS_MAX_SOURCES];
    long page = sysconf(_SC_PAGESIZE);
    REQUIRE(page > 0);
    for (unsigned i = 0; i <= boot->files; i++) {
        Buffer f = open_source(argv[1], (int)i - 1, resident && i ? &direct[i - 1] : NULL);
#ifdef XOS_GPU
        files[i] = f;
#endif
        if (!i) {
            REQUIRE(f.bytes >= 24 && !memcmp(f.data, "XSI2", 4));
            memcpy(&boot->files, (const char *)f.data + 20, 4);
            REQUIRE(boot->files <= XOS_MAX_SOURCES);
        }
        REQUIRE(f.bytes <= XOS_CEILING - base);
        uint64_t rounded = (f.bytes + page - 1) & ~((uint64_t)page - 1);
        regions[i + 1] = (struct xos_region){(void *)f.data, base, rounded, 1};
        boot->media[i] = (Buffer){(const void *)base, f.bytes};
        base += rounded;
    }
    I *input = (void *)(ram + (XOS_MEMORY - XOS_ENTRY));
    if (resident)
        request_header(argv, argc, boot->regs, boot->name, 128);
    else
        read_request(argv, argc, boot->regs, input, INT_MAX, boot->name, 128);
#ifdef XOS_GPU
    unsigned cpus = setting("XOS_CPUS", 1, 1);
    boot->gpu = 1;
    xos_attach(boot, ram, files, setting("XOS_GPU_LANES", XOS_GPU_DEFAULT, XOS_GPU_MAX));
#else
    long online = sysconf(_SC_NPROCESSORS_ONLN);
    unsigned cpus = setting("XOS_CPUS", online > 0 && online < 16 ? online : 16, XOS_MAX_LANES);
#endif
    unsigned timeout = setting("XOS_TIMEOUT", 1800, 86400);
    const struct xos_boot empty = *boot;
#ifdef XOS_RESIDENT
    if (resident) {
        capacity = gpu_prepare(files + 1, direct, boot->files, (size_t)resident << 20);
        REQUIRE(capacity);
        for (unsigned i = 0; i < boot->files; i++)
            close(direct[i]);
        REQUIRE(fwrite("XSR1", 1, 4, stdout) == 4 && !fflush(stdout));
    }
#endif
    for (;;) {
        if (resident) {
            uint32_t size;
            REQUIRE(fread(&size, sizeof size, 1, stdin) == 1);
            if (!size)
                return 0;
            REQUIRE(size <= capacity);
            for (unsigned i = 0; i < size; i++) {
                int c = getchar();
                REQUIRE(c != EOF);
                input[i] = c;
            }
            boot->regs[SIZE] = size;
        }
#ifdef XOS_GPU
        if (getenv("TRACE"))
            gpu_begin_request();
#endif
        if (xos_kvm(regions, boot->files + 2, XOS_ENTRY, XOS_MAIL, cpus, timeout)) {
            fprintf(stderr, "xangiOS boot=%u, no answer\n", boot->started);
            return 3;
        }
#ifdef XOS_GPU
        REQUIRE(boot->gpu == 2);
        if (getenv("TRACE"))
            gpu_report();
#endif
        uint64_t address = boot->output;
        REQUIRE(boot->started == 1 && boot->finished == 1 && address >= XOS_MEMORY &&
                address < XOS_MEDIA && !(address & 3) && boot->regs[RESULT] >= 0 &&
                (uint64_t)boot->regs[RESULT] <= (XOS_MEDIA - address) / sizeof(I));
        if (getenv("TRACE"))
            fprintf(stderr, "xangiOS core and XSQT completed on %u vCPU(s), %u predecoded pairs\n",
                    cpus, boot->matched);
        if (resident)
            REQUIRE(fwrite(&boot->regs[RESULT], sizeof(I), 1, stdout) == 1);
        int status = response(boot->regs, (const I *)(ram + (address - XOS_ENTRY)),
                              boot->regs[RESULT], number(argv[3]));
        if (status || !resident)
            return status;
        // KVM has released every vCPU. Discard *all* private guest pages
        // before reading another request, including tokens, KV and scratch.
        REQUIRE(!madvise(ram, ram_size, MADV_DONTNEED));
        memcpy(ram, firmware.data, firmware.bytes);
        __builtin___clear_cache((char *)ram, (char *)ram + firmware.bytes);
        *boot = empty;
    }
}
