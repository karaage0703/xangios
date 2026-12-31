"""Verify signed 32-bit SUBLEQ transitions using a caller-supplied specification."""

import z3 as z

from tools import program_table

MIN, MAX = -(2**31), 2**31 - 1


def explore(data, solver, inputs, wrong_output):
    """Follow every feasible forward branch, rejecting signed overflow."""
    body = program_table.body(data)
    instructions = body[program_table.COUNT.size :]
    code = tuple(program_table.INSTRUCTION.iter_unpack(instructions))
    count = len(code)

    def possible(test):
        status = solver.check(test)
        if status == z.unknown:
            raise RuntimeError(solver.reason_unknown())
        return status == z.sat

    def visit(pc, mem):
        if pc == count:
            if possible(wrong_output(mem)):
                raise ValueError(f"wrong transition: {solver.model()}")
            return 1
        a, b, target = code[pc]
        diff = z.simplify(mem[b] - mem[a])
        if possible(z.Or(diff < MIN, diff > MAX)):
            raise ValueError(f"overflow at {pc}: {solver.model()}")
        new = mem.copy()
        new[b] = diff
        if target == pc + 1:
            return visit(target, new)
        paths = 0
        for edge, dest in [(diff <= 0, target), (diff > 0, pc + 1)]:
            if possible(edge):
                solver.push()
                solver.add(edge)
                paths += visit(dest, new)
                solver.pop()
        return paths

    return visit(0, [z.IntVal(x) if isinstance(x, int) else x for x in inputs])
