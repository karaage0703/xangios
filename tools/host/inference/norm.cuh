// A fully matched SUBLEQ row worker has no inter-row dependencies.
namespace normal {
struct View {
    I *x, *factor;
    const I *lut;
    I rows, bits;
};
static bool decode(const Machine *m, I pc, unsigned width, View *v) {
    for (const auto &d : table) {
        if (d.pc != pc)
            continue;
        if ((unsigned)pc >= m->count || (unsigned)d.n > m->count - pc ||
            (unsigned)d.ram >= m->ports || (unsigned)d.rom >= m->ports ||
            (unsigned)d.rows > width || width > unsigned(INT_MAX - d.rows) ||
            m->watchdog < (uint64_t)d.n * 128)
            return false;
        const Port &a = m->bank[d.ram], &b = m->bank[d.rom];
        if (d.lut < 0) {
            if (!a.ram || !b.ram || d.ram == d.rom || a.size < d.x + 16u * d.rows ||
                b.size < (d.lut == -29 ? 3u : 2u) * d.rows || d.rows % 8 || d.rows > 65535 * 8)
                return false;
        } else if (!a.ram || !b.rom || b.ram || b.medium || a.size < d.x + 128u * d.rows ||
                   a.size < d.f + (unsigned)d.rows || b.size < d.lut + 24576u)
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

        if (d.lut < 0)
            *v = {a.ram + d.x, b.ram, nullptr, d.rows, -d.lut};
        else
            *v = {a.ram + d.x, a.ram + d.f, b.rom + d.lut, d.rows, 0};
        return true;
    }
    return false;
}
static __device__ __noinline__ void replay(const Machine &m, const I *initial, I pc, unsigned width,
                                           int *err) {
    if (threadIdx.x)
        return;
    I r[CELLS];
    for (unsigned i = 0; i < m.registers; i++)
        r[i] = initial[i];
    r[LANE] = blockIdx.x;
    r[LANES] = width;
    int fault = clock_lane(&m, r, pc, 1);
    if (fault)
        atomicMax(err, fault);
}
constexpr I c = 1 << 29;
static __global__ void run(Machine m, const I *initial, I pc, unsigned width, View v, int *err) {
    __shared__ I low[128], high[128], gain;
    I id = threadIdx.x;
    I *cell = v.x + 128 * blockIdx.x + id;
    I x = *cell;
    if (__syncthreads_or(interrupted(0))) {
        if (!id)
            atomicMax(err, 4);
        return;
    }
    I r[24] = {x};
    r[18] = -c;
    r[20] = c;
    r[21] = -1;
    r[22] = 1;
    if (__syncthreads_or(x <= -c || x >= c || straight_squares21(r))) {
        replay(m, initial, pc, width, err);
        return;
    }
    // Sum the exact base-2^29 limbs. Both the individual products and the
    // carries are nonnegative. No earlier prefix can exceed the final sum.
    low[id] = r[10];
    high[id] = r[9];
    __syncthreads();
    if (!id) {
        long long a = 0, b = 0;
        for (int i = 0; i < 128; i++) {
            a += high[i];
            b += low[i];
        }
        a += b >> 29;
        gain = c;
        if (a <= INT_MAX) {
            I q[24] = {(I)a};
            for (int j = 0; j < 5; j++)
                q[3 + j] = -(4096 << (4 * j));
            for (int j = 0; j < 6; j++)
                q[11 + j] = 4096 * j;
            q[18] = -c;
            q[20] = c;
            q[21] = -1;
            q[22] = 1;
            if (!straight_index(q) && (unsigned)q[9] < 24576)
                gain = v.lut[q[9]];
        }
    }
    __syncthreads();
    I out[24] = {x, gain};
    out[18] = -c;
    out[20] = c;
    out[21] = -1;
    out[22] = 1;
    if (__syncthreads_or(gain <= -c || gain >= c || straight_mul20(out))) {
        replay(m, initial, pc, width, err);
        return;
    }
    if (!id)
        v.factor[blockIdx.x] = gain;
    *cell = out[9];
}
// One 16-thread subgroup replaces the 16 ordered square instructions.
// The sum of the two nonnegative limbs fits in two 64-bit temporaries.
// Overflow of any accumulated high limb is equivalent to overflow at the end.
static __global__ void parts(View v, int *err) {
    if (__any_sync(0xffffffff, interrupted(0))) {
        atomicMax(err, 4);
        return;
    }
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    I x = v.x[i];
    I r[24] = {x};
    r[18] = -c;
    r[20] = c;
    r[21] = -1;
    r[22] = 1;
    int failed = x <= -c || x >= c;
    if (!failed && v.bits == 29) {
        long long square = static_cast<long long>(x) * x;
        r[9] = square >> 29;
        r[10] = square & (c - 1);
    } else if (!failed)
        failed = v.bits == 21   ? straight_squares21(r)
                 : v.bits == 20 ? straight_squares20(r)
                                : straight_squares16(r);
    if (__any_sync(0xffffffff, failed)) {
        atomicMax(err, 2);
        return;
    }
    long long hi = r[9], lo = r[10];
    for (int k = 8; k; k >>= 1) {
        hi += __shfl_down_sync(0xffffffff, hi, k, 16);
        lo += __shfl_down_sync(0xffffffff, lo, k, 16);
    }
    if (!(i & 15)) {
        hi += lo >> 29;
        if (v.bits == 29) {
            v.factor[i / 16 + 2 * v.rows] = hi >> 29;
            hi &= c - 1;
        }
        if (hi > INT_MAX)
            atomicMax(err, 3);
        else {
            v.factor[i / 16] = hi;
            v.factor[i / 16 + v.rows] = lo & (c - 1);
        }
    }
}
} // namespace normal
