// Independent scores feed an ordered scan per head. Program, successor
// and wire comparisons include every loop edge and immediate, not just the PC.
namespace hist {
struct View {
    const I *q, *kv, *cosine, *sine, *plus, *sigmoid;
    I *out;
    I gain, pos, slot, count, local, ring, batch, begin;
    const I *tree;
};
static bool decode(const Machine *m, const I *initial, I pc, unsigned width, View *v) {
    if (width < 32 || pc < 0)
        return false;
    for (const auto &d : table) {
        if (d.pc != pc)
            continue;
        if ((unsigned)pc >= m->count || (unsigned)d.n > m->count - pc ||
            (unsigned)d.ram >= m->ports || (unsigned)d.rom >= m->ports ||
            (unsigned)d.kv >= m->ports || d.ram == d.kv)
            return false;
        const Port &a = m->bank[d.ram], &b = m->bank[d.rom], &c = m->bank[d.kv];
        if (!a.ram || !b.rom || b.ram || b.medium || !c.ram || a.size < d.q + 4096u ||
            a.size < d.output + 4096u || a.size <= (unsigned)d.pos || a.size <= (unsigned)d.slot ||
            c.size < d.count * 512ull || b.size < d.plus + 65537u || b.size < d.sigmoid + 65537u ||
            (d.local &&
             (b.size < d.cosine + 128ull * d.count || b.size < d.sine + 128ull * d.count)))
            return false;
        I pos = a.ram[d.pos], slot = d.ring ? a.ram[d.slot] : 0;
        if ((unsigned)pos >= (unsigned)d.length || (unsigned)slot >= (unsigned)d.count ||
            (!d.ring && pos >= d.count) ||
            (!d.limit && d.output < d.q + 4096 && d.q < d.output + 4096) ||
            m->watchdog < (uint64_t)d.n * 256 * (pos + 2))
            return false;
        if ((unsigned)d.query >= m->ports || (unsigned)d.result >= m->ports)
            return false;
        const auto &query = m->bank[d.query], &result = m->bank[d.result];
        I begin = 0, batch = 0;
        if (d.limit) {
            if (d.ring || pos >= max_history || (unsigned)d.origin >= m->registers)
                return false;
            begin = initial[d.origin];
            if (begin < 0 || begin >= pos || pos - begin >= d.limit || d.limit > 64)
                return false;
            unsigned rows = pos - begin + 1;
            batch = rows - (begin == 0);
            if (width < 32u * batch || width > INT_MAX - 32u * batch || !query.ram || !result.ram ||
                d.query == d.result || d.query == d.kv || d.query == d.ram || d.result == d.kv ||
                d.result == d.ram || query.size < 4096u * rows || result.size < 4096u * rows)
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
        *v = {query.ram + d.q,
              c.ram,
              b.rom + d.cosine,
              b.rom + d.sine,
              b.rom + d.plus,
              b.rom + d.sigmoid,
              result.ram + d.output,
              d.gain,
              pos,
              slot,
              d.count,
              d.local,
              d.ring,
              batch,
              begin,
              nullptr};
#ifdef XOS_PROPOSALS
        constexpr int hd[] = {XOS_PROPOSALS};
        if (hd[6] >= m->registers)
            return false;
        if (batch && initial[hd[6]] > 0) {
            if (batch > 16 || !begin || hd[7] >= m->ports || !m->bank[hd[7]].ram ||
                m->bank[hd[7]].size < 304)
                return false;
            v->tree = m->bank[hd[7]].ram;
            for (int r = 0; r < batch; r++) {
                int depth = v->tree[32 + r];
                if (depth < 0 || depth > r)
                    return false;
                for (int k = 0; k <= depth; k++)
                    if ((unsigned)v->tree[48 + r * 16 + k] > (unsigned)r)
                        return false;
            }
        }
#endif
        return true;
    }
    return false;
}

// Each arithmetic operator below is the generated 24-cell code for the
// checked tape. A guard miss retries the complete worker with clock_lane.
template <int op> static __device__ __forceinline__ I step(I a, I b, int &fault) {
    if (fault)
        return 0;
    if constexpr (op == 0)
        return series::limb<16>(a, b, fault);
    if constexpr (op == 1)
        return series::limb<10>(a, b, fault);
    if constexpr (op == 2)
        return series::bucket(a, fault);
    I r[24] = {a, b, 0, op == 2 ? 32768 : 0, op == 2 ? 65536 : 0};
    r[18] = -(1 << 29);
    r[20] = 1 << 29;
    r[21] = -1;
    r[22] = 1;
    int e;
    if constexpr (op == 0)
        e = straight_mul16(r);
    if constexpr (op == 1)
        e = straight_mul10(r);
    if constexpr (op == 2)
        e = straight_logistic(r);
    if constexpr (op == 3)
        e = straight_maximum(r);
    if constexpr (op == 4)
        e = straight_sum(r);
    if constexpr (op == 5)
        e = straight_difference(r);
    if (e)
        fault = e == 2 ? 2 : 3;
    return r[op < 2 ? 9 : op == 2 ? 2 : 1];
}

// Each launch reads only the current Q, keys, values and immutable tables.
// Scratch is bounded independently of the number of visible positions.
// Only a continuation within the same dispatch reads the carry cells.
constexpr int tile = 1024;
struct Score {
    I value;
    int fault;
};
// A batch fits in one tile. The decoder bounds z by 64 and t by max_history.
static_assert(max_history <= tile);
static __device__ Score scores[32 * 64 * max_history];
static __device__ int cell(View v, int h, int t) {
    return v.batch ? (blockIdx.z * 32 + h) * max_history + t : h * tile + t;
}
static __device__ I values[32][128], normalizer[32];

static __device__ const I *key(View v, int h, int j) {
    if (v.tree && j >= v.begin)
        j = v.begin + v.tree[48 + 16 * blockIdx.z + j - v.begin];
    int slot = v.ring ? v.slot - (v.pos - j) : j;
    if (slot < 0)
        slot += v.count;
    return v.kv + 512ull * slot + 128 * (h >> 4);
}

// Q and K do not depend on an earlier output. Within one dot product
// keep the subtraction order, including overflows that later cancel.
static __global__ void prepare(View v, int from) {
    constexpr unsigned mask = 0xffffffff;
    int lane = threadIdx.x & 31, h = blockIdx.x, j = from + blockIdx.y * 4 + threadIdx.x / 32;
    if (v.batch) {
        v.pos = v.begin + (v.begin == 0) + blockIdx.z;
        v.q += 4096 * (v.pos - v.begin);
        if (v.tree)
            v.pos = v.begin + v.tree[32 + blockIdx.z];
    }
    if (j > v.pos)
        return;
    int fault = interrupted(0) ? 4 : 0;
    int start = lane * 4;
    auto read = [](const I *a) { return make_int4(a[0], a[1], a[2], a[3]); };
    const I *q = v.q + 128 * h;
    int4 qa = read(q + start), kb = read(key(v, h, j) + start);
    I x[] = {qa.x, qa.y, qa.z, qa.w}, y[] = {kb.x, kb.y, kb.z, kb.w};
    if (v.local) {
        int k = 128 * (v.pos - j) + start;
        int4 c = read(v.cosine + k), s = read(v.sine + k), u = read(q + (start ^ 64));
        I r[] = {u.x, u.y, u.z, u.w}, cos[] = {c.x, c.y, c.z, c.w}, sin[] = {s.x, s.y, s.z, s.w};
#pragma unroll
        for (int i = 0; i < 4; ++i) {
            I a = step<0>(x[i], cos[i], fault), b = step<0>(r[i], sin[i], fault);
            x[i] = step<4>(b, a, fault);
        }
    }
    // Four consecutive terms per lane. Translate the extrema of
    // all four prefixes by the preceding lanes' total. This catches
    // overflow even when the next term cancels it.
    long long total = 0, low = 0, high = 0;
#pragma unroll
    for (int i = 0; i < 4; ++i) {
        I v1 = step<1>(x[i], y[i], fault);
        if (v1 == INT_MIN)
            fault = max(fault, 3);
        total += v1;
        low = min(low, total);
        high = max(high, total);
    }
    long long here = total;
#pragma unroll
    for (int delta = 1; delta < 32; delta *= 2) {
        long long previous = __shfl_up_sync(mask, total, delta);
        if (lane >= delta)
            total += previous;
    }
    if (total - here + low < INT_MIN || total - here + high > INT_MAX)
        fault = max(fault, 3);
    I score = 0;
    if (lane == 31 && !fault)
        score = step<0>(I(total), v.gain, fault);
    int worst = fault;
#pragma unroll
    for (int d = 1; d < 32; d *= 2)
        worst = max(worst, __shfl_xor_sync(mask, worst, d));
    if (lane == 31)
        scores[cell(v, h, j - from)] = {score, worst};
}

// All four warps follow the same score sequence. Recompute the
// coefficient per lane so the 128 independent value cells do not
// need to synchronize at every position. Each carries one pending
// update, independent of the next coefficient lookup.
static __global__ void merge(View v, int first, int from, int n, int *error) {
    const int i = threadIdx.x, h = blockIdx.x;
    if (v.batch) {
        v.pos = v.begin + (v.begin == 0) + blockIdx.z;

        v.out += 4096 * (v.pos - v.begin);
        if (v.tree)
            v.pos = v.begin + v.tree[32 + blockIdx.z];
        n = v.pos + 1;
    }
    I old = from == first ? 0 : values[h][i];
    I lse = from == first ? 0 : normalizer[h];
    // Read the incoming carry in all warps before lane zero replaces it.
    __syncthreads();
    const Score *seq = scores + cell(v, h, 0);
    int fault = 0;
    I coefficient = 0, value = 0;
    for (int t = 0; t < n; t++) {
        if (!(t & 31) && interrupted(0)) {
            atomicMax(error, 4);
            return;
        }
        const Score next = seq[t];
        const I incoming = key(v, h, from + t)[i + 256];
        if (t) {
            if (from + t - 1 == first)
                old = value;
            else {
                I d = step<5>(old, value, fault);
                I update = step<0>(d, coefficient, fault);
                old = step<4>(update, old, fault);
            }
        }
        value = incoming;
        fault = max(fault, next.fault);
        if (from + t == first)
            lse = next.value;
        else {
            I delta = step<5>(lse, next.value, fault);
            I index = step<2>(delta, 0, fault);
            if ((unsigned)index > 65536u) {
                fault = max(fault, 3);
                index = 0;
            }
            I high = step<3>(next.value, lse, fault);
            lse = step<4>(v.plus[index], high, fault);
            coefficient = v.sigmoid[index];
        }
    }
    if (from + n - 1 == first)
        old = value;
    else {
        I d = step<5>(old, value, fault);
        I update = step<0>(d, coefficient, fault);
        old = step<4>(update, old, fault);
    }
    if (fault) {
        atomicMax(error, fault == 4 ? 4 : 2);
        return;
    }
    if (from + n <= v.pos) {
        if (!i)
            normalizer[h] = lse;
        values[h][i] = old;
    } else
        v.out[h * 128 + i] = old;
}
} // namespace hist
