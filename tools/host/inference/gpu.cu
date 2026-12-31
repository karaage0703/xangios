// GPU fan-out for the same checked XSI blocks, pins, cells and watchdog.
// The CPU owns the serial lane. A launch is synchronous at the fork boundary.
#include "gpu.h"
#include <cuda_runtime.h>
#include <cuda/atomic>
#include <stdio.h>
#include <time.h>
#include <stdlib.h>
#include <string.h>

// The KVM timeout may fire while its vCPU thread waits for the GPU.
// Poll at block boundaries, including inside long predecoded loops.
static __managed__ unsigned cancelled;
using Flag = cuda::atomic_ref<unsigned, cuda::thread_scope_system>;
void gpu_cancel(void) {
    Flag(cancelled).store(1, cuda::memory_order_relaxed);
}
static __device__ inline bool interrupted(uint64_t left) {
    return (left & 2046u) == 0 && Flag(cancelled).load(cuda::memory_order_relaxed);
}
#define XOS_INTERRUPTED(left) interrupted(left)
#define XOS_LANE __device__
static __device__ inline int subtract(I b, I a, I *out) {
    int64_t v = (int64_t)b - a;
    if (v > INT32_MAX || v < INT32_MIN)
        return 1;
    *out = (I)v;
    return 0;
}
#define XOS_SUB subtract
#ifdef XOS_PREDECODE
#include "predecoded.h"
#include "series.cuh"
#include "idle.h"
#include "rows.h"
#include "copy.cuh"
#ifdef XOS_PROPOSALS
#include "proposals.cuh"
#endif
static uint64_t moved;
#include "rows.cuh"
#include "tiles.cuh"
#include "sections.cuh"
#include "group.cuh"
#include "palette.cuh"
#include "integer.cuh"
static int retry;
static unsigned grouped, retries;
#ifdef XOS_HISTORY
#include "history.cuh"
static unsigned reduced;
#endif
#include "digits.cuh"
#endif
static __device__ int run_slot(const Program *p, I *r) {
    for (unsigned pc = 0; pc < p->n;) {
        Op op = p->ops[pc];
        I v;
        if (subtract(r[op.b], r[op.a], &v))
            return 1;
        r[op.b] = v;
        pc = v <= 0 ? op.jump : pc + 1;
    }
    return 0;
}
static __device__ int fork_lanes(const Machine *, I *, I) {
    return 3;
}
#include "../../../adapters/arch/bank_lane.h"

enum { CELLS = 256, THREADS = 128 };
#ifdef XOS_NORM
#include "norm.cuh"
#endif
static __global__ void execute(Machine m, const I *initial, I entry, unsigned width,
                               unsigned active, int *error) {
    unsigned id = blockIdx.x * blockDim.x + threadIdx.x;
    if (id >= active)
        return;
    I r[CELLS];
    for (unsigned i = 0; i < m.registers; ++i)
        r[i] = initial[i];
    r[LANE] = id;
    r[LANES] = width;
    int fault = clock_lane(&m, r, entry, 1);
    if (fault)
        atomicMax(error, fault);
}

// A launcher owns one image for the lifetime of the process. The host
// and device must be able to share ordinary anonymous system memory.
#ifdef XOS_JOIN
#include "joined.cuh"
#endif
#ifdef XOS_BRIDGE
#include "bridge.cuh"
#endif
#ifdef XOS_CELLS
#include "cells.cuh"
#endif
static unsigned width, launches, streams;
static int error;
static int check(cudaError_t status) {
    if (status == cudaSuccess)
        return 0;
    fprintf(stderr, "CUDA: %s\n", cudaGetErrorString(status));
    return 3;
}

// File-backed loads produced intermittent differences under memory pressure.
// Copy the current media into reusable anonymous storage before the launch.
// Make a private view of the ports for each dispatch. The linker lays out
// each worker after its launch and before the next one. A jump outside
// that region still cannot access a medium that was not staged: its size
// in this view is zero, checked by both interpreters before every load.
static Port *ports;
static uint16_t *buffer;
static uint16_t **saved;
#ifdef XOS_PREDECODE
struct Tile {
    uint16_t *words;
    I entry;
};
static Tile *tiles;
static unsigned tiled_launches, lookups;
#endif
static size_t capacity, used, largest;
#ifdef XOS_PREDECODE
#include "resident.cuh"
#endif
static uint64_t copied, reused, skipped;
static void evict(const Port *original, unsigned count, size_t missing) {
    uint16_t *start = buffer + used;
    for (unsigned i = 0; i < count; ++i) {
        uint16_t *raw = saved[i];
        if (raw && raw < start + missing && start < raw + original[i].size)
            saved[i] = nullptr;
#ifdef XOS_PREDECODE
        uint16_t *tile = tiles[i].words;
        if (tile && tile < start + missing && start < tile + original[i].size)
            tiles[i] = {};
#endif
    }
}
static int transfer(uint16_t *destination, const uint16_t *source, size_t size) {
    constexpr size_t block = 262144;
    if (size < 8 * block) {
        memcpy(destination, source, size * sizeof(*buffer));
    } else {
#pragma omp parallel for schedule(static) num_threads(6)
        for (size_t j = 0; j < size; j += block) {
            if (Flag(cancelled).load(cuda::memory_order_relaxed))
                continue;
            size_t n = size - j < block ? size - j : block;
            memcpy(destination + j, source + j, n * sizeof(*buffer));
        }
    }
    if (Flag(cancelled).load(cuda::memory_order_relaxed))
        return 4;

    return 0;
}
#ifdef XOS_PREDECODE
// Only prefetch immutable media. Reserve a free slice just as the ordinary
// reader does, without evicting the active row data. A wrong prediction
// wastes a copy but cannot expose any new port to the running worker.
static unsigned pending = UINT32_MAX, tries, hits;
static uint64_t early_bytes;
static int overlap(const Machine *m, unsigned current, const uint16_t *active) {
    if (!buffer || pending != UINT32_MAX || !m->bank[current].medium)
        return 0;
    unsigned index = current + 1;
    while (index < m->ports && (!m->bank[index].medium || m->bank[index].size < 524288))
        ++index;
    if (index == m->ports || saved[index] || tiles[index].words)
        return 0;
    const Port &medium = m->bank[index];
    size_t n = medium.size;
    if (n > capacity / 4)
        return 0;
    size_t pos = (n > capacity - used) ? 0 : used;
    if (buffer + pos < active + m->bank[current].size && active < buffer + pos + n)
        return 0;
    used = pos;
    evict(m->bank, m->ports, n);
    if (transfer(buffer + used, medium.medium, n))
        return 4;
    saved[index] = buffer + used;
    used += n;
    copied += n;
    early_bytes += 2 * n;
    pending = index;
    ++tries;
    return 0;
}
#endif
static int stage(Machine *m, unsigned entry) {
    const Port *original = m->bank;
    for (unsigned i = 0; i < m->ports; ++i) {
        ports[i] = original[i];
        if (ports[i].medium)
            ports[i] = {};
    }
    size_t words = 0, missing = 0;
    for (unsigned pc = entry; pc < m->count && !m->blocks[pc].fork; ++pc) {
        const Block *b = &m->blocks[pc];
        for (int k = 0; k < b->inputs; ++k) {
            I i = b->in[k].port;
            if (i >= 0 && !ports[i].size) {
                ports[i].size = original[i].size;
                words += ports[i].size;
                if (!saved[i])
                    missing += ports[i].size;
            }
        }
    }
    // This image is immutable. Keep copies in the already allocated space
    // while consecutive input positions execute the same group of blocks.
    // Never retain writable ports or expose an unreferenced media port.
    if (missing && (words > capacity || missing != words)) {
        memset(saved, 0, m->ports * sizeof(*saved));
#ifdef XOS_PREDECODE
        memset(tiles, 0, m->ports * sizeof(*tiles));
#endif
        used = 0;
    }
    if (words > capacity) {
        free(buffer);
        // Reserve space for the largest single read-only port on the
        // first copy. Only pages actually written need physical storage.
        capacity = words > largest ? words : largest;
        buffer = (uint16_t *)malloc(capacity * sizeof(*buffer));
        if (!buffer)
            return 3;
    }
    if (missing && missing == words) {
        // Circular allocation. Keep all non-overlapping copies, including
        // converted tiles. A mixed hit/miss above drops all copies to
        // avoid evicting an input already selected for this launch.
        if (missing > capacity - used)
            used = 0;
        evict(original, m->ports, missing);
    }
    for (unsigned i = 0; i < m->ports; ++i) {
        if (original[i].medium && ports[i].size) {
            if (saved[i]) {
                ports[i].medium = saved[i];
                reused += ports[i].size;
                continue;
            }
            if (transfer(buffer + used, original[i].medium, ports[i].size))
                return 4;
            saved[i] = buffer + used;
            ports[i].medium = saved[i];
            used += ports[i].size;
            copied += ports[i].size;
        }
    }
    m->bank = ports;
    return 0;
}

int gpu_start(const Machine *m, unsigned lanes) {
    cudaDeviceProp props;
    if (check(cudaGetDeviceProperties(&props, 0)) || !props.pageableMemoryAccess ||
        !props.pageableMemoryAccessUsesHostPageTables || !props.unifiedAddressing ||
        m->registers > CELLS || !lanes || lanes > XOS_GPU_MAX) {
        fprintf(stderr,
                "CUDA requires shared host page tables, at most %u cells and 1..65536 lanes\n",
                CELLS);
        return 3;
    }
    ports = (Port *)calloc(m->ports, sizeof(Port));
    saved = (uint16_t **)calloc(m->ports, sizeof(*saved));
    if (!ports || !saved)
        return 3;
    for (unsigned i = 0; i < m->ports; ++i)
        if (m->bank[i].medium && m->bank[i].size > largest)
            largest = m->bank[i].size;
#ifdef XOS_PREDECODE
    book::image = m;
    tiles = (Tile *)calloc(m->ports, sizeof(*tiles));
    if (!tiles)
        return 3;
#endif
    cancelled = 0;
    width = lanes;
    // Reserve execution resources before the packed ROM occupies RAM.
    // No active worker, no guest access, no input and no model operations.
    execute<<<1, THREADS>>>(*m, nullptr, HALT, width, 0, &error);
    if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
        return 3;
    return 0;
}
// Observe checked argmax completions only. Do not log token IDs or assume
// the final selection is visible text (it can be a stop token).
static uint64_t request_start, first_pick, last_pick;
static unsigned picks;
static uint64_t monotonic_ns() {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts))
        return 0;
    return uint64_t(ts.tv_sec) * 1000000000 + ts.tv_nsec;
}
void gpu_begin_request(void) {
#ifdef XOS_PROPOSALS
    proposals::sent = 0;
#endif
    picks = 0;
    request_start = monotonic_ns();
}
int gpu_launch(const Machine *m, const I *initial, I entry) {
    error = 0;
    if (!width || (entry != HALT && (unsigned)entry >= m->count))
        return 3;
#ifdef XOS_PREDECODE
    if (m == book::image && book::route && entry != HALT && book::route[entry]) {
        int rc = book::lookup(*book::route[entry], &error, &retry);
        if (!rc) {
            ++launches;
            ++streams;
            return 0;
        }
        if (rc != 1)
            return rc;
        // A live digit table or prefix bound failed certification. Replay
        // the original blocks. They overwrite both disjoint output slices.
    }
#endif
#ifdef XOS_PREDECODE
#ifdef XOS_CELLS
    cells::View row;
    if (cells::decode(m, entry, width, &row)) {
        if (Flag(cancelled).load(cuda::memory_order_relaxed))
            return 4;
        if (row.kind == 6 || row.kind == 7) {
            ++moved;
            int rc = cells::retire(row);
            if (!rc && row.kind == 6 && request_start) {
                last_pick = monotonic_ns();
                if (!picks++)
                    first_pick = last_pick;
            }
            return rc;
        }
        if (row.kind == 5 || row.kind == 3) {
            ++moved;
            if (row.kind == 5)
                return cells::select(row);
            if (row.out != row.x)
                memcpy(row.out, row.x, size_t(row.n) * 4);
            return Flag(cancelled).load(cuda::memory_order_relaxed) ? 4 : 0;
        }
        cells::run<<<(row.n + 127) / 128, 128>>>(row, &error);
        if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
            return 3;
        ++launches;
        return error;
    }
#endif
    moving::Span span;
    if (moving::identify(m, initial, entry, width, &span)) {
        if (Flag(cancelled).load(cuda::memory_order_relaxed))
            return 4;
#ifdef XOS_PROPOSALS
        if (!proposals::receive(m, initial, entry, span))
            return 3;
#endif
        memcpy(span.q, span.p, size_t(span.n) * sizeof(I));
        ++moved;
        return Flag(cancelled).load(cuda::memory_order_relaxed) ? 4 : 0;
    }
#endif
    Machine view = *m;
#ifdef XOS_PREDECODE
    stream::View rows;
    digits::View lookup;
    stream::Group pack;
    bool multi = stream::sequence(m, entry, width, &pack);
#ifdef XOS_HISTORY
    hist::View past;
#endif
#ifdef XOS_NORM
    normal::View norm;
    if (normal::decode(m, entry, width, &norm)) {
        if (norm.bits) {
            normal::parts<<<norm.rows / 8, 128>>>(norm, &error);
            if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
                return 3;
            if (error == 2) {
                error = 0;
                execute<<<(norm.rows + 127) / 128, 128>>>(view, initial, entry, width, norm.rows,
                                                          &error);
            }
        } else {
            normal::run<<<norm.rows, 128>>>(view, initial, entry, width, norm, &error);
        }
    } else
#endif
#ifdef XOS_HISTORY
    if (hist::decode(m, initial, entry, width, &past)) {
        ++reduced;
        unsigned groups = past.batch ? past.batch : 1;
        int first = past.ring && past.pos >= past.count ? past.pos - (past.count - 1) : 0;
        for (int from = first; from <= past.pos;) {
            int n = past.pos - from >= hist::tile ? hist::tile : past.pos - from + 1;
            hist::prepare<<<dim3(32, (n + 3) / 4, groups), 128>>>(past, from);
            if (check(cudaGetLastError()))
                return 3;
            hist::merge<<<dim3(32, 1, groups), 128>>>(past, first, from, n, &error);
            if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
                return 3;
            if (error)
                break;
            from += n;
        }
        if (error == 2) {
            error = 0;
            execute<<<(32 * groups + THREADS - 1) / THREADS, THREADS>>>(view, initial, entry, width,
                                                                        32 * groups, &error);
        }
    } else
#endif
    if (multi || stream::decode(m, entry, width, &rows)) {
        if (multi)
            rows = pack.lane[0];
        unsigned port = m->blocks[entry + 13].in[0].port;
        Tile &slot = tiles[port];
        bool hit = slot.words && slot.entry == entry;
        // The same entry binds the same immutable file, dimensions and
        // two ROMs. The activation table and output cells remain live.
        if (hit) {
            rows.wt = slot.words;
            reused += m->bank[port].size;
        } else {
            bool again = saved[port] != nullptr && pending != port;
            bool staged = pending == port && saved[port];
            pending = UINT32_MAX;
            int fault = stage(&view, entry);
            if (fault)
                return fault;
            if (staged) {
                ++hits;
                reused -= m->bank[port].size;
            }
            rows.wt = view.bank[port].medium;
            if ((again || multi) && !(rows.n % 32) && rows.n / 32 <= 65535) {
                dim3 grid(rows.cols / 32, rows.n / 32);
                uint16_t *data = saved[port];
                saved[port] = nullptr;
                stream::transpose<<<grid, THREADS>>>(rows, data, &error);
                if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
                    return 3;
                if (error)
                    return error;
                slot = {data, entry};
                hit = true;
            }
        }
        unsigned grid = (rows.n + THREADS - 1) / THREADS;
        if (multi) {
            ++grouped;
            retry = 0;
            for (auto &q : pack.lane)
                q.wt = rows.wt;
            stream::reset<<<1, stream::limit / stream::chunk>>>();
            stream::certify<<<dim3(rows.cols / 4, stream::batch), 128>>>(pack);
            stream::scans<4, 8, true>
                <<<dim3(grid, stream::batch / 4), THREADS>>>(pack, &error, &retry);
            int prefetch = overlap(m, port, rows.wt);
            if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
                return 3;
            if (prefetch)
                return prefetch;
            if (error)
                return error;
            if (retry) {
                ++retries;
                for (auto &q : pack.lane)
                    stream::run<true><<<grid, THREADS>>>(q, &error);
            }
            ++tiled_launches;
        } else if (hit && rows.n <= 8192) {
            stream::sections<true><<<rows.n / 32, 32 * stream::Sections::parts>>>(rows, &error);
            ++tiled_launches;
        } else if (hit) {
            stream::run<true><<<grid, THREADS>>>(rows, &error);
            ++tiled_launches;
        } else if (rows.n <= 8192 && !(rows.n % 32)) {
            stream::sections<false><<<rows.n / 32, 32 * stream::Sections::parts>>>(rows, &error);
        } else {
            stream::run<false><<<grid, THREADS>>>(rows, &error);
        }
        if (!multi && overlap(m, port, rows.wt)) {
            (void)cudaDeviceSynchronize();
            return 4;
        }
        ++streams;
    } else if (digits::decode(m, entry, width, &lookup)) {
        digits::run<<<(lookup.n * 32 + THREADS - 1) / THREADS, THREADS>>>(lookup, &error);
        ++lookups;
    } else
#endif
    {
        int fault = stage(&view, entry);
        if (fault)
            return fault;
        unsigned active = width;
#ifdef XOS_PREDECODE
        active = active_lanes(m, entry, width);
#endif
        skipped += width - active;
#ifdef XOS_JOIN
        joined::View scale;
#endif
#ifdef XOS_BRIDGE
        consecutive::View chain;
        if (consecutive::decode(&view, initial, entry, width, &chain)) {
            consecutive::run(chain, &error);
            if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
                return 3;
            if (error == 2) {
                error = 0;
                execute<<<(active + THREADS - 1) / THREADS, THREADS>>>(view, initial, entry, width,
                                                                       active, &error);
            }
        } else
#endif
#ifdef XOS_JOIN
            if (joined::decode(&view, entry, width, &scale)) {
            joined::run<<<(scale.rows + 127) / 128, 128>>>(view, initial, entry, width, scale,
                                                           &error);
        } else
#endif
            execute<<<(active + THREADS - 1) / THREADS, THREADS>>>(view, initial, entry, width,
                                                                   active, &error);
    }
    if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
        return 3;
    ++launches;
    return error;
}
void gpu_report(void) {
#ifdef XOS_BRIDGE
    fprintf(stderr, "CUDA: %u consecutive joins\n", consecutive::runs);
#endif
    if (picks && first_pick >= request_start && last_pick >= first_pick)
        fprintf(stderr, "CUDA: %u selections, first %.3f ms, subsequent %.3f ms\n", picks,
                (first_pick - request_start) / 1e6, (last_pick - first_pick) / 1e6);
#ifdef XOS_PREDECODE
    fprintf(stderr, "CUDA: %llu direct SUBLEQ spans\n", (unsigned long long)moved);
    if (book::route)
        fprintf(stderr, "CUDA: %llu resident scans, %llu replays (session total)\n",
                (unsigned long long)book::reads, (unsigned long long)book::misses);
#endif
#ifdef XOS_HISTORY
    fprintf(stderr, "CUDA: %u history scans\n", reduced);
#endif
#ifdef XOS_PREDECODE
    fprintf(stderr, "CUDA: %u read-ahead copies, %u hits, %llu bytes\n", tries, hits,
            (unsigned long long)early_bytes);
    fprintf(stderr, "CUDA: %u groups, %u retries\n", grouped, retries);
    fprintf(stderr, "CUDA: %u digit loops\n", lookups);
    fprintf(stderr, "CUDA: %u tiled row loops\n", tiled_launches);
#endif
    fprintf(stderr, "CUDA: %u predecoded row loops\n", streams);
    fprintf(stderr, "CUDA: %llu idle lanes skipped\n", (unsigned long long)skipped);
    fprintf(stderr, "CUDA: %llu medium words copied, %llu reused\n", (unsigned long long)copied,
            (unsigned long long)reused);
    fprintf(stderr, "CUDA: %u SUBLEQ dispatches, %u lanes\n", launches, width);
}
