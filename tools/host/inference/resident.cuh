// The launcher owns a single immutable XSI image. Resolve only complete,
// checked row programs. Keep weights private to this process. Nothing from
// guest RAM or from the prompt enters the palette.
#include <sys/mman.h>
#include <unistd.h>

namespace book {
static const Machine *image;
struct Route {
    stream::Group group;
    View packed;
    bool multi, compact;
};
static Route **route;
static uint64_t reads, misses;
constexpr size_t quantum = 64u << 20;

struct Listed {
    std::vector<unsigned> row, cell;
    size_t limit = 0;
};

// Read only the requested part of the same open file as the CPU mapping.
// Align both ends for O_DIRECT, including a short final read.
static const uint16_t *load(int fd, unsigned char *scratch, size_t offset, size_t bytes) {
    size_t front = offset & 4095;
    ssize_t got = pread(fd, scratch, (front + bytes + 4095) & ~size_t(4095), offset - front);
    return got < 0 || size_t(got) < front + bytes ? nullptr : (const uint16_t *)(scratch + front);
}

enum class Packed { ok, too_many, error };

static Packed fill(stream::View v, unsigned *out, const Dict &dict, unsigned char *scratch, int fd,
                   size_t offset, const Local *local, Listed &listed) {
    const int step = (quantum / 2 / v.cols) & ~size_t(31);
    if (!step)
        return Packed::error;
    for (int row = 0; row < v.n; row += step) {
        stream::View part = v;
        part.n = step < v.n - row ? step : v.n - row;
        part.wt = load(fd, scratch, offset + size_t(row) * v.cols * 2, size_t(part.n) * v.cols * 2);
        if (!part.wt)
            return Packed::error;
        if (!local) {
            dict.pack(part, out + size_t(row) * v.cols * 3 / 8);
            continue;
        }
        std::vector<std::vector<unsigned>> extra(part.n);
        local->pack(part, out + size_t(row / 32) * v.cols * 10, dict, extra.data());
        for (const auto &line : extra) {
            if (line.size() > listed.limit - listed.cell.size())
                return Packed::too_many;
            listed.cell.insert(listed.cell.end(), line.begin(), line.end());
            listed.row.push_back((unsigned)listed.cell.size());
        }
    }
    return Packed::ok;
}

// Put the local dictionary, row boundaries and exceptions in one read-only mapping.
// The launcher and its single immutable image have the same lifetime.
static bool freeze(View &view, const Local &local, const Listed &listed) {
    size_t bytes = sizeof(local.rom) + (listed.row.size() + listed.cell.size()) * sizeof(unsigned);
    void *mem = mmap(nullptr, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED)
        return false;
    unsigned *rom = (unsigned *)mem, *row = rom + Local::codes, *cell = row + listed.row.size();
    memcpy(rom, local.rom, sizeof local.rom);
    memcpy(row, listed.row.data(), listed.row.size() * sizeof(unsigned));
    if (!listed.cell.empty())
        memcpy(cell, listed.cell.data(), listed.cell.size() * sizeof(unsigned));
    if (madvise(mem, bytes, MADV_DONTDUMP) || mprotect(mem, bytes, PROT_READ))
        return false;
    view.rom = rom;
    view.row = row;
    view.cell = cell;
    return true;
}

static bool room(size_t n) {
    FILE *f = fopen("/proc/meminfo", "r");
    if (!f)
        return false;
    char line[256];
    size_t kb = 0;
    while (fgets(line, sizeof line, f))
        if (sscanf(line, "MemAvailable: %zu kB", &kb) == 1)
            break;
    fclose(f);
    // Leave space for the largest ordinary staged port and the guest.
    return (kb << 10) >= n + 2 * largest + (size_t(2) << 30);
}

static bool allocation_limit(const char *name, size_t *bytes) {
    const char *s = getenv(name);
    if (s && (!*s || s[strspn(s, "0123456789")] || strtoul(s, nullptr, 10) > 39000)) {
        fprintf(stderr, "%s must be in 0..39000\n", name);
        return false;
    }
    *bytes = s ? size_t(strtoul(s, nullptr, 10)) << 20 : 0;
    return true;
}

// Load in the same chunks and with the same alignment as the palette.
static bool grid_fill(stream::View v, unsigned *out, unsigned char *scratch, int fd,
                      size_t offset) {
    int step = (quantum / 2 / v.cols) & ~size_t(31);
    for (int row = 0; row < v.n; row += step) {
        auto part = v;
        part.n = std::min(step, v.n - row);
        size_t start = size_t(row) * v.cols;
        part.wt = load(fd, scratch, offset + start * 2, size_t(part.n) * v.cols * 2);
        if (!part.wt || !Grid::pack(part, out + start / Grid::size * Grid::words))
            return false;
    }
    return true;
}

static bool mma;
static unsigned prepare(const Buffer *files, const int *fds, unsigned count, size_t budget) {
    if (!image || route)
        return 0;
    const Machine *m = image;
    route = (Route **)calloc(m->count, sizeof(*route));
    Route **first = (Route **)calloc(m->ports, sizeof(*first));
    void *scratch = nullptr;
    if (!route || !first || posix_memalign(&scratch, 4096, quantum + 4096))
        return 0;

    size_t used = 0;
    unsigned media = 0, narrow = 0, grids = 0;
    size_t cells = 0;
    const char *bits = getenv("XOS_PACK_BITS");
    if (bits && strcmp(bits, "10") && strcmp(bits, "12")) {
        fprintf(stderr, "XOS_PACK_BITS must be 10 or 12\n");
        return 0;
    }
    const bool ten = !bits || !strcmp(bits, "10");
    size_t pinned = 0, device = 0, bound, device_bound;
    if (!allocation_limit("XOS_PIN_MIB", &bound) ||
        !allocation_limit("XOS_DEVICE_MIB", &device_bound))
        return 0;
    const long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0)
        return 0;
    const size_t page = page_size;
    cudaDeviceProp props;
    if (check(cudaGetDeviceProperties(&props, 0)))
        return 0;
    const char *selected = getenv("XOS_MMA");
    if (selected && strcmp(selected, "1") && strcmp(selected, "0")) {
        fprintf(stderr, "XOS_MMA must be 0 or 1\n");
        return 0;
    }
    mma = props.major >= 8 && (!selected || *selected == '1');
    Dict dict;
    bool affine = false;
    Local local;
    const I *hi = nullptr, *lo = nullptr;
    unsigned *rom = nullptr;
    for (unsigned pc = 0; pc + 24 <= m->count; pc++) {
        stream::Group group = {};
        bool multi = stream::sequence(m, pc, width, &group);
        auto &v = group.lane[0];
        bool compact = false;
        if (!multi && !stream::decode(m, pc, width, &v)) {
            compact = true;
            multi = stream::sequence(m, pc, width, &group, true);
            if (!multi && !stream::piece(m, pc, width, &v, HALT, true))
                continue;
        }
        if (v.n % 32 || v.cols > stream::limit)
            continue;
        unsigned port = m->blocks[pc + 13].in[0].port;
        if (first[port]) {
            auto &old = first[port]->group.lane[0];
            if (old.hi == v.hi && old.lo == v.lo && old.n == v.n && old.cols == v.cols)
                route[pc] = new Route{group, first[port]->packed, multi, compact};
            continue;
        }
        const size_t words = size_t(v.n) * v.cols;
        const size_t twelve = words * 3 / 2, ten_bytes = words * 5 / 4;
        const size_t row_bytes = (size_t(v.n) + 1) * sizeof(unsigned);
        const size_t remaining = budget - used;

        if (hi != v.hi || lo != v.lo) {
            hi = v.hi;
            lo = v.lo;
            rom = nullptr;
            affine = Grid::matches(v);
            if (!affine && dict.init(v)) {
                rom = new unsigned[4096];
                memcpy(rom, dict.reverse, sizeof dict.reverse);
            }
        }
        if (!affine && (!rom || (ten ? ten_bytes + row_bytes : twelve) > remaining))
            continue;
        // Locate this immutable weight bank once for both the sample and the full read.
        unsigned file = 0;
        size_t offset = 0;
        for (; file < count; ++file) {
            offset = (uintptr_t)v.wt - (uintptr_t)files[file].data;
            if (offset < files[file].bytes && words * 2 <= files[file].bytes - offset)
                break;
        }
        if (file == count)
            return 0;
        const int fd = fds[file];
        if (affine) {
            const size_t n = words / Grid::size * Grid::words * sizeof(unsigned);
            if (n > remaining || n > device_bound - device || !room(2 * n + (size_t(24) << 30)))
                continue;
            // Verify every group before publishing a route. A failed grid
            // is handled by the ordinary interpreter with the original ROM.
            auto data = (unsigned *)malloc(n);
            if (!data)
                continue;
            bool valid = grid_fill(v, data, (unsigned char *)scratch, fd, offset);
            void *dst = nullptr;
            if (valid && (check(cudaMalloc(&dst, n)) ||
                          check(cudaMemcpy(dst, data, n, cudaMemcpyHostToDevice)))) {
                free(data);
                return 0;
            }
            free(data);
            if (valid) {
                View packed = {(const unsigned *)dst, nullptr, nullptr, nullptr};
                first[port] = route[pc] = new Route{group, packed, multi, compact};
                device += n;
                used += n;
                ++media;
                ++grids;
            }
            continue;
        }
        bool use_ten = false;
        if (ten && row_bytes <= (twelve - ten_bytes) / 2) {
            size_t sample = std::min(words, size_t(1) << 20);
            const auto *data = load(fd, (unsigned char *)scratch, offset, sample * 2);
            use_ten = data && local.init(dict, data, sample);
        }
        for (;;) {
            size_t n = use_ten ? ten_bytes : twelve;
            if (n > remaining)
                break;
            if (!room(n)) {
                fprintf(stderr, "Insufficient available RAM for resident weights\n");
                return 0;
            }
            void *mem, *raw = nullptr;
            // Reserve CUDA host pages for the long inner traversals,
            // including the output vocabulary. Keep the other streams
            // pageable and schedule adjacent readers of a shared tile.
            const bool on_device = n <= device_bound - device;
            if (!on_device && (v.cols > 8192 || v.n > 32768) && n >= (32u << 20) &&
                n + 2 * page <= bound - pinned) {
                // The owner is this one-image process. Keep two guard pages
                // within the allocation so protections never touch the allocator.
                if (!room(n + (size_t(24) << 30)))
                    return 0;
                if (check(cudaMallocHost(&raw, n + 2 * page)))
                    return 0;
                mem = (void *)(((uintptr_t)raw + page) & ~(page - 1));
                pinned += n + 2 * page;
            } else {
                mem = mmap(nullptr, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
                if (mem == MAP_FAILED || madvise(mem, n, MADV_NOHUGEPAGE))
                    return 0;
            }

            Listed listed;
            if (use_ten) {
                // A skewed sample must not exhaust the budget. Keep at least
                // half the space saving, including the row index.
                const size_t spare = std::min(remaining - n, (twelve - n) / 2);
                listed.limit = (spare - row_bytes) / sizeof(unsigned);
                listed.row.reserve(size_t(v.n) + 1);
                listed.row.push_back(0);
            }
            if (madvise(mem, n, MADV_DONTDUMP))
                return 0;
            Packed result = fill(v, (unsigned *)mem, dict, (unsigned char *)scratch, fd, offset,
                                 use_ten ? &local : nullptr, listed);
            if (result == Packed::too_many) {
                if (raw) {
                    if (check(cudaFreeHost(raw)))
                        return 0;
                    pinned -= n + 2 * page;
                } else if (munmap(mem, n))
                    return 0;
                use_ten = false;
                continue;
            }
            if (result != Packed::ok || mprotect(mem, n, PROT_READ))
                return 0;
            // On a shared-memory GPU, repeated scans of pageable host
            // mappings can stall. Stage just this matrix, after validating
            // its encoding and handling any repack. No guest or CPU path
            // dereferences the private device copy. Its lifetime, like the
            // other resident allocations, is that of the one-image process.
            if (on_device) {
                void *dst = nullptr;
                if (!room(n + (size_t(24) << 30))) {
                    fprintf(stderr, "Insufficient headroom for device weights\n");
                    return 0;
                }
                if (check(cudaMalloc(&dst, n)) ||
                    check(cudaMemcpy(dst, mem, n, cudaMemcpyHostToDevice)) || munmap(mem, n))
                    return 0;
                device += n;
                mem = dst;
            }
            View packed = {(const unsigned *)mem, rom, nullptr, nullptr};
            if (use_ten) {
                if (!freeze(packed, local, listed))
                    return 0;
                cells += listed.cell.size();
                n += row_bytes + listed.cell.size() * sizeof(unsigned);
                ++narrow;
            }
            first[port] = route[pc] = new Route{group, packed, multi, compact};
            used += n;
            ++media;
            break;
        }
    }
    if (getenv("TRACE"))
        fprintf(stderr, "CUDA: %zu CUDA host allocation bytes\n", pinned);
    if (getenv("TRACE"))
        fprintf(stderr, "CUDA: %zu device weight bytes\n", device);
    free(scratch);
    free(first);
    if (getenv("TRACE"))
        fprintf(stderr, "CUDA: %u resident media, %zu packed bytes\n", media, used);
    if (getenv("TRACE"))
        fprintf(stderr, "CUDA: %u ten-bit media, %zu listed cells\n", narrow, cells);
    if (grids && getenv("TRACE"))
        fprintf(stderr, "CUDA: %u affine media\n", grids);
    return m->bank[0].size;
}

// The live digit tables have to be certified anew on every call. A
// conservative prefix bound can require a replay even for a valid input.
static __global__ void direct(stream::Group g) {
    __shared__ unsigned sums[128];
    const unsigned b = blockIdx.y;
    const unsigned j = threadIdx.x;
    const unsigned i = blockIdx.x * 128 + j;
    int v = g.lane[b].table[i];
    if (v < -16777215 || v > 16777215) {
        atomicExch(&stream::invalid, 1);
        v = 0;
    }
    stream::steps[i][b] = v;
    if (!b)
        stream::single[i] = v;
    sums[j] = abs(v);
    __syncthreads();
    for (unsigned k = 64; k; k >>= 1) {
        if (j < k)
            sums[j] += sums[j + k];
        __syncthreads();
    }
    if (!j)
        stream::bound[blockIdx.x][b] = sums[0];
}
template <int W> static int traverse(const Route &q, int *fault, int *retry) {
    const auto &v = q.group.lane[0];
    if (q.multi) {
#ifndef XOS_COMPACT
        if constexpr (W == 4)
            shared<W, 8, 4><<<v.n / 32, 128>>>(q.group, q.packed, fault, retry);
        else
            read<W, 8><<<v.n / 32, 256>>>(q.group, q.packed, fault, retry);
#else
        // Split small row sets across positions. For larger projections,
        // share each packed tile between two groups of eight readers.
        if (mma && q.compact && (W == 4 || (W == 10 && v.n >= 4096))) {
            if constexpr (W != 4 || !Grid::tiles)
                split<<<v.cols / 64, 32>>>(retry);
            if constexpr (W == 4) {
                if (v.n <= 512)
                    integer<W, 13><<<v.n / 8, 416>>>(q.group, q.packed, fault, retry);
                else if (Grid::tiles && v.cols > 8192)
                    integer<W, 6><<<v.n / 8, 192>>>(q.group, q.packed, fault, retry);
                else if constexpr (Grid::tiles)
                    integer<W, 2><<<v.n / 8, 64>>>(q.group, q.packed, fault, retry);
                else if (v.n > 8192 || v.cols > 8192)
                    integer<W, 8><<<v.n / 8, 256>>>(q.group, q.packed, fault, retry);
                else
                    integer<W><<<v.n / 32, 128>>>(q.group, q.packed, fault, retry);
            } else
                integer<W><<<v.n / 32, 128>>>(q.group, q.packed, fault, retry);
        } else if constexpr (W == 4)
            shared<W, 8, 4, 1, 1, 2><<<v.n / 16, 128>>>(q.group, q.packed, fault, retry);
        else if (v.n <= 512)
            shared<W, 4, 16, 1, 1><<<dim3(v.n / 32, 4), 512>>>(q.group, q.packed, fault, retry);
        else if (v.n >= 6144 && v.n <= 8192)
            shared<W, 8, 8, 1, 1, 2><<<v.n / 16, 256>>>(q.group, q.packed, fault, retry);
        else if (v.n > 8192)
            shared<W, 8, 4, 1, 1, 2><<<v.n / 16, 128>>>(q.group, q.packed, fault, retry);
        else
            shared<W, 8, 4, 1, 1><<<dim3(v.n / 32, 2), 128>>>(q.group, q.packed, fault, retry);
        // Four-bit streams have no exception list. lookup performs the
        // synchronization and checked replay for this case.
        if constexpr (W == 4)
            return 0;
        if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()) || *fault)
            return 3;
        if (*retry && W != 4) {
            *retry = 0;
            ++misses;
            read<W, 8><<<dim3(v.n / 32, 2), 256>>>(q.group, q.packed, fault, retry);
        }
#endif
    } else if (v.n <= 512)
        shared<W, 1, 32, 2><<<v.n / 32, 1024>>>(q.group, q.packed, fault, retry);
    else if constexpr (W == 4) {
        if (v.cols > 8192 || v.n >= 8192)
            shared<4, 1, 8, 2><<<v.n / 32, 256>>>(q.group, q.packed, fault, retry);
        else
            shared<4, 1, 16><<<v.n / 32, 512>>>(q.group, q.packed, fault, retry);
    } else if (v.cols > 8192 && W == 10)
        shared<W, 1, 8, 2><<<v.n / 32, 256>>>(q.group, q.packed, fault, retry);
    else
        shared<W, 1, 8, 4><<<v.n / 32, 256>>>(q.group, q.packed, fault, retry);
    return 0;
}
static int lookup(const Route &q, int *fault, int *retry) {
    const auto &v = q.group.lane[0];
    *retry = 0;
#ifdef XOS_COMPACT
    if (Grid::tiles && q.multi && q.compact && mma && !q.packed.rom) {
        direct_digits<<<v.cols / 128, 128>>>(q.group, retry);
    } else
#endif
    {
        stream::reset<<<1, stream::limit / 128>>>();
        if (q.compact)
            direct<<<dim3(v.cols / 128, q.multi ? stream::batch : 1), 128>>>(q.group);
        else
            stream::certify<<<dim3(v.cols / 4, q.multi ? stream::batch : 1), 128>>>(q.group);
    }
    int rc = !q.packed.rom  ? traverse<4>(q, fault, retry)
             : q.packed.row ? traverse<10>(q, fault, retry)
                            : traverse<12>(q, fault, retry);
    if (rc)
        return rc;
    if (check(cudaGetLastError()) || check(cudaDeviceSynchronize()))
        return 3;
    if (*fault)
        return *fault;
    ++reads;
    if (*retry)
        ++misses;
    return *retry;
}
} // namespace book

unsigned gpu_prepare(const Buffer *files, const int *fds, unsigned count, size_t bytes) {
    return book::prepare(files, fds, count, bytes);
}
