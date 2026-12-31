namespace joined {
struct View {
    const I *x, *factor, *lut;
    const uint16_t *word;
    I *tmp, *dest, *state;
    I rows, bits, guard;
};
static bool decode(const Machine *m, I pc, unsigned width, View *v) {
    for (const auto &d : table) {
        if (d.pc != pc)
            continue;
        if ((unsigned)pc >= m->count || (unsigned)d.n > m->count - pc ||
            (unsigned)d.ram >= m->ports || (unsigned)d.rom >= m->ports ||
            (unsigned)d.medium >= m->ports || (unsigned)d.rows > width ||
            width > unsigned(INT_MAX - d.rows) || m->watchdog < (uint64_t)d.n + 1)
            return false;
        const Port &a = m->bank[d.ram], &b = m->bank[d.rom], &c = m->bank[d.medium];
        if (!a.ram || !b.rom || b.ram || b.medium || !c.medium || a.size < d.x + unsigned(d.rows) ||
            a.size <= unsigned(d.f) || a.size < d.tmp + unsigned(d.rows) ||
            a.size < d.dest + unsigned(d.rows) ||
            (d.state >= 0 && a.size < d.state + unsigned(d.rows)) || b.size < d.lut + 65536u ||
            c.size < unsigned(d.rows))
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

        *v = {a.ram + d.x,
              a.ram + d.f,
              b.rom + d.lut,
              c.medium,
              a.ram + d.tmp,
              a.ram + d.dest,
              d.state < 0 ? nullptr : a.ram + d.state,
              d.rows,
              d.bits,
              d.guard};
        return true;
    }
    return false;
}
static __device__ __noinline__ void original(const Machine &m, const I *initial, I pc,
                                             unsigned width, int i, int *err) {
    I cells[CELLS];
    for (unsigned j = 0; j < m.registers; j++)
        cells[j] = initial[j];
    cells[LANE] = i;
    cells[LANES] = width;
    int e = clock_lane(&m, cells, pc, 1);
    if (e)
        atomicMax(err, e);
}
static __global__ void run(Machine m, const I *initial, I pc, unsigned width, View v, int *err) {
    int i = blockDim.x * blockIdx.x + threadIdx.x;
    if (i >= v.rows)
        return;
    if (interrupted(0)) {
        atomicMax(err, 4);
        return;
    }
    int f = 0;
    I x = v.x[i], factor = *v.factor;
    I a = v.bits == 15 ? series::limb<15>(x, factor, f) : series::limb<20>(x, factor, f);
    I gain = v.lut[v.word[i]];
    if (v.guard && gain >= (1 << 29))
        f = 3;
    I result = f ? 0 : series::limb<16>(a, gain, f);
    I state = 0;
    if (!f && v.state && (result == INT_MIN || subtract(v.state[i], -result, &state)))
        f = 3;
    if (f) {
        original(m, initial, pc, width, i, err);
        return;
    }
    v.tmp[i] = gain;
    v.dest[i] = result;
    if (v.state)
        v.state[i] = state;
}
} // namespace joined
