/* Development CLI only. These routines do not run in the guest. */
#ifndef XOS_INFERENCE_IO_H
#define XOS_INFERENCE_IO_H
#include "../../../adapters/arch/bank_io.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define REQUIRE(x)                                                                                 \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            fprintf(stderr, "rejected at line %d\n", __LINE__);                                    \
            exit(2);                                                                               \
        }                                                                                          \
    } while (0)
static Buffer file(const char *path, int *retained) {
    int flags = O_RDONLY;
#ifdef XOS_RESIDENT
    if (retained)
        flags |= O_DIRECT;
#endif
    int fd = open(path, flags);
    struct stat s;
    REQUIRE(fd >= 0 && !fstat(fd, &s) && s.st_size > 0);
    void *p = mmap(NULL, s.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (retained)
        *retained = fd;
    else
        close(fd);
    REQUIRE(p != MAP_FAILED);
    return (Buffer){p, (size_t)s.st_size};
}
static Buffer open_source(const void *location, int n, int *retained) {
    const char *dir = location;
    char path[4096];
    if (n < 0)
        REQUIRE(snprintf(path, sizeof path, "%s/program.xsi", dir) < (int)sizeof path);
    else
        REQUIRE(snprintf(path, sizeof path, "%s/source-%d", dir, n) < (int)sizeof path);
    Buffer image = file(path, retained);
#ifdef XOS_GPU
    // Keep the small instruction table, pins and ROM in anonymous memory too.
    // A Spark memory slot needs page alignment, including its final page.
    if (n < 0) {
        void *p =
            mmap(NULL, image.bytes, PROT_READ | PROT_WRITE, MAP_ANONYMOUS | MAP_PRIVATE, -1, 0);
        REQUIRE(p != MAP_FAILED);
        memcpy(p, image.data, image.bytes);
        REQUIRE(!mprotect(p, image.bytes, PROT_READ));
        REQUIRE(!munmap((void *)image.data, image.bytes));
        image.data = p;
    }
#endif
    return image;
}

#ifndef XOS_RESIDENT
static inline Buffer image_file(const void *location, int n) {
    return open_source(location, n, NULL);
}
#endif

static I number(const char *s) {
    char *end;
    errno = 0;
    long v = strtol(s, &end, 10);
    REQUIRE(!errno && *s && !*end && v >= INT_MIN && v <= INT_MAX);
    return (I)v;
}

static void usage(int argc, char **argv) {
    const uint16_t one = 1;
    REQUIRE(*(const unsigned char *)&one);
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        puts("cpu IMAGE {ids|text|encode|decode} COUNT {LIMIT|auto} [MODEL]\n"
             "stdin: comma-separated IDs for ids/decode, UTF-8 for text/encode.\n"
             "encode/decode ignore COUNT and LIMIT. ids prints IDs then the final Q16 score.");
#ifdef XOS_RESIDENT
        puts("XOS_RESIDENT_MIB=N: Spark GPU text session, XSR1 readiness, little-endian"
             " uint32 byte lengths, zero input ends session.");
#endif
        exit(0);
    }
    REQUIRE(argc >= 5 && argc <= 6);
}
static void request_header(char **argv, int argc, I *r, I *name, unsigned name_words) {
    r[LANES] = 1;
    const char *modes[] = {"ids", "text", "encode", "decode"};
    int mode = 0;
    while (mode < 4 && strcmp(argv[2], modes[mode]))
        mode++;
    REQUIRE(mode < 4);
    r[MODE] = mode;
    r[REQUEST] = number(argv[3]);
    r[LIMIT] = !strcmp(argv[4], "auto") ? -1 : number(argv[4]);
    REQUIRE(!strcmp(argv[4], "auto") || r[LIMIT] >= 0);
    const unsigned char *model = (const unsigned char *)(argc == 6 ? argv[5] : "auto");
    for (; *model; model++) {
        REQUIRE((unsigned)r[MODEL_SIZE] < name_words);
        name[r[MODEL_SIZE]++] = *model;
    }
}
static void read_request(char **argv, int argc, I *r, I *input, unsigned capacity_words, I *name,
                         unsigned name_words) {
    request_header(argv, argc, r, name, name_words);
    I mode = r[MODE];
    // The transport only converts byte or signed decimal word streams.
    if (mode == 0 || mode == 3) {
        char *line = NULL, *cur, *end;
        size_t capacity = 0;
        ssize_t n = getline(&line, &capacity, stdin);
        REQUIRE(n > 0 && strlen(line) == (size_t)n && fgetc(stdin) == EOF);
        while (n && (line[n - 1] == '\r' || line[n - 1] == '\n'))
            line[--n] = 0;
        for (cur = line;; cur = end + 1) {
            errno = 0;
            long v = strtol(cur, &end, 10);
            REQUIRE(end > cur && !errno && v >= INT_MIN && v <= INT_MAX &&
                    (unsigned)r[SIZE] < capacity_words);
            input[r[SIZE]++] = (I)v;
            if (!*end)
                break;
            REQUIRE(*end == ',');
        }
        free(line);
    } else {
        int c;
        while ((c = getchar()) != EOF) {
            REQUIRE((unsigned)r[SIZE] < capacity_words);
            input[r[SIZE]++] = c;
        }
    }
    REQUIRE(!ferror(stdin));
}
static int response(const I *r, const I *output, unsigned capacity, I requested) {
    int mode = r[MODE];
    REQUIRE((unsigned)r[RESULT] <= capacity);
    for (int i = 0; i < r[RESULT]; i++) {
        I v = output[i];
        if (mode == 0 || mode == 2)
            printf("%s%d", i ? (mode == 0 ? " " : ",") : "", v);
        else
            putchar((unsigned char)v);
    }
    if (mode == 0)
        printf(" %d\n", r[SCORE]);
    if (mode == 1 && getenv("TRACE"))
        fprintf(stderr, "text tokens %d, limit %d, stop %s\n", r[REQUEST], requested,
                r[REQUEST] < requested ? "token" : "limit");
    if (mode == 1)
        fprintf(stderr, "last raw Q16 score %d\n", r[SCORE]);
    if (mode == 2)
        putchar('\n');
    return fflush(stdout) || ferror(stdout);
}

static uint64_t block_limit(void) {
    uint64_t limit_value = INT64_MAX;
    if (getenv("XOS_WATCHDOG")) {
        char *end;
        const char *limit = getenv("XOS_WATCHDOG");
        REQUIRE(*limit >= '0' && *limit <= '9');
        errno = 0;
        limit_value = strtoull(limit, &end, 10);
        REQUIRE(!errno && !*end && limit_value && limit_value <= INT64_MAX);
    }
    return limit_value;
}
#endif
