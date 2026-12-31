/* Fixed pin transfers between checked 24-cell programs and memory banks.
 * Each driver provides its own bank allocator, machine stop and CPU fan-out.
 * The caller supplies a trusted local image, immutable until termination.
 */
#ifndef XOS_BANKED_H
#define XOS_BANKED_H
#include <limits.h>
#include "bank_io.h"
#include "table_internal.h"

static const Program *load(Buffer b) {
    const Program *p = b.data;
    REQUIRE(b.bytes >= 10 && p->n && p->n <= 65535 && 4 + 6 * p->n == b.bytes);
    for (unsigned pc = 0; pc < p->n; pc++) {
        Op op = p->ops[pc];
        REQUIRE(op.a < 24 && op.b < 24 && op.jump > pc && op.jump <= p->n);
    }
    return p;
}
#include "bank_types.h"

#define XOS_LANE
#define XOS_SUB __builtin_sub_overflow
#ifdef XOS_PREDECODE
// The generated decoder is usable only for an exact match of both programs.
// In the pattern, Pin.port denotes 16-bit vs 32-bit storage. The actual
// checked bank number and size always come from the currently loaded image.
static int matches(const Machine *m, const Block *b, I base, const Op *ops, unsigned n,
                   const Pin *pins, I count) {
    if (b->base != base || b->fork || b->outputs || b->inputs != count || b->code->n != n)
        return 0;
    for (I i = 0; i < count; ++i) {
        Pin p = b->in[i];
        if (p.port < 0 || p.reg != pins[i].reg || p.address != pins[i].address ||
            (m->bank[p.port].medium != NULL) != pins[i].port)
            return 0;
    }
    for (unsigned i = 0; i < n; ++i) {
        Op op = b->code->ops[i];
        if (op.a != ops[i].a || op.b != ops[i].b || op.jump != ops[i].jump)
            return 0;
    }
    return 1;
}
#include "predecoded.h"
#endif

_Static_assert(sizeof(Pin) == 12 && sizeof(Op) == 6 && sizeof(size_t) == 8, "layout");

static const void *take(Buffer *b, size_t size) {
    REQUIRE(size <= b->bytes);
    const void *p = b->data;
    b->data = (const char *)p + size;
    b->bytes -= size;
    return p;
}

/* device points to physical media exposed by the board adapter. */
static Machine open_image(const void *device, uint64_t watchdog) {
    Buffer b = image_file(device, -1);
    const unsigned *header = take(&b, 24);
    REQUIRE((header[0] == 0x32495358 || header[0] == 0x31495358) && header[1] &&
            header[1] <= 1000000 && header[2] && header[2] <= 65536 && header[3] > MODEL_SIZE &&
            header[3] <= 65536 && header[4] >= 3 && header[4] <= 65536 && header[5] <= 65536);
    Machine m = {
        .count = header[1], .registers = header[3], .ports = header[4], .watchdog = watchdog};
    m.bank = allocate(m.ports, sizeof(Port));
    m.blocks = allocate(m.count, sizeof(Block));
    const Program **programs = allocate(header[2], sizeof(*programs));
    Buffer *sources = allocate(1 + header[5], sizeof(Buffer));
    REQUIRE(m.bank && m.blocks && programs && sources);
    if (header[0] == 0x32495358) {
        const unsigned *size = take(&b, 4);
        REQUIRE(!(*size & 3));
        const byte *table = take(&b, *size);
        REQUIRE(validate(table, *size) == header[2]);
        for (unsigned i = 0; i < header[2]; i++)
            programs[i] = (const Program *)program(table, i);
    } else {
        /* Read legacy development images without changing their layout. */
        for (unsigned i = 0; i < header[2]; i++) {
            const unsigned *n = take(&b, 4);
            REQUIRE(*n && *n <= 65535);
            take(&b, (*n * 6 + 3) & ~3u);
            programs[i] = load((Buffer){n, 4 + *n * 6});
        }
    }
    for (unsigned i = 0; i < m.count; i++) {
        const I *d = take(&b, 24);
        REQUIRE((unsigned)d[0] < header[2] && (unsigned)d[1] <= m.registers - 24 &&
                (unsigned)d[4] <= 128 && (unsigned)d[5] <= 128);
        // Only straight-through wiring can name a literal successor.
        // Back edges, termination and lane dispatch require a SUBLEQ cell.
        if (d[2] >= 0)
            REQUIRE((unsigned)d[2] == i + 1 && i + 1 < m.count);
        else {
            int64_t target = -3 - (int64_t)d[2];
            REQUIRE(target >= d[1] && target < d[1] + 24);
        }
        REQUIRE(!d[3] || (d[3] >= d[1] && d[3] < d[1] + 24));
        const Pin *pins = take(&b, (d[4] + d[5]) * sizeof(Pin));
        m.blocks[i] =
            (Block){programs[d[0]], pins, pins + d[4], d[1], d[2], d[3], d[4], d[5], 0, 0};
#ifdef XOS_UNROLLED
        m.blocks[i].unrolled = match_slot(m.blocks[i].code);
#endif
        for (int k = 0; k < d[4] + d[5]; k++) {
            Pin a = pins[k];
            REQUIRE((unsigned)a.reg < m.registers);
            if (k >= d[4]) {
                // Register copies name the destination first. Memory writes
                // name the source first. Neither may replace the selected PC.
                I source = a.port == REGISTER ? a.address : a.reg;
                REQUIRE(source >= d[1] && source < d[1] + 24);
                if (a.port == REGISTER)
                    REQUIRE(a.reg != -3 - (int64_t)d[2] && (!d[3] || a.reg != d[3]));
            }
            if (a.port == REGISTER)
                REQUIRE((unsigned)a.address < m.registers);
            else if (a.port == VALUE)
                REQUIRE(k < d[4]);
            else
                REQUIRE((unsigned)a.port < m.ports && a.address < (I)m.registers);
        }
    }
    for (unsigned i = 0; i < header[5]; i++)
        sources[i] = image_file(device, i);
    for (unsigned i = 0; i < m.ports; i++) {
        const unsigned *d = take(&b, 24);
        Port *p = &m.bank[i];
        REQUIRE(d[1] && d[1] <= INT_MAX);
        p->size = d[1];
        size_t bytes = (size_t)d[1] * 4;
        if (d[0] == 0) {
            p->ram = allocate_bank(d[1]);
            REQUIRE(p->ram);
            p->rom = p->ram;
        } else if (d[0] == 1)
            p->rom = take(&b, bytes);
        else {
            REQUIRE(d[0] == 2 && d[2] < header[5]);
            Buffer medium = sources[d[2]];
            uint64_t offset;
            offset = d[4] | ((uint64_t)d[5] << 32);
            REQUIRE(!(offset & 1) && offset <= medium.bytes && bytes / 2 <= medium.bytes - offset);
            p->medium = (const uint16_t *)((const char *)medium.data + offset);
        }
    }
    REQUIRE(!b.bytes && m.bank[0].ram && m.bank[1].ram && m.bank[2].ram);
#ifdef XOS_PREDECODE
    for (unsigned i = 0; i + 1 < m.count; ++i) {
        Block *b = &m.blocks[i];
        if (b->next == (I)i + 1 && b[1].next <= -3) {
            b->pair = select_pair(&m, b);
            m.matched += b->pair != 0;
        }
    }
#endif
#ifdef XOS_LOOP_FIRST
    for (unsigned i = 0; i < m.count; ++i) {
        unsigned id = loop_kind(&m, i);
        if (id)
            m.blocks[i].pair = id;
    }
#endif
    release(programs);
    release(sources);
    return m;
}

#ifndef XOS_LOADER_ONLY
static int fork_lanes(const Machine *, I *, I);
#include "bank_lane.h"
#endif
#endif
