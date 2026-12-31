// Development proof gate for xang.
// Compare the actual image with the records in RAM before its first event.
// Like tools/xang/proof.py, model non-trapping executions over the integers.
#pragma once
#include <z3++.h>

namespace proof {
using Cells = std::vector<z3::expr>;

struct Path {
    unsigned pc;
    Cells cells;
    z3::expr guard;
};

inline void check(const xos_cell *ir, const byte *raw) {
    const int count = ir[OP_COUNT];
    const unsigned end = word(raw);
    require(count > 0 && count <= MAX_OPS && unsigned(count) < end, "selector count");
    z3::context z;
    z3::solver solver(z);
    Cells initial(24, z.int_val(0));
    initial[1] = z.int_val(-1);
    initial[2] = z.int_val(1);
    for (int r = 0; r < 12; ++r)
        initial[12 + r] = z.int_const(("r" + std::to_string(r)).c_str());

    auto value = [&](int p) {
        require(p >= OP_TABLE + 5 * count && p <= INS_TABLE - 2, "expression pointer");
        auto x = z.int_val(ir[p]);
        int n = ir[p + 1];
        require(n >= 0 && n <= 8 && p + 2 + 2 * n <= INS_TABLE,
                "expression size");
        for (int j = 0; j < n; ++j) {
            int r = ir[p + 2 + 2 * j];
            require(r >= 0 && r < 12, "operand register");
            x = x + initial[12 + r] * ir[p + 3 + 2 * j];
        }
        return x;
    };
    for (int i = 0; i < count; ++i) {
        const auto row = ir + OP_TABLE + 5 * i;
        const int op = row[0], arg = row[1];
        Cells expected = initial;
        expected[3] = z.int_val(i + 1);
        switch (op) {
        case OP_SET:
        case OP_LOAD:
            require(arg >= 0 && arg < 12, "destination register");
            if (op == OP_SET) {
                expected[12 + arg] = value(row[2]);
            } else {
                expected[4] = z.int_val(-3);
                expected[5] = value(row[2]);
                expected[6] = z.int_val(arg);
                expected[7] = z.int_val(1);
            }
            break;
        case OP_STORE:
            expected[4] = z.int_val(-4);
            expected[6] = value(row[2]);
            expected[7] = z.int_val(1);
            expected[8] = value(row[3]);
            break;
        case OP_GOTO:
        case OP_LE:
        case OP_EQ:
            require(arg >= 0 && arg < count, "branch target");
            expected[3] = z.int_val(arg);
            if (op != OP_GOTO) {
                auto a = value(row[2]), b = value(row[3]);
                expected[3] = z3::ite(op == OP_LE ? a <= b : a == b,
                                      expected[3], z.int_val(i + 1));
            }
            break;
        case OP_OK:
        case OP_FAIL:
            expected[3] = z.int_val(0);
            expected[4] = z.int_val(op == OP_OK ? -1 : -2);
            break;
        case OP_COPY:
            for (int j = 0; j < 3; ++j)
                expected[5 + j] = value(row[2 + j]);
            break;
        case OP_RESET:
            expected[4] = z.int_val(-5);
            expected[7] = z.int_val(24);
            break;
        case OP_CALL:
            require(arg > 0, "call target");
            expected[4] = z.int_val(arg);
            break;
        default:
            throw std::runtime_error("unknown xang operation");
        }
        // XSQT validation has checked all operands and forward jumps. At
        // selector i, subtracting 0 once and 1 i times leaves cell 3 zero.
        const byte *sel = raw + 4 + 6 * i;
        require(half(sel) == (i ? 2u : 0u) && half(sel + 2) == 3, "selector");
        std::vector<Path> paths{{half(sel + 4), initial, z.bool_val(true)}};
        int budget = 16;
        while (!paths.empty()) {
            require(budget-- > 0, "branch path limit");
            auto [pc, c, guard] = paths.back();
            paths.pop_back();
            while (pc < end) {
                const byte *ins = raw + 4 + 6 * pc++;
                unsigned b = half(ins + 2), target = half(ins + 4);
                c[b] = c[b] - c[half(ins)];
                if (target == pc)
                    continue;
                auto branch = (c[b] <= 0).simplify();
                if (branch.is_true()) {
                    pc = target;
                } else if (!branch.is_false()) {
                    require(paths.size() < 16, "branch depth");
                    paths.push_back({target, c, guard && branch});
                    guard = guard && !branch;
                }
            }
            z3::expr diff = z.bool_val(false);
            for (int j = 3; j < 24; ++j)
                if (j <= 8 || j >= 12)
                    diff = diff || (c[j] != expected[j]);
            solver.push();
            solver.add(guard && diff);
            require(solver.check() == z3::unsat, "Z3 transition " + std::to_string(i));
            solver.pop();
        }
    }
}
} // namespace proof
