# Choosing an instruction set

[日本語](experiments.md)

In xan, `124` adds the value in cell 4 to cell 2. The assembler expands it into SUBLEQ, so we can try it without adding a xan-specific addition instruction to the CPU. We choose **the operations we show the AI, the instructions the interpreter reads and the instructions the hardware executes** independently.

## Comparing instruction sets

1. Change **the instructions the AI writes** and run the results on the same SUBLEQ interpreter. Compare token counts, including instruction descriptions and examples, and accuracy on unseen tasks.
2. Change **the instructions the interpreter executes** and measure the same operation. For example, compare a native `ADD` with a sequence of subtractions. Measure execution time, storage requirements and the effort needed to prove correctness.
3. When changing **the hardware**, use the same inputs as the software implementation. Both must agree on intermediate overflows and the state left after a failure.

Consider adding 1 to the largest signed 32-bit integer and then subtracting 1. Looking only at the final mathematical result, you end up back where you started. If the specification rejects any intermediate overflow, execution must stop at the first addition and preserve the input. We compare only implementations that satisfy the same rules. Fewer instructions do not necessarily reduce the total size once we include the interpreter, or make the program run faster on hardware.

[Related work on instruction selection](related-work.en.md#instructions) · [Evaluating a custom CPU](hardware.en.md#running-the-same-binary-on-a-custom-cpu)

## Evaluating xan

Consider the same task in [xang and xan](design.en.md#the-ai-native-languages-xang-and-xan). How does combining several operations into one xan instruction affect the number of tokens the AI generates and the accuracy of its answers? In the xan prototype, the first digit selects the operation and the other two specify cells or constants. During generation, we can restrict the available instructions based on which cells are writable and which branches are allowed. [After expanding the program into SUBLEQ](design.en.md#checking-ai-generated-programs), we check whether it reads the right cells and updates the intended values on each branch.

One reason to try xan is that it can express the same program in fewer tokens. On 26 state update tasks, a model solved every task in a restricted subset of Python with short variable names. It generated 598 tokens in total. After conversion to xan, the answers took up 121 tokens using the same model’s tokenizer. That saves tokens the next time the model reads the answers. It still took 598 tokens to generate them.

To test whether the model could write xan directly, we added 24 new tasks to the original 26. We fine-tuned the model on 2,048 examples on a development machine and constrained generation to the xan grammar. The average output was 3.86 tokens. All outputs followed the grammar. The binaries met the specification on 15 tasks, and we found counterexamples for all 35 others. We checked 2,359 candidate edits that changed just one digit each. Five more tasks passed. All eight tasks with nested branches and both games remained unsolved.

In future runs, we’ll record the total tokens, checks and time needed to get a binary that meets the specification. We’ll report how many tasks passed on the first attempt and how many passed after repairs. If a model generates a longer answer that we later convert to xan, we’ll count the tokens the model originally produced.

## Teaching AI to write xang and xan

In the xang experiment, we gave Muse Glimmer 1.5 30B the grammar and a single code example that adds the value in cell 4 to cell 0 and clears cell 1. Without fine-tuning, the model solved 17 of 26 tasks on its first attempt.

For xan, we used supervised fine-tuning with 2,048 examples, each pairing an English instruction with a correct program. Half covered a single turn of a game and half covered conditional branches. We kept the original model weights fixed and updated only the parameters added by LoRA.

For example, given the scoring rules for a relay game, the fine-tuned model returned `434106116`. The first instruction, `434`, compares two values. If the left value is less than or equal to the right one, `106` awards one point to team A. Otherwise, `116` awards one point to team B. This code handles scoring for a single turn.

In a separate reinforcement learning experiment, we had Muse write eight programs per task. We ran the programs and used their scores to train the model. On 24 new tasks, the number of correct answers rose from 0 to 6. On 24 earlier tasks, it fell from 17 to 10.

## Training on verification results

When a generated binary violates its specification, we give the AI an input that exposes the difference. We measure whether the AI fixes that example immediately and whether further training reduces similar mistakes in the next app. We exclude tasks that behave like training examples from evaluations of unseen tasks.

Suppose task 5 is already complete and you ask to mark it complete again. The list stays the same, but the program returns 5. The specification for this experiment requires the program to return 0 to signal rejection. We give the AI the input and expected result, ask it to fix the program and rerun the same example. The proof for the task manager also checks that rejecting requests for other task numbers leaves every slot unchanged.
