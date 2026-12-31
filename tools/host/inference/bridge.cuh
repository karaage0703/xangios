// One worker per position in the original tape. Verify both complete
// normalization loops, including carry propagation and gain lookups.
namespace consecutive {
struct View {
    const I *values, *rom, *extra;
    I *state, *dest;
    const uint16_t *post, *pre;
    int plut, qlut, pt, qt, cols, count;
};
static unsigned runs;
static bool decode(const Machine *m, const I *initial, I pc, unsigned width, View *v) {
    for (const auto &d : table) {
        if (d.pc != pc)
            continue;
        if ((unsigned)pc >= m->count || (unsigned)d.n > m->count - pc ||
            (unsigned)d.count >= m->registers || m->watchdog < (uint64_t)d.n * (d.cols + 2))
            return false;
        const int count = initial[d.count];
        if (count <= 0 || count > d.limit || width < unsigned(count) ||
            width > unsigned(INT_MAX - count) || d.limit > 64 || d.cols > 8192 || d.cols % 128 ||
            d.cols <= 0)
            return false;
        for (int id : {d.values, d.state, d.dest, d.rom, d.extra, d.post, d.pre})
            if ((unsigned)id >= m->ports)
                return false;
        const auto &a = m->bank[d.values], &b = m->bank[d.state], &c = m->bank[d.dest];
        const auto &r = m->bank[d.rom], &e = m->bank[d.extra];
        const auto &p = m->bank[d.post], &q = m->bank[d.pre];
        const unsigned cells = d.cols * count;
        if (!a.ram || !b.ram || !c.ram || a.size < cells || b.size < cells || c.size < cells ||
            a.ram == b.ram || a.ram == c.ram || b.ram == c.ram || !r.rom || !e.rom || r.ram ||
            e.ram || r.medium || e.medium || r.size < d.plut + 65536u || r.size < d.qlut + 65536u ||
            r.size < d.pt + 24576u || r.size < d.qt + 24576u || e.size < 5u * 4096u || !p.medium ||
            !q.medium || p.size < (unsigned)d.cols || q.size < (unsigned)d.cols)
            return false;
        const Program *matched[sizeof tapes / sizeof *tapes] = {};
        for (I j = 0; j < d.n; ++j) {
            const auto &l = lines[d.start + j];
            const Block &line = m->blocks[pc + j];
            if (line.base != l.base || line.next != l.next || line.fork != l.fork ||
                line.inputs != l.inputs || line.outputs != l.outputs)
                return false;
            if (line.code != matched[l.key]) {
                const auto &t = tapes[l.key];
                if (line.code->n != t.n || memcmp(line.code->ops, t.data, t.n * sizeof(Op)))
                    return false;
                matched[l.key] = line.code;
            }
            if ((l.inputs && memcmp(line.in, wires + l.first, l.inputs * sizeof(Pin))) ||
                (l.outputs &&
                 memcmp(line.out, wires + l.first + l.inputs, l.outputs * sizeof(Pin))))
                return false;
        }

        *v = {a.ram,  r.rom,  e.rom, b.ram, c.ram,  p.medium, q.medium,
              d.plut, d.qlut, d.pt,  d.qt,  d.cols, count};
        return true;
    }
    return false;
}
static __device__ I middle[64 * 8192], factor[64];
// Sum quotient and remainder separately. For the post norm, at
// most 8192 squares below 2^58 contribute less than 2^50 whole
// units and less than 2^34 fractional units altogether.
template <bool post> static __global__ void factorize(View v, int *err) {
    constexpr int bits = post ? 21 : 20;
    int row = blockIdx.x;
    __shared__ unsigned long long total, tail;
    if (!threadIdx.x) {
        total = 0;
        tail = 0;
    }
    __syncthreads();
    const I *src = (post ? v.values : middle) + row * v.cols;
    bool failed = interrupted(0);
    unsigned long long subtotal = 0, fraction = 0;
    for (int i = threadIdx.x; i < v.cols; i += blockDim.x) {
        long long x = src[i];
        if (x <= -(1 << 29) || x >= (1 << 29)) {
            failed = true;
            x = 0;
        }
        unsigned long long s = x * x;
        subtotal += s >> bits;
        fraction += s & ((1u << bits) - 1);
    }
    for (int k = 16; k; k >>= 1) {
        subtotal += __shfl_down_sync(0xffffffff, subtotal, k);
        fraction += __shfl_down_sync(0xffffffff, fraction, k);
    }
    if (!(threadIdx.x & 31)) {
        atomicAdd(&total, subtotal);
        atomicAdd(&tail, fraction);
    }
    if (__syncthreads_or(failed)) {
        if (!threadIdx.x) {
            factor[row] = 0;
            atomicMax(err, 2);
        }
        return;
    }
    if (!threadIdx.x) {
        auto t = total + (tail >> bits);
        if (!post && t > INT_MAX) {
            factor[row] = 0;
            atomicMax(err, 2);
            return;
        }
        int group = 0;
        while (t >= 4096 && group < (post ? 10 : 5)) {
            t >>= 4;
            ++group;
        }
        if (t >= 4096) {
            factor[row] = 0;
            atomicMax(err, 2);
            return;
        }
        int index = group * 4096 + int(t);
        factor[row] = index < 24576 ? v.rom[(post ? v.pt : v.qt) + index] : v.extra[index - 24576];
    }
}
template <bool post> static __global__ void apply(View v, int *err) {
    int j = threadIdx.x + blockIdx.x * 128;
    int k = blockIdx.y * v.cols + j;
    I x = post ? v.values[k] : middle[k];
    int f = 0;
    int a = series::limb<post ? 20 : 15>(x, factor[blockIdx.y], f);
    int gain = v.rom[(post ? v.plut : v.qlut) + (post ? v.post : v.pre)[j]];
    int value = f ? 0 : series::limb<16>(a, gain, f);
    if (post && !f && (value == INT_MIN || subtract(v.state[k], -value, &value)))
        f = 2;
    if (f || interrupted(0))
        atomicMax(err, 2);
    if (post)
        middle[k] = value;
    else
        v.dest[k] = value;
}
static __global__ void commit(View v, int *err) {
    int i = threadIdx.x + blockIdx.x * 128;
    if (!*err)
        v.state[i] = middle[i];
}
static void run(View v, int *err) {
    ++runs;
    dim3 grid(v.cols / 128, v.count);
    factorize<true><<<v.count, 256>>>(v, err);
    apply<true><<<grid, 128>>>(v, err);
    factorize<false><<<v.count, 256>>>(v, err);
    apply<false><<<grid, 128>>>(v, err);
    commit<<<v.cols * v.count / 128, 128>>>(v, err);
}
} // namespace consecutive
