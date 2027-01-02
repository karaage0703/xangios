# Why tapping zero gave me the answer

[日本語](formal-verification.md)

> Make this screen look like a DOS terminal.
>
> Add a button to open the calculator, too.

Imagine asking for these changes in the [sample build of the shell](../samples/README.en.md). A `CALC` button appears where there was empty space a moment ago.

Every time the AI adds a button, **do you have to tap all the way around its edges to check it works?**

## The answer should be 42

Let's try an experiment you can reproduce with the [sample shell calculator](subleq-os.en.md#running-the-calculator). We copied the binary that handles taps and deliberately changed **one byte**.

Try entering `12 + 30`. After `12 + 3`, tap the far right edge of the zero key.

```text
           12 + 3
    ┌─────────┬─────────┐
    │    0    │    =    │
    └─────────┴─────────┘
             ↑
          Tap here
```

| Same tap | Key received | Display after tap | After tapping = |
|---|---|---:|---:|
| Original | 0 | 30 | **42** |
| One byte changed | = | 15 | **15** |

The modified calculator gave us the answer to `12 + 3` the instant we tapped zero. The arithmetic was right. **The area that responds to the equals key had grown one column to the left.** Tap the middle of each key and both versions give you 42.

## Ask a machine to find a mistake

We represent taps on a grid 90 units wide and 160 high, starting at (0, 0) in the upper left. On the bottom row of keys, at vertical positions 122 through 142, the rule is simple.

```text
x       5  …  43  44 │ 45  46  …  84
key     └──── 0 ────┘ └──── = ────┘
```

Zero ends at 44. Equals starts at 45. That's our **specification** for this boundary.

A test can supply (44, 132) and check that it gets zero. This screen is small enough that our [tests](../samples/tests/test_calc_ui.py) actually try all 14,400 coordinates.

We can also turn this into a math problem. Leave the two coordinates unknown and follow the [actual binary](../samples/apps/calc_input.bin) one instruction at a time. Then ask **Z3**, a solver that finds values satisfying a set of conditions, a question.

> Is there a point on the screen where the instructions return a different key from the one specified?

```mermaid
flowchart LR
    spec["Specified key"] --> q{"Any mismatch?"}
    bin["Computed key"] --> q
    q -->|Yes| bad["A counterexample"]
    q -->|No solution on any path| ok["Agreement within the stated limits"]
```

For the modified copy, Z3 found **(44, 142)**, the bottom right corner of the zero key. A concrete case that violates the specification is called a **counterexample**. When we compared the two versions at every point, the only differences were 21 points in a single column.

For the original binary, the condition that the keys differ has no solution on any possible execution path. So for every input meeting our assumptions, the key agrees with the specification. That's how we use **formal verification** for this calculator. If Z3 can't decide, the check stops.

## A closer look at that byte

SUBLEQ has one instruction. A cell holds a number. `SUBLEQ a, b, c` subtracts the value in cell a from the value in cell b and stores the result in b. If the result is zero or negative, execution jumps to instruction c. Otherwise it moves to the next instruction.

Here are the two instructions in the [input binary](../samples/apps/calc_input.bin) that distinguish zero from equals on the bottom row. Instruction numbers start at zero.

```text
381   01 00 17 00 7e 01    SUBLEQ  1, 23, 382
382   13 00 17 00 80 01    SUBLEQ 19, 23, 384
```

At this point cell 23 holds 44, cell 1 holds −1 and cell 19 holds the horizontal position of the tap.

1. Instruction 381 computes `44 − (−1) = 45`. That sets the boundary.
2. Instruction 382 computes `45 − x`. At 44 the result is 1, so we continue to the zero key. At 45 the result is 0, so we jump to equals.

We changed the first byte of instruction 381 from `01` to `00`. Cell 0 holds zero, so the boundary stays at 44. Now a tap at 44 gives `44 − 44 = 0` and takes the jump to equals.

The [checker](../tools/prove_transition.py) reads these subtractions and branches from the binary. At each branch it adds a condition describing what must be true to reach that point. The [specification](../tools/prove_calc.py) defines the area of the zero key independently of those instructions.

## Proving with Lean 4 that every pending task gets counted

Let's make the same one-byte change from `01` to `00` in the task manager experiment’s summary app (`tasks.bin`). The list has eight slots, numbered 1 through 8 from left to right. A dot (`.`) means empty, `o` means pending and `x` means done.

Move a pending task from slot 2 to slot 1. The number of pending tasks and the highest slot number holding one should both stay the same.

| Task list | Original | One byte changed |
|---|---|---|
| `.o..o..x` | 2 pending, highest 5 | 2 pending, highest 5 |
| `o...o..x` | 2 pending, highest 5 | **1 pending**, highest 5 |

We changed the instruction that increments the count when slot 1 holds an `o`. As in the calculator, the value we subtract changed from −1 to 0. The instruction now computes `0 − 0 = 0` in place of `0 − (−1) = 1`. The app misses the first task.

For the calculator we asked Z3 where the program could go wrong. Now let's see why the original instructions give the right answer for all 6,561 possible lists (3⁸).

We use a proof assistant called [Lean 4](https://lean-lang.org/doc/reference/latest/Elaboration-and-Compilation/). We state what we want to show as a theorem and write a proof. Lean checks that each step follows the rules of logic.

Here's the part of the theorem `TaskApp.correct` in `formal/apps/Tasks.lean`, that describes the result.

```lean
out 3 = count s 8 ∧ out 4 = highest s 8
```

Here `s` is the task list and `∧` means “and.” After eight slots, cell 3 holds the number of `o`s and cell 4 holds the slot number of the last `o`. If there are none, both cells hold zero.

The key to the proof is that **wherever you stop reading, the totals are correct for the part you've read**.

1. Before reading any slots, the count and the highest slot number are both zero.
2. If the next slot holds `.` or `x`, leave both values alone. For `o`, add one to the count and record the current slot number. Since we read from left to right, this must be the highest number so far.

For `o...o..x`, after slot 4 we have “1 pending, highest 1.” After slot 5 we have “2 pending, highest 5.” The numbers change, but the summary stays correct for the slots we've read. A condition preserved at each step like this is called an **invariant**.

The first line of the proof, `rw [layout]`, connects this reasoning to the binary. The `layout` theorem shows that the 56 instructions read from the experiment’s program table match eight groups of seven instructions, one group per slot. Using that equality, we prove that each group preserves the invariant for every allowed character and that execution finishes successfully after eight slots.

## What to decide yourself and what to leave to AI

If you asked for a wider equals key, moving the boundary might be exactly right. How wide? What should happen to the zero key next door? **Verification starts with deciding what you want.**

Imagine asking for a new way to interact with the device.

> I'd like to talk to you from here on.

The keyboard slides away and a “Hold to talk” button appears. You hold it down and say your next request.

> Make the background black and the text a little bigger.

**Your first request changed how you could make the next one.** Now suppose you add, “Stop listening when I lift my finger.” What should we check?

If your finger slides off the button while still touching the screen, should recording continue or stop? If you choose stop, we can specify that leaving the button must request a stop and that recording must stay off until a fresh press. Even if we prove the input handler issues the right commands, we still need to check the microphone itself. This voice interaction is a design example for the future.

## Try it yourself

We use Z3 to check [tap handling, arithmetic and drawing commands](../tools/prove_calc.py) separately. Those checks don't cover the position of the new `CALC` button in the shell, the touch sensor or the physical display.

We also use Lean 4 for the [execution loop](../formal/executor/README.en.md). One theorem shows that successful runs from the same initial state have a unique result.

The task proof assumes a specific initial state and eight slots containing only `.`, `o` or `x`. The experiment also runs the app in Arm64 and RV32I emulators to check that both implementations follow the [SUBLEQ execution rules](subleq-os.en.md#binary-format).

Lean applies the same rules whether a person or an AI wrote the proof. Today these checks run during development. We aim to [automate generation, checking and execution on the device](design.en.md#checking-ai-generated-programs).

### Ask Z3 for a calculator counterexample

Run this from the repository root to check the original calculator.

```sh
uv run --with z3-solver==4.15.4.0 python -B -m tools.prove_calc
```

<details>
<summary>Change one byte and let Z3 find the mistake</summary>

This changes a copy in memory and leaves your files intact. Expect a `wrong transition` error followed by a counterexample. Variable names start at cell 3, so `cell__16` is the horizontal position and `cell__17` is the vertical position. The solver may find a different counterexample first.

```sh
uv run --with z3-solver==4.15.4.0 python -B - <<'PY'
from unittest.mock import patch
from tools import prove_calc

data = bytearray(prove_calc.slot("calc_input"))
offset = 4 + 6 * 381
assert data[offset:offset+6].hex() == "010017007e01"
data[offset] = 0
with patch.object(prove_calc, "slot", return_value=bytes(data)):
    prove_calc.check_input()
PY
```

</details>

### Check the task summary proof with Lean

This example requires Lean 4.28.0 and the optional task manager experiment. In the `isa25_tasks` directory, run the following commands to recreate the old layout in a temporary directory and check the proof there.

```sh
work=$(mktemp -d) &&
  sh prepare.sh "$work/replay" &&
  (cd "$work/replay" && sh formal/apps/check.sh --negative)
```

First Lean accepts the original proof of `TaskApp.correct`. Then the check script changes the same byte in temporary copies of both the experiment’s program table and `tasks.bin`. The two copies still agree on the instructions.

```text
rejected modified copy of tasks.bin: tasks program mismatch
```

This line means the check passed. With the modified instructions the equality in `layout` no longer holds, so the original proof no longer applies. We got the “1 pending” result in the table by running the modified copy.
