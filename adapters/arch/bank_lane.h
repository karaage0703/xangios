/* One checked execution lane. Included by the CPU and CUDA drivers after
 * defining run_slot, fork_lanes and (optionally) the pair decoder. */
#ifndef XOS_BANK_LANE_H
#define XOS_BANK_LANE_H

static XOS_LANE inline unsigned at(const I *r, I a) { return a < 0 ? ~a : r[a]; }

static XOS_LANE int clock_lane(const Machine *m, I *r, I pc, int worker) {
    uint64_t left = m->watchdog;
    while (pc != HALT) {
#ifdef XOS_INTERRUPTED
        if (XOS_INTERRUPTED(left))
            return 4;
#endif
        if (!left)
            return 4;
        if ((unsigned)pc >= m->count)
            return 3;
        const Block *b = &m->blocks[pc];
#ifdef XOS_PREDECODE
#ifdef XOS_LOOP_FIRST
        // CPU loops use the upper range of decoder IDs. Reserve enough
        // fuel for a whole pass or resume the ordinary clock at this PC.
        if (b->pair >= XOS_LOOP_FIRST) {
            if (left >= XOS_LOOP_FUEL) {
                int fault = run_loop(b->pair, m, r, &pc, &left);
                if (fault)
                    return fault;
                continue;
            }
        } else
#endif
        // Leave a final single step to the interpreter. A rejected pair
        // has no externally visible writes, so we can discard its locals.
        if (b->pair && left >= 2) {
            int fault = run_pair(b->pair, m, r, &pc, &left);
            if (fault)
                return fault;
            continue;
        }
#endif
        --left;
        for (int i = 0; i < b->inputs; i++) {
            Pin a = b->in[i];
            if (a.port == VALUE)
                r[a.reg] = a.address;
            else if (a.port == REGISTER)
                r[a.reg] = r[a.address];
            else {
                Port p = m->bank[a.port];
                unsigned addr = at(r, a.address);
                if (addr >= p.size)
                    return 3;
                r[a.reg] = p.medium ? p.medium[addr] : p.rom[addr];
            }
        }
#ifdef XOS_UNROLLED
        if (b->unrolled) {
            // The compact GPU path leaves the input cells intact and
            // returns 2 if it needs the full checked interpreter.
            int result = unrolled(b->unrolled, r + b->base);
            if (result == 2)
                result = run_slot(b->code, r + b->base);
            if (result)
                return 3;
        } else
#endif
        if (run_slot(b->code, r + b->base))
            return 3;
        for (int i = 0; i < b->outputs; i++) {
            Pin a = b->out[i];
            if (a.port == REGISTER)
                r[a.reg] = r[a.address];
            else {
                Port p = m->bank[a.port];
                unsigned addr = at(r, a.address);
                if (!p.ram || addr >= p.size)
                    return 3;
                p.ram[addr] = r[a.reg];
            }
        }
        if (b->fork) {
            // Hardware fan-out. The program supplies a PC. Each lane receives its
            // own number and the width of the team, then runs to HALT.
            if (worker)
                return 3;
            int fault = fork_lanes(m, r, r[b->fork]);
            if (fault)
                return fault;
        }
        pc = b->next <= -3 ? r[-3 - b->next] : b->next;
    }
    return 0;
}

#endif
