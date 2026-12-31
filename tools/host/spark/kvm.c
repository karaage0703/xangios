// Linux/Arm64 development host for a bare-metal Spark guest.
#define _GNU_SOURCE
#include "kvm.h"
#ifdef XOS_GPU
#include "device.h"
#endif

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/kvm.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

enum { MAX_CPUS = 20, EXIT_IPA = 0x10000000 };

struct execution {
    pthread_mutex_t lock;
    pthread_cond_t changed;
    int done;
    int failed;
};

struct cpu {
    struct execution *exec;
    unsigned index;
    int fd;
    struct kvm_run *run;
    pthread_t thread;
};

static int set_reg(int fd, uint64_t offset, uint64_t value) {
    struct kvm_one_reg reg = {
        .id = KVM_REG_ARM64 | KVM_REG_SIZE_U64 | KVM_REG_ARM_CORE | offset,
        .addr = (uintptr_t)&value,
    };
    return ioctl(fd, KVM_SET_ONE_REG, &reg);
}

static int init_cpu(struct cpu *cpu, struct kvm_vcpu_init *target, uint64_t entry, uint64_t arg,
                    unsigned cpus) {
    int fd = cpu->fd;
    // KVM reset leaves SCTLR_EL1.M clear. Keep every secondary powered on.
    return ioctl(fd, KVM_ARM_VCPU_INIT, target) ||
           set_reg(fd, KVM_REG_ARM_CORE_REG(regs.pc), entry) ||
           set_reg(fd, KVM_REG_ARM_CORE_REG(regs.pstate),
                   PSR_MODE_EL1h | PSR_D_BIT | PSR_A_BIT | PSR_I_BIT | PSR_F_BIT) ||
           set_reg(fd, KVM_REG_ARM_CORE_REG(regs.regs[0]), arg) ||
           set_reg(fd, KVM_REG_ARM_CORE_REG(regs.regs[1]), cpu->index) ||
           set_reg(fd, KVM_REG_ARM_CORE_REG(regs.regs[2]), cpus);
}

static void kick(int signo) { (void)signo; }

static int run_cpu(struct cpu *cpu) {
    struct kvm_run *run = cpu->run;
    while (!__atomic_load_n(&run->immediate_exit, __ATOMIC_ACQUIRE)) {
        if (ioctl(cpu->fd, KVM_RUN, 0) < 0) {
            if (errno == EINTR || errno == EAGAIN)
                continue;
            perror("KVM_RUN");
            return 1;
        }
        if (run->exit_reason == KVM_EXIT_INTR)
            continue;
        if (run->exit_reason != KVM_EXIT_MMIO) {
            fprintf(stderr, "KVM CPU %u: unexpected exit %u\n", cpu->index, run->exit_reason);
            return 1;
        }
#ifdef XOS_GPU
        if (!cpu->index && run->mmio.phys_addr == XOS_FORK && run->mmio.is_write &&
            run->mmio.len == sizeof(I)) {
            I entry;
            memcpy(&entry, run->mmio.data, sizeof entry);
            if (xos_dispatch(entry))
                return 1;
            continue;
        }
#endif
        if (cpu->index || run->mmio.phys_addr != EXIT_IPA || !run->mmio.is_write ||
            run->mmio.len != sizeof(uint32_t)) {
            fprintf(stderr, "KVM CPU %u: unexpected MMIO %s %u bytes at %#" PRIx64 "\n", cpu->index,
                    run->mmio.is_write ? "write" : "read", run->mmio.len,
                    (uint64_t)run->mmio.phys_addr);
            return 1;
        }
        uint32_t status;
        memcpy(&status, run->mmio.data, sizeof(status));
        if (status)
            fprintf(stderr, "KVM guest status %" PRIu32 "\n", status);
        return status != 0;
    }
    return 0;
}

static void *worker(void *data) {
    struct cpu *cpu = data;
    struct execution *exec = cpu->exec;
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals, SIGURG);
    int error = pthread_sigmask(SIG_UNBLOCK, &signals, NULL);

    // The creator holds the lock until all threads have been created.
    pthread_mutex_lock(&exec->lock);
    int start = !exec->done;
    pthread_mutex_unlock(&exec->lock);
    int failed = error || (start && run_cpu(cpu));
    pthread_mutex_lock(&exec->lock);
    exec->failed |= failed;
    exec->done = 1;
    pthread_cond_signal(&exec->changed);
    pthread_mutex_unlock(&exec->lock);
    return NULL;
}

static int execute(struct cpu *cpu, unsigned cpus, unsigned seconds) {
    static pthread_mutex_t signal_lock = PTHREAD_MUTEX_INITIALIZER;
    struct sigaction old, action = {.sa_handler = kick};
    sigemptyset(&action.sa_mask);
    if (pthread_mutex_trylock(&signal_lock)) {
        fprintf(stderr, "KVM already running\n");
        return 1;
    }
    if (sigaction(SIGURG, &action, &old)) {
        perror("KVM sigaction");
        pthread_mutex_unlock(&signal_lock);
        return 1;
    }
    struct execution exec = {
        .lock = PTHREAD_MUTEX_INITIALIZER,
        .changed = PTHREAD_COND_INITIALIZER,
    };
    pthread_mutex_lock(&exec.lock);
    unsigned started = 0;
    for (; started < cpus; ++started) {
        cpu[started].exec = &exec;
        int error = pthread_create(&cpu[started].thread, NULL, worker, &cpu[started]);
        if (error) {
            fprintf(stderr, "KVM pthread_create: %s\n", strerror(error));
            exec.failed = exec.done = 1;
            break;
        }
    }
    struct timespec deadline;
    clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += seconds;
    while (!exec.done) {
        int error = pthread_cond_clockwait(&exec.changed, &exec.lock, CLOCK_MONOTONIC, &deadline);
        if (error && !exec.done) {
            fprintf(stderr, "KVM wait (%u s): %s\n", seconds, strerror(error));
            exec.failed = exec.done = 1;
#ifdef XOS_GPU
            gpu_cancel();
#endif
        }
    }
    // immediate_exit covers a kick delivered just before KVM_RUN enters
    // the kernel. The signal interrupts CPUs already inside KVM_RUN.
    for (unsigned i = 0; i < started; ++i) {
        __atomic_store_n(&cpu[i].run->immediate_exit, 1, __ATOMIC_RELEASE);
        pthread_kill(cpu[i].thread, SIGURG);
    }
    pthread_mutex_unlock(&exec.lock);
    for (unsigned i = 0; i < started; ++i)
        pthread_join(cpu[i].thread, NULL);
    pthread_cond_destroy(&exec.changed);
    pthread_mutex_destroy(&exec.lock);
    sigaction(SIGURG, &old, NULL);
    pthread_mutex_unlock(&signal_lock);
    return exec.failed;
}

int xos_kvm(const struct xos_region *regions, unsigned count, uint64_t entry, uint64_t arg,
            unsigned cpus, unsigned timeout_seconds) {
    if (!regions || !count || !cpus || cpus > MAX_CPUS || !timeout_seconds || (entry & 3)) {
        fprintf(stderr, "Invalid KVM arguments\n");
        return 1;
    }
    int kvm = open("/dev/kvm", O_RDWR | O_CLOEXEC);
    if (kvm < 0) {
        perror("open /dev/kvm");
        return 1;
    }
    int vm = -1, failed = 1;
    struct cpu cpu[MAX_CPUS] = {0};
    unsigned created = 0;
    int size = ioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0);
    if (ioctl(kvm, KVM_GET_API_VERSION, 0) != KVM_API_VERSION ||
        ioctl(kvm, KVM_CHECK_EXTENSION, KVM_CAP_IMMEDIATE_EXIT) <= 0 ||
        size < (int)sizeof(struct kvm_run)) {
        fprintf(stderr, "KVM requires API 12 and immediate_exit\n");
        goto out;
    }
    vm = ioctl(kvm, KVM_CREATE_VM, 0);
    if (vm < 0) {
        perror("KVM_CREATE_VM");
        goto out;
    }
    uint64_t mask = (uint64_t)sysconf(_SC_PAGESIZE) - 1;
    int executable = 0;
    for (unsigned i = 0; i < count; ++i) {
        const struct xos_region *r = &regions[i];
        if (!r->memory || !r->size || r->base < 0x40000000 || r->size > UINT64_MAX - r->base ||
            (((uintptr_t)r->memory | r->base | r->size) & mask)) {
            fprintf(stderr, "Invalid KVM region %u (page %" PRIu64 ")\n", i, mask + 1);
            goto out;
        }
        if (entry >= r->base && entry - r->base < r->size)
            executable = 1;
        struct kvm_userspace_memory_region slot = {
            .slot = i,
            .flags = r->readonly ? KVM_MEM_READONLY : 0,
            .guest_phys_addr = r->base,
            .memory_size = r->size,
            .userspace_addr = (uintptr_t)r->memory,
        };
        if (ioctl(vm, KVM_SET_USER_MEMORY_REGION, &slot)) {
            perror("KVM_SET_USER_MEMORY_REGION");
            goto out;
        }
    }
    if (!executable) {
        fprintf(stderr, "KVM entry outside RAM\n");
        goto out;
    }
    struct kvm_vcpu_init target = {0};
    if (ioctl(vm, KVM_ARM_PREFERRED_TARGET, &target)) {
        perror("KVM_ARM_PREFERRED_TARGET");
        goto out;
    }
    for (unsigned i = 0; i < cpus; ++i) {
        cpu[i].index = i;
        cpu[i].fd = ioctl(vm, KVM_CREATE_VCPU, i);
        if (cpu[i].fd < 0) {
            perror("KVM_CREATE_VCPU");
            goto out;
        }
        ++created;
        if (init_cpu(&cpu[i], &target, entry, arg, cpus)) {
            perror("KVM vCPU initialization");
            goto out;
        }
        cpu[i].run = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, cpu[i].fd, 0);
        if (cpu[i].run == MAP_FAILED) {
            perror("KVM mmap");
            goto out;
        }
    }
    failed = execute(cpu, cpus, timeout_seconds);
out:
    for (unsigned i = 0; i < created; ++i) {
        if (cpu[i].run && cpu[i].run != MAP_FAILED)
            munmap(cpu[i].run, size);
        close(cpu[i].fd);
    }
    if (vm >= 0)
        close(vm);
    close(kvm);
    return failed;
}
