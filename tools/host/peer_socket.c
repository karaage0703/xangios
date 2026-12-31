// Local debug device for an event-driven SUBLEQ image. Linux SOCK_SEQPACKET.
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "ports.h"

// SIGUSR1 lets a Linux debug fixture interrupt poll without ending the process.
static void interrupt_wait(int sig) {
    (void)sig;
}

static int64_t monotonic_ms(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

enum { WORDS = 73, FUEL = 65 };

static int events(int fd, const unsigned char *image, size_t size, xos_cell *ram) {
    xos_cell scratch[WORDS];
    for (;;) {
        int error = xos_transfer(image, size, ram, scratch, WORDS, FUEL);
        if (error) return error;
        unsigned char bytes[4] = {0};
        int n = ram[30];
        if (n < 0 || n > 4 || (ram[35] != 0 && ram[35] != 1)) return 67;
        if (ram[35] && ram[60] <= 0) return 67;
        for (int i = 0; i < n; ++i) {
            if ((unsigned)ram[31+i] > 255) return 67;
            bytes[i] = ram[31+i];
        }
        if (n && send(fd, bytes, n, MSG_NOSIGNAL) != n) return 68;
        // Raw device trace, independent of the application layout in cells 0..23.
        if (dprintf(STDOUT_FILENO, "%ld %d %d %d %d %d %d %d %d %d %d %d %d\n",
                (long)getpid(), ram[24], ram[25], ram[26], ram[27], ram[28],
                ram[29], n, ram[31], ram[32], ram[33], ram[34], ram[35]) < 0) return 77;
        if (!ram[35]) break;
        struct pollfd p = {.fd = fd, .events = POLLIN};
        // The image requests a wait. Report only readiness and elapsed time.
        int64_t start = monotonic_ms();
        if (start < 0) return 76;
        int ready = poll(&p, 1, ram[60]);
        if (ready < 0 && errno == EINTR) ready = 0;
        if (ready < 0) return 69;
        int64_t end = monotonic_ms();
        if (end < start) return 76;
        ram[61] = end - start > INT32_MAX ? INT32_MAX : (int32_t)(end - start);
        unsigned char input[5] = {0};
        ssize_t got = ready ? recv(fd, input, sizeof(input), MSG_DONTWAIT) : 0;
        if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
            ready = 0;
            got = 0;
        }
        if (got < 0) return 70;
        ram[24] = !ready ? 3 : got ? 1 : 2;
        ram[25] = got;
        for (int i = 0; i < 4; ++i) ram[26+i] = input[i];
    }
    return 0;
}

static int device(int fd, const char *table, const char *initial) {
    xos_cell ram[WORDS] = {0};
    const uint16_t one = 1;
    FILE *file = fopen(initial, "rb");
    if (!file) return 75;
    int ok = *(const unsigned char *)&one &&
             fread(ram + 36, sizeof(*ram), 24, file) == 24 &&
             getc(file) == EOF && !ferror(file);
    if (fclose(file) || !ok) return 75;

    // malloc provides alignment. xos_transfer validates the entire XSQT.
    file = fopen(table, "rb");
    if (!file) return 66;
    long len = fseek(file, 0, SEEK_END) ? -1 : ftell(file);
    if (len < 0 || (unsigned long)len > UINT32_MAX || fseek(file, 0, SEEK_SET)) {
        fclose(file);
        return 66;
    }
    unsigned char *image = malloc(len ? (size_t)len : 1);
    ok = image && fread(image, 1, len, file) == (size_t)len &&
         getc(file) == EOF && !ferror(file);
    int rc = 66;
    if (!fclose(file) && ok) rc = events(fd, image, len, ram);
    free(image);
    return rc;
}

int main(int argc, char **argv) {
    if (argc != 4) return 64;
    struct sigaction action = {.sa_handler = interrupt_wait};
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGUSR1, &action, NULL)) return 78;
    // '-' connects a test fixture on stdin. No socket names or network addresses.
    if (!strcmp(argv[2], "-")) {
        int type;
        socklen_t len = sizeof(type);
        struct sockaddr_storage addr;
        socklen_t size = sizeof(addr);
        if (getsockname(0, (struct sockaddr *)&addr, &size) || addr.ss_family != AF_UNIX ||
            getsockopt(0, SOL_SOCKET, SO_TYPE, &type, &len) || type != SOCK_SEQPACKET)
            return 71;
        return device(0, argv[1], argv[3]);
    }
    int pair[2], status;
    if (socketpair(AF_UNIX, SOCK_SEQPACKET, 0, pair)) return 72;
    pid_t pid = fork();
    if (pid < 0) return 73;
    int index = pid == 0;
    close(pair[1-index]);
    int rc = device(pair[index], argv[1+index], argv[3]);
    close(pair[index]);
    if (!pid) _exit(rc);
    pid_t waited;
    do {
        waited = waitpid(pid, &status, 0);
    } while (waited < 0 && errno == EINTR);
    if (waited != pid || !WIFEXITED(status)) return 74;
    return rc ? rc : WEXITSTATUS(status);
}
