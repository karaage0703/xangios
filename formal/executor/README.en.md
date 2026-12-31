# Checking the Arm64 and RV32I execution loops

[日本語](README.md)

Check the [Arm64](../../adapters/arch/arm64/loop.bin) and [RV32I](../../adapters/arch/rv32i/loop.bin) machine code against the [SUBLEQ specification](../../docs/subleq-os.en.md). Run from the repository root with Lean 4.28.0, Python 3.10 or later, and uv.

```sh
sh formal/executor/check.sh --negative
uv run --with unicorn==2.1.4 python -B -m unittest discover -s tests -p test_executor.py -v
```

## One iteration

[isa.py](isa.py) reads little-endian instruction words and interprets the CPU instruction subset used here. Unsupported encodings or cycles inside an iteration fail the check. [prove.py](prove.py) asks Z3 whether entry or an arbitrary iteration can violate the specification. It checks all paths and requires their conditions to cover the entire input domain.

| CPU | Registers at the loop test | Loop test / success / rejection |
|---|---|---|
| Arm64 | X4 = pc, X8 = first instruction after the header, X9 = N, X10 = cell base | +0x04 / +0x70 / +0x90 |
| RV32I | a0 = header, a1 = cell base, a2 = N, a3 = pc, s5 = 24 | +0x18 / +0x8c / +0x88 |

Offsets are bytes from the start of each binary. Arm64 enters with X8, X9 and X10 set. RV32I checks the legacy count range of 1 to 682. A separate check covers the first 12 bytes used with prevalidated variable-length slots.

- The instruction count N ranges from 1 to 65,535. At pc = N, execution succeeds without data accesses.
- At pc < N the loop reads three 16-bit fields in order. It rejects indices a or b ≥ 24 and targets outside (pc, N] before reading either cell.
- The reference sign-extends both 32-bit cell values and computes a 33-bit difference. Overflow causes rejection before this instruction writes anything. Earlier writes remain in scratch memory.
- On success only b receives the difference. A nonpositive result selects the target, a positive one selects pc + 1. The register relation in the table must hold again at the loop test.

Symbolic reads agree when a = b. The checker compares the exact order, addresses and widths of data accesses and the stored value on every path. This also detects extra accesses and incorrect addresses that happen to produce the same final value.

## Termination and final state

In [Execution.lean](Execution.lean), `Executor.loop_correct` assumes that each iteration satisfies `OneStep`. It proves equality of the result, final cells and number of attempted instructions. Each continuation decreases N − pc, so at most N − pc attempts are possible, including rejection and excluding the final end check. The success condition agrees with [Subleq.Runs](Semantics.lean).

Lean does not import Z3 results. The argument trusts the correspondence between the two one-step specifications, the CPU instruction models and Z3. It assumes a correctly aligned immutable program, a disjoint 24-cell region, no address wraparound and no external interference. The calling convention, table validation, discarding scratch memory on error, hardware, interrupts and device I/O are outside the proof.

## Fault detection

`--negative` changes a comparison, store or other instruction in an in-memory copy. For each change [Unicorn replays](replay.py) a Z3 witness and checks that behavior differs from the original. Witness fields are N, pc, a, b, target, cell a and cell b, with cell bits printed as unsigned values. [Independent execution tests](../../tests/test_executor.py) also check a jump to the 65,535th instruction, rejection addresses, write history and all 24 cells.
