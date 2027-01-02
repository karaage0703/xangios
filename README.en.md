# xangiOS

[日本語](README.md)

> [!NOTE]
> xangiOS is still a prototype. It has few features and limited practical use today.

**Building a computer for AI from a single instruction**

xangiOS is a research project exploring a **Personal Agentic OS** where you and your AI shape your tools together. We want the AI to learn your preferences and build apps as you need them. Eventually, we hope to release a personal edition consisting of **just an AI model and a system prompt**.

**[Play xangiOS Factory (download the HTML file)](https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html)**

<details>
<summary>Ask AI to launch xangiOS Factory</summary>

```text
Open this HTML file in my browser. Use my saved copy if I have one, or download it first.
https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html
```

</details>

**[Start the AI shell and chat with it (Quick Start)](docs/quick-start.en.md)**

<details>
<summary>Setup prompt for the AI shell</summary>

Paste this into Codex, Claude Code or another assistant that can run commands on this computer.

```text
Help me start the xangiOS AI shell on this computer and send my first message.
Use my existing xangiOS folder or download https://github.com/karaage0703/xangios into a new one.
Check for Node.js 22 or later. Ask before installing anything.
Follow docs/quick-start.en.md and ask which service I want to use (Codex, Claude Code or muse.ai).
Guide me through any sign-in steps so I can enter my credentials myself.
In the folder containing start.mjs, run the command for the service I chose.
Keep the server running and give me the URL printed after Open and instructions to stop it.
Before I type, explain how to select IME to keep drafts local. Then walk me through my first chat.
```

</details>

<p>
  <img src="docs/images/xangios-cover.png" alt="A chip marked with a blue × and two devices displaying the same graph" width="640">
</p>

[Design](docs/design.en.md) · [Architecture layers](#xangios-architecture) · [Using the shell](docs/usage.en.md) · [App development](docs/app-development.en.md) · [Formal verification](docs/formal-verification.en.md) · [Related work](docs/related-work.en.md)

## An OS that rewrites itself

We want your AI to [rewrite the OS itself](docs/design.en.md#an-os-that-rewrites-itself) as it learns how you use your device. Two people could start with identical devices and end up with different operating systems.

With AI enabled in the [development shell](docs/usage.en.md#change-the-interface-you-are-using), try asking “Give this screen a DOS-style interface.” The AI rewrites the shell settings, so you can type your next request on the new screen. Use `/undo` to go back.

In the Docker version, the AI can also rewrite the code that handles your input.

## xangiOS architecture

The [architecture diagram](docs/design.en.md#xangios-architecture) includes planned features. The development shell and AI inference in a virtual machine are currently separate prototypes.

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

## Running AI inference with one instruction type

xangiOS starts with **SUBLEQ**, a single instruction that combines subtraction and a conditional branch. A language model can predict the next token using a sequence of SUBLEQ instructions.

We booted a prototype of xangiOS in a virtual machine on a DGX Spark and ran a 30-billion-parameter language model using SUBLEQ. We asked the model in Japanese to name the capital of France in katakana. It replied “パリ” (Paris).

[How the VM differs from booting directly on hardware](docs/design.en.md#running-ai-on-xangios) · [Read the SUBLEQ inference code (Japanese)](tools/host/inference/README.md) · [Try inference on a development PC](tools/README.en.md#run-subleq-inference-with-a-local-model)

## Running the same binary on different CPUs

We ran the same tic-tac-toe binary, byte for byte, on Arm64 and RISC-V (RV32I) emulators. Each CPU architecture has its own SUBLEQ interpreter, so the program can stay the same.

Our goal is to carry apps between devices without a rebuild. The [common player](tools/player/README.en.md) reads instructions and assets from one `.bin` file. Each device handles its own screen orientation and input hardware.

Run `node start.mjs muse --app demo.bin` and type `/app` in the AI shell to [play with your current model](tools/host/player/README.en.md#model-control). Omit `muse` to play manually.

We’re also considering [building our own CPU](docs/hardware.en.md#running-the-same-binary-on-a-custom-cpu).

## The AI-native languages xang and xan

We designed **[xang](tools/xang/README.md)** and **[xan](tools/xan/README.md)** for AI to write programs. Each language has an assembler that translates programs into SUBLEQ instructions. Both language guides are in Japanese.

Here’s how to add two integers stored in memory. Each memory location, or cell, holds one integer.

| xang | xan | Effect |
|---|---|---|
| `load r0 2`<br>`load r1 4`<br>`store 2 r0+r1` | `124` | Add the values in cells 2 and 4 and store the sum in cell 2. |

The three lines of xang become three digits in xan. In `124`, the `1` means add and the `2` and `4` identify the cells. Some AI models can generate all three digits in a single token.

[Fine-tuning](docs/experiments.en.md#teaching-ai-to-write-xang-and-xan) can improve an AI model’s ability to write code in xang and xan.

The xang assembler is itself written in xang, so it can [read its own source and rebuild itself](tools/README.en.md#rebuilding-the-xang-assembler-with-itself).

[Try xang and xan on a development PC](tools/README.en.md#check-a-controller-and-its-display)

## From a prompt to a binary and a proof

We want AI to generate a Lean 4 proof that each binary it produces meets its specification. We plan to have [xangiOS check the proof before running the binary](docs/design.en.md#checking-ai-generated-programs).

In [our guide to formal verification](docs/formal-verification.en.md), we change one byte in a calculator program and investigate why tapping the edge of the zero key in `12 + 30` gives us `15`.

## License

xangiOS is licensed under the [MIT License](LICENSE). The [Espressif display initialization data used by the Tab5 BSP](adapters/boards/tab5/NOTICE.md) is covered by the [Apache License 2.0](adapters/boards/tab5/LICENSE-esp.txt).
