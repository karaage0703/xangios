// Recognize the complete linked stream, including bounds tests and the
// return-to-guest jump. Specialize only disjoint one-row workers.
namespace cells {
struct View {
    const I *x, *y, *lut;
    I *out;
    const Program *program;
    const uint16_t *words;
    I n, kind, length, vocab;
    I *best;
};
static bool decode(const Machine *m, I pc, unsigned width, View *out) {
    int lo = 0, hi = sizeof(table) / sizeof(table[0]);
    while (lo < hi) {
        int mid = (lo + hi) / 2;
        if (table[mid].pc < pc)
            lo = mid + 1;
        else if (table[mid].pc > pc)
            hi = mid;
        else {
            const auto &d = table[mid];
            if ((unsigned)pc >= m->count || (unsigned)d.n > m->count - pc ||
                (unsigned)d.ram >= m->ports || (unsigned)d.rom >= m->ports ||
                (unsigned)d.medium >= m->ports || !width || width > unsigned(INT_MAX - d.rows) ||
                m->watchdog < (uint64_t)d.n * (1 + (d.rows + width - 1) / width))
                return false;
            const auto &r = m->bank[d.ram], &b = m->bank[d.rom], &c = m->bank[d.medium];
            if (d.kind == 6) {
                if (!r.ram || r.size < d.x + unsigned(d.rows) ||
                    r.size < d.dest + unsigned(d.length) || r.size <= unsigned(d.y) ||
                    r.size <= unsigned(d.lut) || m->watchdog < (uint64_t)d.n * (1 + d.rows))
                    return false;
            } else if (d.kind == 7) {
                if (!r.ram || r.size <= unsigned(d.dest) || !c.ram || c.size < 2u * d.rows ||
                    d.ram == d.medium)
                    return false;
            } else {
                if (!r.ram || !b.rom || b.ram || b.medium || r.size < d.dest + unsigned(d.rows))
                    return false;
                if (d.kind == 5) {
                    if (r.size <= unsigned(d.x) || r.size < d.y + unsigned(d.length) || !c.medium ||
                        c.ram || c.rom || c.size < d.rows * unsigned(d.vocab) ||
                        b.size < d.lut + 65536u)
                        return false;
                } else if (r.size < d.x + unsigned(d.rows) || r.size < d.y + unsigned(d.rows) ||
                           (d.kind == 4 && b.size < d.lut + 65537u))
                    return false;
            }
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
            if (d.kind == 7)
                *out = {
                    c.ram, c.ram + d.rows, nullptr, r.ram + d.dest, nullptr, nullptr, d.rows, 7, 0,
                    0,     nullptr};
            else
                *out = {r.ram + d.x,
                        r.ram + d.y,
                        d.kind == 6 ? nullptr : b.rom + d.lut,
                        r.ram + d.dest,
                        m->blocks[d.kernel].code,
                        c.medium,
                        d.rows,
                        d.kind,
                        d.length,
                        d.vocab,
                        d.kind == 6 ? r.ram + d.lut : nullptr};
            return true;
        }
    }
    return false;
}
static int retire(View v) {
    constexpr I C = 1 << 29;
    if (v.kind == 7) {
        I high = 0, low = 0;
        for (int i = 0; i < v.n; i++) {
            if (!(i & 255) && Flag(cancelled).load(cuda::memory_order_relaxed))
                return 4;
            I a = v.x[i], b = v.y[i];
            if (a < 0 || a > INT_MAX - high || unsigned(b) >= C)
                return 3;
            high -= -a;
            low -= -b;
            if (low >= C) {
                if (high == INT_MAX)
                    return 3;
                high -= -1;
                low -= C;
            }
        }
        *v.out = high;
        return 0;
    }
    unsigned pos = *v.y;
    if (pos >= unsigned(v.length))
        return 3;
    I score = -C, id = 0;
    for (int i = 0; i < v.n; i++) {
        if (!(i & 2047) && Flag(cancelled).load(cuda::memory_order_relaxed))
            return 4;
        I x = v.x[i];
        if (x <= -C || x >= C)
            return 3;
        if (x - score > 0) {
            score = x;
            id = i;
        }
    }
    v.out[pos] = id;
    *v.best = score;
    return 0;
}
static int select(View v) {
    unsigned pos = *v.x;
    if (pos >= unsigned(v.length))
        return 3;
    unsigned id = v.y[pos];
    if (id >= unsigned(v.vocab))
        return 3;
    const uint16_t *src = v.words + size_t(v.n) * id;
    for (int i = 0; i < v.n; ++i) {
        if (!(i & 2047) && Flag(cancelled).load(cuda::memory_order_relaxed))
            return 4;
        I value = v.lut[src[i]];
        if (value >= (1 << 29) || value < INT_MIN + (1 << 29) - 1)
            return 3;
        v.out[i] = value;
    }
    return 0;
}
template <int k> static __device__ inline I shift(I v, int &fault) {
    if (v == INT_MIN) {
        fault = 3;
        return 0;
    }
    I q = (unsigned(v < 0 ? -v : v) + (1u << (k - 1))) >> k;
    return v < 0 ? -q : q;
}
static __device__ __noinline__ I slow(const Program *program, I a, I b, int &fault) {
    I r[24] = {a, b};
    r[18] = -(1 << 29);
    r[20] = 1 << 29;
    r[21] = -1;
    r[22] = 1;
    fault = run_slot(program, r) ? 3 : 0;
    return r[9];
}
static __global__ void run(View v, int *error) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= v.n)
        return;
    if (interrupted(0)) {
        atomicMax(error, 4);
        return;
    }
    I x = v.x[i], res = 0;
    int f = 0;
    switch (v.kind) {
    case 1: {
        I low = shift<8>(v.y[i], f), high = 0;
        if (subtract(x, -low, &high))
            f = 3;
        res = shift<2>(high, f);
        break;
    }
    case 2:
        res = series::bucket(x, f);
        break;
    case 4:
        if (unsigned(x) > 65536u)
            f = 3;
        else
            res = v.lut[x];
        break;
    case 18:
    case 21: {
        I y = v.y[i];
        res = v.kind == 18 ? series::limb<18>(x, y, f) : series::limb<21>(x, y, f);
        if (f == 2)
            res = slow(v.program, x, y, f);
        break;
    }
    default:
        f = 3;
    }
    if (f)
        atomicMax(error, f);
    else
        v.out[i] = res;
}
} // namespace cells
