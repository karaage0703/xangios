# xangiOS design

[日本語](design.md) · [Try xangiOS](usage.en.md) · [Execution specification](subleq-os.en.md) · [Related work](related-work.en.md)

## One AI and one OS per person

Give two people identical devices. Over time, each person’s OS should evolve in a different direction. That’s the idea behind xangiOS.

Your personal AI acts as the shell. Tell it what you want to do and it combines the components you already have, writing only the missing pieces. The device keeps the routines you use often. The next time you press a button, the routine can run without waiting for a reply from the AI.

Eventually, we hope to release a personal edition consisting of **just an AI model and a system prompt**. The shared xangiOS system handles device I/O and runs programs. You and your AI decide which tools to build.

## xangiOS architecture

We envision three places to run inference for your personal AI. It could run on xangiOS itself, on another PC or in the cloud. In all three cases, the AI writes programs in xang or xan. Each language has its own assembler that translates programs into SUBLEQ instructions. On the device, an interpreter for the CPU architecture executes those instructions.

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: '"Noto Sans CJK JP", "Hiragino Sans", sans-serif'
    fontSize: 14px
    primaryTextColor: '#172f4d'
  themeCSS: |
    .node rect { rx: 7px; ry: 7px; }
    .node foreignObject { overflow: visible; }
    .node .nodeLabel { line-height: 1.15; }
    .node p { padding: 0 2em; line-height: 1.3; }
    .option p { padding: 0 1em; }
    .node b { font-size: 16px; }
    .option b { font-size: 14px; }
  block:
    padding: 16
---
block-beta
  columns 3
  shell["<b>Personal AI as the shell</b><br/>Reuses components, builds apps and edits the shell itself"]:3
  local["<b>On xangiOS</b><br/>Run inference in SUBLEQ"]
  remote["<b>On another PC</b><br/>Use an inference server"]
  cloud["<b>In the cloud</b><br/>Use an external AI service"]
  apps["<b>Apps and user interface</b><br/>Chat, calculator, tic-tac-toe · Keyboard, touch and display"]:3
  lang["<b>AI-native languages</b><br/>xang registers and labels · Three-digit xan instructions"]:3
  assemblers["<b>Assemblers</b><br/>Expand xang and xan instructions into SUBLEQ sequences"]:3
  verify["<b>Formal verification</b><br/>Z3 and Lean 4 on a PC · On-device proof checks planned"]:3
  bin["<b>Portable SUBLEQ binaries</b><br/>Apps, shared I/O routines and on-device inference"]:3
  hw["<b>Hardware and SUBLEQ interpreters</b> · Board boot and I/O<br/>Arm64 (Arduino UNO Q, DGX Spark VM) · RISC-V (M5Stack Tab5)"]:3

  classDef header fill:#132f52,stroke:#132f52,color:#ffffff
  classDef option fill:#eaf3ff,stroke:#eaf3ff,color:#154882
  classDef layer fill:#f3f6fa,stroke:#b9cadd,color:#183954
  classDef binary fill:#195ac5,stroke:#195ac5,color:#ffffff
  classDef base fill:#d9f3ef,stroke:#409485,color:#114f49
  class shell header
  class local,remote,cloud option
  class apps,lang,assemblers,verify layer
  class bin binary
  class hw base
```

The diagram includes planned features. For now, [SUBLEQ inference in a virtual machine and the development shell](#running-ai-on-xangios) are separate prototypes. We aim to [check proofs on the device](#checking-ai-generated-programs) before execution and to [run SUBLEQ directly on a custom CPU built on an FPGA](hardware.en.md#running-the-same-binary-on-a-custom-cpu).

## An OS that rewrites itself

> Give this screen a DOS-style interface.

Ask the AI in the [development shell](usage.en.md) and it changes the settings of the shell you’re using. Once the new version starts, you can type your next request on the new screen. Use `/undo` to go back one version.

You can change the colors and even the program that decides how to respond to your input. The development shell starts each new version in a separate environment and checks it before switching. If the check fails, you can keep using the previous version.

### Changing a running app

Start a portable [external app](usage.en.md#control-and-edit-a-running-app) with `--agent` to let the connected AI observe, act and edit through the same interface. It can also change the observation and action declarations. The shell checks each candidate separately and switches between events. Matching memory layouts and state versions preserve the current data. A change to either starts the new code with its initial state. Use `undo` to restore the previous code and state together.

### Scaling to larger PC apps

The portable [package loader](usage.en.md#run-a-multi-module-app) assembles modules independently. It keeps the entry and the 16 most recently used modules resident. The app chooses which module to run next. Only modules that run consume the shared event budget. The [development shell limits](../tools/host/shell/runtime/app-limits.mjs) preserve the [instruction table format](subleq-os.en.md).

Working memory still holds up to 65536 cells and the display covers 320 × 320 pixels. Apps can exchange 4 KiB pages with a separate data space of up to 1 GiB. Each event copies working memory, modified pages and their index entries. Unmodified pages can be shared with the previous revision. A private snapshot at startup isolates running apps from later changes to the original files.

Module order and data layout stay fixed within a revision. Candidate checks include assembly, startup and, when preserving state, probes on a copy of live data. They cannot verify the meaning of every operation. Migrating incompatible state and persisting changes across launches remain future work.

## Running AI on xangiOS

We used KVM on a DGX Spark running Linux to boot xangiOS in a virtual machine. Inside the VM, we ran inference for a 30-billion-parameter language model using SUBLEQ. The guest runs without Linux. In the GPU configuration, xangiOS identifies sections that can run in parallel and the host executor sends that work to the GPU.

The development shell is a separate prototype. It can use cloud inference. We also tested a conversation on a single DGX Spark running both the shell and an inference server on Linux. Connecting the shell to SUBLEQ inference running on xangiOS is still on our roadmap.

The next step is to boot xangiOS directly from the [device firmware](hardware.en.md) without Linux. The [standalone boot test](subleq-os.en.md#standalone-boot-criteria) checks whether the device can handle input, inference, execution, storage and output on its own with the development PC disconnected.

## Redesigning the computer for AI

Are the instructions an AI finds easiest to write also the ones a computer finds easiest to execute?

We start by running programs with just one type of instruction, **SUBLEQ**, which combines subtraction with a conditional branch. Keeping the interpreter fixed lets us measure how the language the AI writes affects program length and accuracy.

### The AI-native languages xang and xan

- [xang (Japanese)](../tools/xang/README.md) uses registers and labels. You can write anything from a display routine to the assembler that translates xang into SUBLEQ.
- [xan (Japanese)](../tools/xan/README.md) encodes common operations in three digits. For example, `124` adds the value in cell 4 to cell 2. The [assembler written in xang](../tools/xan/pack.xang) translates this instruction into SUBLEQ.

We also want AI to explore new combinations of instructions. A shorter program can take longer to fix if the AI makes more mistakes. Our [criteria for choosing an instruction set](experiments.en.md) therefore include the cost of checking correctness and running the program.

## Checking AI-generated programs

Suppose you ask the AI to add the value in cell 4 to cell 2. It writes `125` instead of `124`. Both are valid instructions, but they read from different cells. If cells 2, 4 and 5 hold 2, 3 and 1 respectively, you expect 5 and get 3.

To catch mistakes like this, we check whether **the exact sequence of SUBLEQ instructions that will run meets the specification agreed on for the request**.

**Today** we use Z3 on a development PC to look for counterexamples in [calculator operations](formal-verification.en.md) and [xan experiments](experiments.en.md#evaluating-xan). We use Z3 and Lean 4 to verify [the interpreters themselves](../formal/executor/README.en.md).

**Our goal** is for the AI to produce a Lean 4 proof that each app binary it creates meets its specification. The device would check the proof before execution. It would also check that the proof covers the exact instructions about to run and the original specification.

```mermaid
flowchart TD
    user["User and personal AI"] -->|Agree on goals and examples| spec["Input conditions and expected results"]
    spec --> ai["AI generates an implementation"]
    ai -->|xang or xan| assembler["Assembler"]
    assembler --> binary["SUBLEQ binary"]
    spec --> properties["Implementation-independent properties"]
    properties --> proof["AI generates a Lean 4 proof"]
    binary --> proof
    binary --> package["Distribute binary and proof together"]
    proof --> package
    package --> check["Device checks the proof against the binary and specification"]
    spec --> check
    check -->|Fail| ai
    check -->|Pass| app["Save the specification, binary and proof"]
    app -->|Input conditions met| cpu["SUBLEQ interpreter or custom CPU"]
```

You and your AI can clarify the specification by working through examples where different interpretations give different answers. For addition, that means deciding what happens when the sum exceeds the integer range. A proof covers only what the specification says. If the binary or the specification changes, the device must check the proof again.

An xang or xan program is both the output of AI generation and the source code for the assembler. We want another AI to be able to rebuild the app from its specification and the properties it must satisfy, even if the original code is gone. The [app development guide](app-development.en.md) uses a factory game to show which files to keep and what to check after each change.

## Keeping your tools when you change AI models or devices

A binary on your device can still run after you lose access to the AI that built it. If you ask a different AI to improve the tool, the specification and examples help it preserve the behavior you rely on.

We ran the same [tic-tac-toe (Japanese)](../adapters/README.md#バイナリだけで組む版) binary with the same moves on Arm64 and RISC-V emulators. Both produced the same board and outcome. We provide an interpreter for each CPU architecture and startup and I/O routines for each board.

The same principle applies to app distribution. Apps define the logical screen and the meaning of inputs. Each device handles rotation and maps physical input back to logical coordinates. Port the [common player](../tools/player/README.en.md) once to run existing apps unchanged.

Next we want to see whether the same binary gives the same results on a [custom CPU](hardware.en.md#running-the-same-binary-on-a-custom-cpu) that executes SUBLEQ directly.
