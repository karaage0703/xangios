# SUBLEQ execution specification

[日本語](subleq-os.md)

The [executor](../adapters/arch/) selects an instruction sequence by program number and runs it using the 24 cells supplied by the caller. The components it calls depend on the application.

## Standalone boot criteria

To pass, the device must boot directly from firmware and handle input, inference, execution, recording, and output entirely on the device with the development PC disconnected. The design for the finished product excludes Linux. Linux on the development PC and the text shell for human operators are debugging tools. See the [device-specific instructions](hardware.en.md).

## Standard startup check

On the Arm64 builds for UEFI and QEMU virt and the Tab5 board test builds, [`xos_start`](../adapters/arch/table.c) runs the [6 instructions in the startup check](../tools/programs.S). This is the only program in the XSQT table. If the first 3 cells change from (3, 5, 1) to (4, −1, 0), the check confirms that execution falls through on a positive result, branches on a negative or zero result, and correctly subtracts a negative number. This checks the executor at startup. Verifying that the product meets the standalone boot criteria above requires a separate test.

The [development shell (Japanese)](../tools/host/shell/README.md) checks that it can distinguish ordinary input from `/undo`. You can optionally include the [samples](../samples/README.en.md). No boot path requires a summary of the task list.

## Binary format

`SUBLEQ a, b, target` writes `cell[b] − cell[a]` to `cell[b]`. If the result is less than or equal to 0, execution jumps to `target`. A positive result advances execution to the next instruction. Programs consist of sequences of this single instruction type.

- The first 4 bytes hold the instruction count N. Each instruction that follows contains the fields `a, b, target`, in that order, each 16 bits wide. All values use unsigned little-endian encoding.
- The working area consists of 24 signed 32-bit integer cells numbered from 0. The executor checks `a, b < 24` and `pc < target ≤ N`. Execution ends when the program counter reaches N. Because the end position must also fit in 16 bits, N ranges from 1 to 65,535.
- The executor rejects out-of-range references, invalid branches, and signed subtraction overflow. If execution ends in an error, it discards the working cells.

### XSQT format

XSQT is a binary format that holds one or more SUBLEQ programs and lets the executor select a program by number. The first 4 bytes of the file, `XSQT`, identify the format. Programs need no fixed allocation, so a single table can hold both short instruction sequences and sequences longer than 4 KiB.

The [example that asks Muse a question](../tools/README.en.md#ask-muse-with-llamacpp) uses [`ai_panel.xsqt`](../apps/ai_panel.xsqt), which contains a single [program that handles questions and responses](../tools/xang/ai_panel.py). Reading from the start of the file gives the following layout.

```text
Byte offset   Contents
 0–11         XSQT identifier, version 1, program count 1
12–19         Offset and length of program 0
20 onward     Instruction count and SUBLEQ instructions for program 0
```

Offsets start at 0. The [code on the PC](../tools/host/llama_chat.py) extracts and runs program 0. The program assigns a number to the question, reads the response, and checks that the numbers match.

### Variable-length instruction tables

The program number identifies the entry that gives the offset and length of an instruction sequence. Extending a sequence leaves the numbers of subsequent programs unchanged.

[XSQT version 1](../tools/program_table.py) stores data in the following order.

1. The first 12 bytes contain the ASCII string `XSQT`, version number 1, and the program count. Each occupies 4 bytes.
2. Starting with program 0, each entry records the byte offset from the start of the table and the length, using 4 bytes for each. The length is `4 + 6 × N` bytes, including the instruction count and excluding trailing padding.
3. The instruction sequences follow the entries immediately, in program number order. Pad each sequence with zeros to the next 4-byte boundary, including the last sequence. Input files need only contain the instruction count and the instructions. For legacy 4 KiB files, the tool verifies and strips the trailing zero padding.

The [code shared by both CPUs](../adapters/arch/table.c) checks every entry and instruction within the capacity specified by the caller. Before execution, it rejects offsets or lengths that disagree with the actual layout, truncated instructions, overlaps, extra data, and unknown versions.

A single program takes at most N steps. When calculating the upper bound for a sequence of component calls, include the number of returns to the caller.

The [standalone UNO Q tic-tac-toe image](../tools/raw.py), the [QEMU boot page](../tools/host/probe.py) that checks a single program, and the 3 games used for ESP-IDF testing still use the original fixed-length format.

See [Instruction tables and memory for inference (Japanese)](../tools/host/inference/README.md#推論の命令表とメモリ) for how inference combines XSQT with I/O connections.

### Controllers that use working memory

The [transfer routine](../adapters/arch/transfer.c) uses 24 cells per invocation. It repeatedly reads from and writes to a separate working memory area and calls components. Link this routine only when needed. The standard boot table and each CPU’s implementation of the SUBLEQ instruction stay the same.

Program 0 in the XSQT table is the controller. Initially, all cells are 0. Before each call, set cells 0–2 to 0, −1, and 1 respectively, and clear cells 4–11 to 0. Preserve cell 3 as the next step number and cells 12–23 as 12 registers. If the step number is negative, stop before calling the controller. On return, perform one transfer according to cell 4.

| Cell 4 | Action |
|---|---|
| −1 / −2 | −1 commits and stops. −2 rejects and stops |
| −3 | Read the word specified by cell 5 into the register (0–11) specified by cell 6 |
| −4 | Write the value in cell 8 to the word specified by cell 6 |
| −5 | Clear the first 24 words of working memory to 0, then set words 1 and 2 to −1 and 1 respectively |
| 0 | Copy the number of words in cell 7 from the offset in cell 5 to the offset in cell 6. Read the original values even if the ranges overlap |
| Positive | Run the component with that number in the same table once, using the first 24 words of working memory |

The routine validates the entire table first. An invalid program number, an out-of-bounds transfer, an unknown request, overflow, or exceeding the call limit causes failure. `fuel` limits the number of controller calls, including the call that requests termination. Each call runs the controller and at most one component. The size of working memory separately limits the number of words a copy can transfer.

Pass [`xos_transfer`](../adapters/arch/ports.h) three nonoverlapping regions aligned to 4-byte boundaries. They hold the instruction table, the committed values, and a working area with the same word count as the committed values. Reserve each region exclusively for the duration of the call. The word count must be at least 24. Only a commit request causes the routine to return success (0) and update the committed values. `xos_transfer_work` takes a working copy that the caller has already isolated. On failure, read only the diagnostic values and discard the copy. Persistence across power loss is outside the scope of these routines.

To combine controllers, pass the parent’s instruction table and an array of children to `xos_chain_work`. The parent table contains only the controller. A positive value in the parent’s cell 4 calls the child with that number, counting from 1. Each child has a fixed instruction table, starting word in the working area, word count, and call limit. Keep the parent and child instruction tables and the array read-only and separate from the working area.

Each child initializes its 24 cells and treats the first word of its assigned range as word 0. A positive request from a child calls a component in its own table. The child cannot access the parent’s array. When the child commits, the parent resumes. If the child fails, the parent stops immediately. The parent counts each child invocation as one call toward its limit. The child’s limit applies separately to each invocation. The routine never copies or rolls back the entire working area.

The development shell calls `xos_app_work` with an additional aggregate limit on words requested by copy operations across the parent and its children. Pass NULL and count 0 when there are no children. The routine checks the remaining allowance before each copy and returns 8 on overflow. It returns 7 on exhaustion of the parent call limit, or the negative one-based child number on exhaustion of a child limit. The existing transfer routines still return 7 in both cases.

Portable packages use `xos_module_work` with a single controller table, isolated working cells and a two-word array holding remaining transfers and copy words. Keep the array separate from the table and working cells. Only a successful return updates the remaining allowances. Discard the working cells on failure.

The [controller](../tools/xang/pipeline.py) uses this mechanism to call the stages of display processing and Japanese text conversion. For the display, `event.bin` calls the xang app, prepares colors and glyphs, and invokes the renderer in that order. The 104 committed words and the visible screen are outside the range accessible to each stage. New values are copied only after all 3 stages succeed. See the [instructions for running the controller](../tools/README.en.md#check-a-controller-and-its-display), [transfer tests for both CPUs](../tests/test_transfer_cpu.py), and [tests for rejected rendering operations](../tests/test_xang_native.py).

### Local communication timing and I/O

The [sender](../tools/xang/src/offer.xang) and [receiver](../tools/xang/src/listen.xang) each handle startup or a single notification in at most 65 transfers. In XSQT, program 0 is the controller, program 1 is the receive component, and program 2 is the send component. Each component can define its own message contents and termination conditions. See also the [tests with alternative components](../tests/test_peer_xang.py).

| Working memory word | Contents |
|---|---|
| 0–23 | Component state. Word 2 is 1 to continue or 0 to stop. Words 4–8 hold the input to the component, 9–13 the message to send at startup, and 18–22 the receiver’s reply |
| 24 | Event type (0 for startup, 1 for data, 2 for disconnection, 3 for no data) |
| 25–29 | Input length and the first 4 bytes. Record any length of 5 bytes or more as 5 |
| 30–34 | Output length (0–4) and individual bytes. A length of 0 suppresses transmission |
| 35 | 1 to wait for the next notification or 0 to stop |
| 36–59 | The 24 words of initial state. Words 40–44 and 54–58 are zero. Preserve the initial state after startup |
| 60, 61 | Remaining wait time and time elapsed during the most recent wait, both in milliseconds |
| 62–72 | Reserved |

Load the initial state, zero the other regions, and run startup once. Only the sender sends the first message. On each notification, clear the previous output. If the elapsed time equals or exceeds the remaining time, pass empty input to the component even if data has arrived. Also use empty input on disconnection. If the wait ends early without data, reduce the remaining time without calling the component. If the component continues processing, reset the timeout to 1,000 milliseconds. Send any output from the call that requests termination before stopping.

The [Linux I/O implementation](../tools/host/peer_socket.c) uses local sockets and a monotonic clock. It reports the duration of each wait in the range 0–2,147,483,647 milliseconds. This total includes only time spent waiting and excludes computation and transmission time. The standard boot instruction table omits this functionality.

## Calling the samples

The [PC sample shell](../samples/README.en.md) provides three games and a calculator. The [Tab5 sample](../adapters/boards/tab5/README.md#pocket-arcade) provides the three games.

### Running the games

The [ESP-IDF test menu](../tools/tab5/arcade.c) is available only when you specify `-DXOS_ARCADE=ON`. The 3 games follow the startup check table. The menu passes the selected 4,096-byte instruction sequence to the RV32I executor. If execution fails, the previous state remains intact.

The [generator](../tools/arcade.py) produces an instruction sequence with only forward branches for each game. Cells 0–2 hold 0, −1, and 1 respectively. Cell 3 specifies the action (0 to start, 1–9 for board positions from top left to bottom right, or 1 for higher and 2 for lower in the guessing game). Cell 4 holds a value from 1 to 9 supplied by the device. Cell 5 holds the final outcome, cell 6 flags an invalid move, and cell 7 counts moves. Cells 8–16 hold the board, and cell 17 tracks whose turn it is in tic-tac-toe. In the guessing game, cells 8–11 hold the current number, the previous number, the score, and the result of the previous guess. SUBLEQ determines the initial layout, updates, wins and losses, and scoring.

### Running the calculator

Opening **CALC** in the [sample shell](../samples/README.en.md) initializes the calculator with key 0 (all clear). On each subsequent tap, the [input component](../samples/apps/calc_input.bin) converts logical coordinates to a key, the [calculator core](../samples/apps/calc.bin) determines the next state, and the [display component](../samples/apps/calc_view.bin) returns rectangle IDs in the order needed to draw digits and signs. Taps in the margins have no effect. HOME returns to the menu. Calculations run locally without inference.

- Cells 0–2 hold 0, −1, and 1 respectively. Cell 3 holds 0 for all clear, the digit’s value plus 1 for a digit, or 11, 12, and 13 for addition, subtraction, and equals respectively. An invalid position returns −1 and skips the call to the core.
- Cell 5 holds the displayed value, cell 6 the saved left operand, and cell 7 the operation (0 for none, 1 for addition, 2 for subtraction). Cell 8 indicates the state (0 for entering digits, 1 immediately after an operator, 2 for a result, 3 for an out-of-range value). Cells 9–12 are scratch space. Cell 18 holds the app number. Cells 19–21 are used for coordinates, rectangle IDs, and drawing steps.
- Integers range from −999 to 999. Subtraction can produce negative numbers. The calculator evaluates operations from left to right and uses the last of consecutive operators. `8 − 3 = =` leaves the display at 5. Pressing equals immediately after an operator returns the left operand unchanged. An out-of-range result displays ERROR. Press a digit or AC to start over.

## Development player image

The builder writes XAZ4 for all [cross-platform player](../tools/player/README.en.md) apps. The four ASCII bytes XAZ4 are followed by three little-endian 32-bit words for expanded size (up to 1 GiB), width and height. The supported dimensions are 1280×720 and 720×1280.

Split XAR2 into 64 KiB pages. The little-endian word at byte 16 gives the distance in bytes from the start of XAR2 through padded JSON and optional SFX1. It is word aligned and at most 5 MiB. Round expanded size up to a page count N. At byte 20, N+1 little-endian words give absolute file offsets of each page and the final end. The first equals 20+4×(N+1) and the last equals file length. Each page is an independent zlib stream of at most 65,600 compressed bytes. Each expands to 65,536 bytes except for a possible shorter final page. XSQT modules can cross pages without changing their contents.

The payload uses little-endian 32-bit words and byte offsets from its start. XAR2, total size, 16384 cells and module count M precede M+1 module offsets including the end, the maximum asset ID and one row of width, height, pivot X, pivot Y and offset per ID starting at 1. Next come a UTF-8 JSON byte count in the low 31 bits of a word, JSON with ui and labels padded with zeros to a word boundary, asset data and XSQT modules. Images use one 0xRRGGBB word per pixel with 0xffffffff for transparency. Zero-width assets store text with the word count in the height field. Positive values reference glyph IDs and −1 through −3 select decimal arguments.

Only when the high bit of the JSON length is set, insert a sound bank between the padded JSON and asset data. Write ASCII SFX1 and a one-word clip count (1–32). Each clip starts with a one-word sample count (1–48,000), then 16 kHz mono signed 16-bit little-endian PCM. Pad odd sample counts with two zero bytes. Asset offsets include the bank.

## Where to make changes when adding instructions or features

| Addition | Where to make changes |
|---|---|
| Computations or screens | Update the [samples](../samples/apps/) and the caller’s registry. Put device-specific operations in the [adapter (Japanese)](../adapters/README.md) |
| Higher-level instructions that expand into SUBLEQ | Add conversion rules. For identical inputs, compare both the results and the state on error before and after expansion |
| Instructions handled directly by the executor | Compare the encoding, executor, and verification model in a separate [experiment](experiments.en.md) |
