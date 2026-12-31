// Worker registers are private and discarded on return. Recognize the exact
// copy LANE, branch if rows <= LANE, jump HALT sequence. An idle lane has
// no other reads, writes or forks. Positive rows and a bounded lane number
// guarantee the single comparison cannot overflow. Retain the logical width.
#ifndef XOS_IDLE_H
#define XOS_IDLE_H
static unsigned active_lanes(const Machine *m, I entry, unsigned width) {
    auto block = [](const Block &b, unsigned n, I in, I out, I next) {
        return b.code->n == n && b.base == 24 && b.inputs == in && b.outputs == out &&
               !b.fork && b.next == next;
    };
    auto pin = [](Pin p, I reg, I port, I addr) {
        return p.reg == reg && p.port == port && p.address == addr;
    };
    auto opcode = [](Op op, I a, I b, I t) {
        return op.a == a && op.b == b && op.jump == t;
    };
    if (m->watchdog < 3 || entry < 0 || (unsigned)entry + 2 >= m->count)
        return width;
    const Block &a = m->blocks[entry], &b = m->blocks[entry + 1];
    if (!block(a, 1, 2, 1, entry + 1) || !opcode(a.code->ops[0], 23, 0, 1) ||
        !pin(a.in[0], 24, REGISTER, LANE) || !pin(a.in[1], 47, VALUE, 0) ||
        a.out[0].port != REGISTER || a.out[0].address != 24 || a.out[0].reg <= MODEL_SIZE ||
        (unsigned)a.out[0].reg >= m->registers || !block(b, 5, 4, 0, -3 - 26))
        return width;
    const Op *op = b.code->ops;
    if (!opcode(op[0], 1, 0, 5) || !opcode(op[1], 2, 2, 2) || !opcode(op[2], 19, 19, 3) ||
        !opcode(op[3], 3, 19, 4) || !opcode(op[4], 19, 2, 5))
        return width;
    I rows = b.in[0].address, end = b.in[2].address;
    if (rows <= 0 || (unsigned)rows >= width || (unsigned)end >= m->count ||
        !pin(b.in[0], 24, VALUE, rows) || !pin(b.in[1], 25, REGISTER, a.out[0].reg) ||
        !pin(b.in[2], 26, VALUE, end) || !pin(b.in[3], 27, VALUE, entry + 2))
        return width;
    const Block &h = m->blocks[end];
    if (!block(h, 1, 2, 0, -3 - 24) || !opcode(h.code->ops[0], 23, 0, 1) ||
        !pin(h.in[0], 24, VALUE, HALT) || !pin(h.in[1], 47, VALUE, 0))
        return width;
    return (unsigned)rows;
}
#endif
