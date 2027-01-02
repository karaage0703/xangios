# Related work and comparisons with xangiOS

[日本語](related-work.md) · [Design](design.en.md) · [Choosing an instruction set](experiments.en.md)

**When a personal AI builds tools for you, which parts of the computer are worth changing?** It could [redesign the shell interface](design.en.md#an-os-that-rewrites-itself) or go as far as adding instructions to the CPU. We organized the research around four questions to help us measure the effects of each change separately.

| Design question | Points of comparison | What we need to decide for xangiOS |
|---|---|---|
| [What should users keep](#personal) | Dynabook, Malleable Software, [Zero-App OS](#zero-app-os-and-xangios) | Can users keep their records and working tools when they switch interfaces or devices? |
| [What should AI control](#control) | Exokernel, Proof-Carrying Code, [PICK and TiCoder](#intent) | How can we check what users intend and limit changes to what they authorize? |
| [Which operations should become instructions](#instructions) | Superoptimizer, [SUBLEQ](#subleq), DreamCoder, instruction set extensions | What do we save compared with combining existing instructions? |
| [How should we evaluate AI](#evaluation) | ISA-Bench, [executing and generating instructions](#learn-isa), LoRA | How can we measure the ability to write correct programs separately from the ability to execute them correctly? |

We reviewed these sources in December 2026. Some papers are preprints. The tables distinguish the findings of each source from the design questions they raise for xangiOS. Results and examples reported by developers may differ in xangiOS.

<a id="personal"></a>

## What users should be able to keep

### Computing environments that individuals own

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [Kay and Goldberg, Personal Dynamic Media](https://augmentingcognition.com/assets/Kay1977.pdf) | The Dynabook, a personal device for a wide range of intellectual activities | Start with the ability to keep using personal records and tools over the long term. |
| [Urbit OS documentation](https://docs.urbit.org/urbit-os/what-is-urbit-os) | A personal server OS running in a virtual machine on Unix | Define which state should survive a change of physical device. |
| [Vulos developer overview](https://vulos.org/) | A desktop and personal AI on hardware the user owns, accessible through a browser | Measure the benefits of owning a dedicated environment separately from the benefits of having AI change its internals. |

### Interfaces and programs built on demand

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [Kay, Computer Software](https://worrydream.com/refs/Kay_1984_-_Computer_Software.pdf) | The User Illusion, a mental model that helps people predict how a system will behave | Keep the meanings of “close” and “stop” consistent when the interface changes. |
| [Ink & Switch, Malleable Software](https://www.inkandswitch.com/essay/malleable-software/) | A vision of people routinely reshaping their own tools | Can the user correct or undo a change? |
| [Geoffrey Litt’s translation GUI](https://www.geoffreylitt.com/2023/07/25/building-personal-tools-on-the-fly-with-llms) | An LLM turns a repeated conversation into a dedicated interface | Use this as a baseline when a new interface alone meets the need. |
| [Zero-App OS implementation](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/README.md) | The device generates and runs assembly code and uses diagnostics to repair it | Compare [where the resulting tools can run](#zero-app-os-and-xangios). |

### Zero-App OS and xangiOS

[An article by shi3z](https://wirelesswire.jp/2026/12/95023/) describes a future in which people create tools when they need them and shape their computers through use. We share that vision. **Zero-App OS generates and runs x86-64 programs on the device. In xangiOS, a priority is keeping the same binary when the CPU changes.** For example, the code that determines the outcome of [tic-tac-toe (Japanese)](../adapters/README.md#バイナリだけで組む版) uses the same bytes on Arm64 and RV32I.

We compare [06-zero-app-os in llm.asm](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/README.md) and its distributed model v2.1 as of December 28, 2026 with the [xangiOS prototype](subleq-os.en.md).

| Question | Zero-App OS | xangiOS |
|---|---|---|
| What is available at startup? | It loads a kernel and a model and runs without a disk. It also includes [built-in demos](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/src/zapp_ai.asm#L4600-L4616). | The standard build boots without personal apps. The [samples](../samples/README.en.md) include games on PC and Tab5 and a calculator on PC. |
| Where does the AI run? | Inference runs on the device’s x86-64 CPU. It generates and repairs code without Linux or a GPU. | We tested [inference on xangiOS](design.en.md#running-ai-on-xangios) in a VM on a DGX Spark. For [standalone boot](subleq-os.en.md#standalone-boot-criteria), we aim to run inference entirely on the device without Linux. |
| How does a request become a running program? | It generates assembly for one frame of a 160 × 120 display. The built-in assembler produces machine code that runs in isolation. | Arm64 and RV32I can run the same SUBLEQ binary. On a development machine, we tried connecting existing components and [generating and checking new instruction sequences](experiments.en.md#training-on-verification-results). |
| How are errors detected? | The model receives runtime exceptions and their locations so it can fix the affected lines. | We compare results against the specification and verify the [interpreters](../formal/executor/README.en.md) with Lean and Z3. |

**The role of the model**

- **Zero-App OS** uses [ZeroApp-2B v2.1](https://huggingface.co/alesha-pro/I-Deleted-Linux-ZeroApp-2B), a fine-tuned version of [MiniCPM5-2B](https://huggingface.co/openbmb/MiniCPM5-2B). The developer followed supervised training with [GRPO using QEMU execution results as rewards](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/config_v2_grpo.yaml) and also trained on [games and targeted repairs](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/config_v21_sft.yaml). On the device, a targeted repair changes the generated program.
- **xangiOS** used LoRA on the language component of [Muse Glimmer 1.5 30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) to generate instruction sequences. In a separate prototype, we ran a quantized version of [Qwen3-4B-Thinking-2507](https://huggingface.co/Qwen/Qwen3-4B-Thinking-2507) on a development machine. Given requests in Japanese, it decided whether to ask for clarification or how to order existing operations. We have yet to select a model for the product.

**Interpreting the results**

The [model distributor](https://huggingface.co/alesha-pro/I-Deleted-Linux-ZeroApp-2B) reports that given faulty code and diagnostics, the first targeted repair passed in 18 of 20 cases. Starting from 73 requests, generation with [up to six rounds of repairs](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/train/v2_eval_suite.py#L148-L178) achieved a 24.7% pass rate. The starting points and scoring criteria differ. This comparison uses published materials. We did not retrain the model or reproduce the experiments.

The [QEMU evaluation](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/qemu_validator.py#L278-L339) checks behavior over 60 frames, pixel and color counts, response to input and other properties. To tell whether a collision awards the requested number of points, for example, the test needs an expected score. Comparing the [game training material](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/build_v21_arcade_dataset.py#L214-L230) with [six additional validation tasks](https://github.com/alesha-pro/llm.asm/blob/eed379cc35ad46d69c94c9727f74a89e7938916f/06-zero-app-os/scripts/build_v21_arcade_dataset.py#L337-L345) shows that all five templates those tasks reference also appear in the training material. This observation applies only to those six tasks. It does not give an overlap rate for the full set of 73.

In xangiOS we also evaluate reworded requests for familiar operations separately from requests for new behavior. For a game, we check that a given input sequence produces the expected board positions and outcome.

<a id="control"></a>

## What AI should control

### Personalization and resource protection

**Personalization** changes behavior to match a person’s goals. **Diversification** provides the same behavior through different implementations. Successful personalization alone tells us little about the security benefits.

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [Franz, E unibus pluram](https://www.nspw.org/papers/2010/nspw2010-franz.pdf) | A proposal to compile and distribute a different binary for each user | Evaluate shared design flaws and missed updates separately. |
| [Exokernel](https://pdos.csail.mit.edu/6.828/2018/readings/engler95exokernel.pdf) | The kernel protects resources and a library OS manages them. | Decide where to enforce execution and memory limits independently of the steps the AI chooses. |
| [Necula, Proof-Carrying Code](https://homes.cs.washington.edu/~mernst/teaching/6.893/readings/necula-popl97.pdf) | The producer supplies a safety proof and the recipient checks it. | Check the scope of a change separately from the correctness of its result. |

### Changing how an existing OS behaves

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [BYOS](https://arxiv.org/abs/2503.09663) | An LLM chooses kernel settings to meet a request. | Measure what a configuration change alone can achieve. |
| [Polymorph](https://arxiv.org/abs/2611.23644) | AI designs a control policy and a tuner updates parameters at runtime. | Separate the cost of AI at design time from the overhead during operation. |

<a id="intent"></a>

### Using examples to clarify a specification

Suppose you ask the AI to “mark the highest-numbered pending task as complete.” It picks task 5, then someone adds task 8. Should the AI still complete task 5? The answer depends on whether you want to keep the original selection or use the list as it stands just before the update. An example where the answers differ lets the AI ask which behavior you meant.

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [Prasad et al., Meaningful Human-in-the-Loop Checking of GenAI Synthesis for Restricted Languages (ECOOP 2026)](https://doi.org/10.4230/LIPIcs.ECOOP.2026.22) | **pick** generates examples that distinguish candidates and narrows the set using the user’s judgments. The study covered regular expressions, linear temporal logic and access control policies. | Before execution, show cases where different interpretations of the same request would change different records or allow different actions. |
| [Fakhoury et al., LLM-Based Test-Driven Interactive Code Generation: User Study and Empirical Evaluation (IEEE TSE 2024)](https://doi.org/10.1109/TSE.2024.3428972) | **TiCoder** narrows down candidate programs by asking people to judge outputs from generated tests or supply the expected outputs. | Keep confirmed examples and test new instruction sequences against the same expected results. |

- [Table 4 of the pick paper](https://drops.dagstuhl.de/storage/00lipics/lipics-vol372-ecoop2026/LIPIcs.ECOOP.2026.22/LIPIcs.ECOOP.2026.22.pdf#page=17) reports the share of participants who chose the correct access policy for accounting documents. With 50 people per group, 40% succeeded with a list of candidates alone, 66% with examples and a list, and 70% with examples alone. The last two groups did not differ significantly. On some tasks, the differences from the list-only group were also statistically insignificant.
- In [Table III of the TiCoder paper](https://arxiv.org/pdf/2404.10100#page=8), 15 programmers judged candidate programs correctly 40% of the time when inspecting the code directly and 84% of the time when checking test outputs. They also reported a lower cognitive load in the latter condition. We have yet to measure either effect in xangiOS.

We keep the examples the user selects as tests. Then we [verify](formal-verification.en.md) that the binary meets the agreed specification. We need both the user’s judgment about what the specification means and a proof that the implementation satisfies it.

<a id="instructions"></a>

## Which operations should become instructions

### Search and verification with a fixed instruction set

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [Massalin, Superoptimizer](https://www.brinckerhoff.org/clements/2214-csc530/Files/massalin-1987.pdf) | Enumerates short instruction sequences to find equivalent programs. | When claiming a sequence is the shortest, state the allowed instructions, memory and branch conditions. |
| [Scaling up Superoptimization (LENS)](https://thakur.cs.ucdavis.edu/assets/pubs/mangpo_thakur_ASPLOS16.pdf) | Bidirectional search and candidate pruning | Measure search time and candidate counts as inputs or instruction sequences grow longer. |
| [AlphaDev developer overview](https://deepmind.google/blog/alphadev-discovers-faster-sorting-algorithms/) | Uses reinforcement learning to find instruction sequences for sorting and other operations. | Distinguish results of exhaustive enumeration from results of learned search. |
| [Stage0 implementation](https://github.com/oriansj/stage0) | Builds a compiler in stages from a small initial binary. | Track the amount of code trusted at the outset separately from the length of the generated sequences. |

Even for addition, the correct instructions depend on whether overflow wraps around or any out-of-range intermediate result requires rejection. Before comparing instruction counts or execution times, align the rules for [intermediate values and the state after rejection](experiments.en.md#comparing-instruction-sets).

<a id="subleq"></a>

### Single-instruction computers and translation correctness

A one-instruction set computer (OISC) expresses programs using a single type of instruction. SUBLEQ is one example. It subtracts and branches to a specified location when the result is zero or negative. A result of exactly 0 takes the branch, while a result of 1 advances to the next instruction.

| Source | What the authors established | Implications for xangiOS |
|---|---|---|
| [Mazonka and Kolodin, A Simple Multi-Processor Computer Based on Subleq (2011)](https://arxiv.org/pdf/1106.2593) | Implemented 28 32-bit SUBLEQ processors on an FPGA with 2,048 bytes of memory per processor. | Compare the memory needed to lay out instructions for each input with the memory needed to repeat the same sequence. |
| [Klemmer et al., Formal Verification of SUBLEQ Microcode implementing the RV32I ISA (2022)](https://ics.jku.at/files/2022FDL_FormalVerificationSUBLEQMicrocode.pdf) | Found nine defects in procedures for 37 RV32I instructions. Some checks used reduced bit widths. | Check the actual word size, memory locations and branch targets as well as the arithmetic rules. |

The first study explored whether the hardware could run SUBLEQ. The second asked whether translation preserves the meaning of higher-level instructions. How easily an AI can write SUBLEQ directly remains a separate question.

### Self-assembly on SUBLEQ

[SUBLEQ eForth](https://github.com/howerj/subleq) running on 16-bit SUBLEQ reads its own source to build a new eForth image. In xangiOS, the [xang assembler (Japanese)](../tools/xang/README.md) assembles 11 source files including its own. Both start with a binary that can already run.

### Building a language of reusable operations

| Source | What it describes | Implications for instruction selection and learning |
|---|---|---|
| [DreamCoder](https://arxiv.org/abs/2006.08381) | Adds recurring operations to a language and trains a network to guide search in that language. | Compare giving a new specification to a fixed model with updating the model as well. |
| [LILO](https://arxiv.org/abs/2310.19791) | Extracts common routines from synthesized code, then names and documents them for reuse. | Match the quality and length of descriptions. |
| [Voyager](https://arxiv.org/abs/2305.16291) | Stores executable skills and retrieves them for new tasks. | Include a baseline that simply reuses past code. |
| [LLMs as Tool Makers](https://arxiv.org/abs/2305.17126) | Uses separate models to make and use tools. | Compare using the same model for both roles with switching models. |
| [ilo language design](https://docs.rs/crate/ilo/latest/source/MANIFESTO.md) | Aims to reduce token usage by AI agents. | Count tokens spent on explanations, fixes and retries as well as the program itself. |

### From instruction selection to hardware implementation

An instruction set architecture (ISA) defines the operations available to a program. The microarchitecture defines how the processor carries out those operations internally. What we measure depends on which one changes.

| Source | What the authors changed or evaluated | Comparison for xangiOS |
|---|---|---|
| [Tempesti et al. on hardware and software coevolution](https://www-users.york.ac.uk/~gt512/BIC/tempesti06.pdf) | Evolve a configurable processor and a program together. | Compare with changing the program alone. |
| [ARISE](https://arxiv.org/abs/2508.07725) | Generates RISC-V extensions from assembly patterns. | Compare with selection based on frequency or instruction counts. |
| [CIDRE](https://arxiv.org/abs/2509.15782) | Proposes custom instructions for computational hotspots and evaluates implementation costs. | Report both execution frequency and implementation effort. |
| [Chip-Chat](https://arxiv.org/abs/2305.13243) | An engineer and an LLM jointly designed an 8-bit CPU and submitted the design for fabrication. | Record who defined the specification and who implemented it. |
| [AGON](https://arxiv.org/abs/2412.20954) | Designs a processor from ISA documentation via an intermediate representation. | Distinguish instruction semantics from implementation choices. |
| [LACE](https://arxiv.org/abs/2608.02915) and [its implementation](https://github.com/UMN-ZhaoLab/LACE) | Modifies and verifies RISC-V hardware descriptions from extension specifications in natural language. | Measure the ability to select instructions separately from the ability to implement them as specified. |
| [CHIA](https://arxiv.org/abs/2606.27350) | An experimental platform for AI-assisted hardware and software co-design | Use the same test environment and measurement procedure for each candidate. |
| [NEVA](https://arxiv.org/abs/2611.33346) | Explores microarchitectural control policies using natural language. | Measure internal speedups separately from how easy the instructions are for AI to use. |

<a id="evaluation"></a>

## Evaluating AI capabilities

### Tasks with unfamiliar instruction sets

| Source | What it describes | Implications for xangiOS |
|---|---|---|
| [ISA-Bench](https://arxiv.org/abs/2609.22878) | Evaluates code generation for machines with different constraints. The [SIC-1 example in the appendix](https://borowiecki.dev/pdf/2609.22878#page=22) uses a zero-terminated sequence of numbers. | Distinguish this from summing a fixed number of inputs. Score the approach, syntax and execution results separately. |
| [KernelCraft](https://arxiv.org/abs/2603.08721) | Generates and optimizes low-level computational code for a new accelerator. | Report the fraction of correct programs separately from execution efficiency. |
| [The Best Programming Language for Tokenmaxxing](https://arxiv.org/abs/2607.22807) | Examines how token use varies by programming language for the same model. | Match task difficulty and compare total tokens from generation through repair. |
| [Is This LLM Library Learning?](https://aclanthology.org/2026.eacl-long.163.pdf) | At equal compute budgets, the three methods studied did not consistently outperform simple prompting. | Include the cost of building tools and try spending the same budget on retries. |

<a id="learn-isa"></a>

### Executing instructions and writing them

With SUBLEQ, giving a model the current memory contents and instruction position asks it to predict the next state. Asking it to “add two values” calls for a correct sequence of instructions. The tasks need different data and different definitions of failure.

| Source | Role of the model | What to test in xangiOS |
|---|---|---|
| [Giannou et al., Looped Transformers as Programmable Computers (ICML 2023, Lemma 4)](https://proceedings.mlr.press/v202/giannou23a/giannou23a.pdf) | Shows how to implement SUBLEQ with a looped Transformer. | Distinguish the existence of a working architecture from the ability to learn the rules through training. |
| [Papailiopoulos, Can You Train a Computer?](https://papail.io/blog/can-you-train-a-computer/) and [Round 2 of the public implementation](https://github.com/anadim/subleq-transformer) | A model with about 4.88 million parameters learns how one instruction changes a state of 32 signed 8-bit cells. | Measure single-step accuracy and the fraction of runs that remain correct through termination when each prediction becomes the next input. |
| [SuperCoder](https://arxiv.org/abs/2505.11480) | Uses reinforcement learning to optimize existing assembly code, rewarding correctness and execution speed. | Measure whether higher-level instructions make programs easier to write and whether correct programs run faster. |
| [LoRA](https://arxiv.org/abs/2106.09685) and [QLoRA](https://arxiv.org/abs/2305.14314) | Freeze the original weights and train small additional matrices. QLoRA quantizes the original weights to 4 bits. | Keep the base weights and numerical precision the same before and after training to isolate the effects of quantization. |

In Round 2 of the public implementation, the author reported correct results on all 3,682 single-step cases, 15 of 16 multi-step division cases and 19 of 20 square root cases. Passing every single-step test does not guarantee correct execution of arbitrary programs. These are the author’s measurements. We have yet to reproduce them in xangiOS.

DreamCoder updates both the instructions and the model. In xangiOS, we first measure how much adding instructions alone helps. Then we fine-tune a model with access to those same instructions and check whether the improvement carries over to other requests.

## Criteria for adopting a design

1. **Benefits of personalizing tools.** If an operation helps everyone, consider making it a shared feature. If different people benefit from different operations, check whether an operation tailored to one person also helps that person on new tasks.
2. **Benefits of designing for a particular AI.** Hold the user’s history constant and swap the models that build and use the tool. If the same operation wins for every model, we cannot attribute the improvement to the AI designing it for itself.
3. **Benefits of changing the interpreter.** Compare [expanding an operation into existing instructions with running a dedicated instruction](experiments.en.md). Check that the results and the state after errors match. Compare execution time, total size including the interpreter and verification effort. Keep the existing instructions if the benefits are small.
