# Building and debugging the xangiOS prototype

[日本語](README.md) · [Project overview](../README.en.md) · [Usage](../docs/usage.en.md)

These steps are for debugging the prototype. If you use Linux on a development PC, its role is limited to debugging. The product design requires the device to run independently of the PC. Run commands from the repository root in a compatible shell. Keep the Python tools on the development PC.

The standard boot check tests SUBLEQ arithmetic and branches. The development shell supports input and self-editing. Task management is now a separate research experiment.

Both [Quick Start](../docs/quick-start.en.md) editions show the [calculator and games](../samples/README.en.md) on the right in a wide window. For the same launcher in a manual build, change the build command below to `sh tools/host/shell/build.sh "$lab" --samples`. Use a fresh output directory for each build.

## Development shell architecture

The portable and Docker editions follow the same path from input to display. When you enter `/calc 80-12+3`, xangiOS runs the calculator and draws 71 on the screen. The guest encodes the screen as a PNG and sends it back to the browser through the host. When you start the shell without arguments, all these steps run on your PC.

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: '"Noto Sans CJK JP", "Hiragino Sans", sans-serif'
    fontSize: 19px
    primaryTextColor: '#172f4d'
  themeCSS: |
    .node rect { rx: 7px; ry: 7px; }
    .node b { font-size: 22px; line-height: 1.6; }
    .headline b { font-size: 30px; }
    .option b { font-size: 20px; }
    .base b { font-size: 21px; }
  block:
    padding: 12
---
block-beta
  columns 1
  titlebar["<b>xangiOS development shell</b>"]
  block:clients
    columns 2
    browser["<b>Browser</b><br/>Sends keys and taps, displays PNGs"]
    ai["<b>AI (optional)</b><br/>Runs locally or in the cloud"]
  end
  host["<b>Host (Node.js)</b><br/>Uses /frame for the browser and a CLI or HTTP for AI"]
  guest["<b>Guest (Node.js)</b><br/>Exchanges events with the host over standard I/O and encodes screens as PNGs"]
  programs["<b>xangiOS (SUBLEQ)</b><br/>Japanese input, conversation history, graphics, calculator and games"]
  block:executors
    columns 2
    portable["<b>Portable (WebAssembly)</b><br/>Runs in a Node.js child process"]
    docker["<b>Docker (native)</b><br/>Runs in an isolated container"]
  end

  classDef header fill:#132f52,stroke:#132f52,color:#ffffff
  classDef option fill:#eaf3ff,stroke:#eaf3ff,color:#154882
  classDef layer fill:#f3f6fa,stroke:#b9cadd,color:#183954
  classDef binary fill:#195ac5,stroke:#195ac5,color:#ffffff
  classDef base fill:#d9f3ef,stroke:#409485,color:#114f49
  classDef headline fill:#ffffff,stroke:#ffffff,color:#102a43
  class titlebar headline
  style clients fill:#132f52,stroke:#132f52
  class browser,ai option
  class host header
  class guest layer
  class programs binary
  style executors fill:#d9f3ef,stroke:#d9f3ef
  class portable,docker base
```

- **Portable edition** — The host starts the [guest](host/shell/guest/) as a Node.js child process. The shell and the mini app use separate instances of the [WebAssembly executor](host/shell/portable/port.mjs). The app gets tap coordinates and timer events.
- **Docker edition** — The guest and [native executor](host/shell/runtime/build-port.sh) run in a container with networking disabled. With AI enabled, you can edit the shell and boot the edited version.

Both executors run the [xangiOS programs](host/shell/os/) in blue. The [host](host/shell/server/) handles optional AI connections. This diagram shows the development shell on a PC. See the [product design](../docs/design.en.md#xangios-architecture) for the proposed device architecture.

### Start the portable shell

The [Quick Start](../docs/quick-start.en.md) runs [`node start.mjs`](../start.mjs) with the [bundled WebAssembly runtime, compressed Japanese glyphs and dictionary](host/shell/portable/). AI is off by default. Append `codex`, `claude` or `muse.ai` to enable it. Add `--check` after the provider name to check CLI login. For Codex this also tests whether `codex exec` accepts the editor options by requesting help. Append `--no-open` to print the URL without opening a browser.

- If `node` is missing, install Node.js 22 or later and reopen the terminal. If `start.mjs` is missing, extract the ZIP and enter the folder containing the file.
- On Linux, the launcher uses `xdg-open`. To open the browser yourself, run `node start.mjs --no-open` and paste the printed URL into a browser on the same computer.
- For Codex or Claude Code on Windows, check `codex login status` or `claude` in the same PowerShell window. Use a native executable or the standard npm installation. File-based Claude Code login and muse.ai login require the user profile and temporary folder to be on the same drive.
- The portable [editor](../docs/quick-start.en.md#build-a-mini-game-without-docker) can change appearance, fixed replies and one mini app. Revisions stay in memory until the server stops. Test with `node --test tests/portable_shell.mjs tests/native_cli_platform.mjs`. Maintainers can rebuild the bundled files on Linux with [build.sh](host/shell/portable/build.sh).

### Edit the shell with Docker

Run `sh tools/host/shell/quick-start.sh` without arguments to start without AI. As in the portable edition, the shell makes no AI connections, sends no drafts and disables model switching. The calculator, tic-tac-toe, `/source` and IME still work. For self-editing, append `codex`, `claude` or `muse.ai`.

The Docker edition uses a [launcher](host/shell/quick-start.sh) to build the sample shell, dictionary and font ROMs with this [Dockerfile](host/shell/Dockerfile). Node.js on the host runs the server and connects to the AI CLI. The shell runs in a container without network access. The launcher sets `XOS_IMAGE_NODE=1` to use Node.js from the container image. The server listens on `127.0.0.1`.

- If Docker is unavailable, start Docker Engine on Linux or launch Docker Desktop and wait for `docker info` to succeed. If Docker denies a mount, check that it can share the repository and the folder printed as `Workspace`.
- If chat fails, check your provider in the same terminal, for example with `node start.mjs muse.ai --check`. Sign in to Codex with ChatGPT. On macOS, the server leaves `CLAUDE_CONFIG_DIR` unset so Claude Code can use its [default Keychain entry](https://code.claude.com/docs/en/authentication). If you set `ANTHROPIC_API_KEY` before startup, it takes precedence.

### Start the shell

To try the shell on Mac, Windows or Linux, follow the [portable shell instructions](#start-the-portable-shell). The steps below cover a manual build on Linux.

On a Linux development machine, install Node.js with headers, a C compiler and Docker. Have the local image named below available. Set up the model you want to use.

- **Codex (default when running the development server `server/main.mjs` directly)** — Sign in to the Codex CLI with ChatGPT. Streaming uses the [Codex App Server](https://developers.openai.com/codex/app-server/) and file-based CLI authentication.
- **Muse (local)** — Start the [llama.cpp server](#ask-muse-with-llamacpp) on the development PC and open the shell at `/?model=muse`.
- **Claude Code** — Sign in to the [Claude Code CLI](https://code.claude.com/docs/en/cli-reference) using file credentials at `~/.claude/.credentials.json`, or set `ANTHROPIC_API_KEY` before launch. Open `/?model=claude`. The shell shows “Claude” and runs each turn with tools disabled in an empty directory.
- **muse.ai (cloud)** — Install the [third-party muse-cli](https://github.com/nikships/muse-cli) with `uv tool install muse-cli`. [Initial setup](../docs/quick-start.en.md#try-muse-on-the-free-plan) uses your browser login data. Set it up yourself only if you trust the CLI. `node start.mjs muse.ai --check` verifies the connection without creating a chat or sending a prompt. Keep the output of `muse-cli status` private because it includes account information.

If you pinned muse-cli in an earlier installation, `uv tool upgrade muse-cli` [keeps the version constraint](https://docs.astral.sh/uv/concepts/tools/#upgrading-tools). Run `uv tool install --upgrade muse-cli` to remove the pin and upgrade.

Start muse.ai with `node start.mjs muse.ai` or `sh tools/host/shell/quick-start.sh muse.ai`. Its URL uses `/?model=muse-cloud`. The host finds the muse-cli Python interpreter via `uv tool dir`. To use a different environment, set `XOS_MUSE_PYTHON` to the absolute path of a Python interpreter with muse-cli installed.

Both editions start in AI変換 mode when you specify an AI provider. **AI変換 mode sends drafts and uncommitted IME text to the selected model before you submit.** Codex, Claude Code and muse.ai process them in the cloud. Local Muse runs on the development PC. Select IME before typing to disable completions. Submitted requests include recent conversation history. Edits can also share source code and boot results. Docker edits send one complete source file.

**Each tab opens separate muse.ai side chats for completions, conversation and edits as needed.** In AI変換 mode, a nonempty draft triggers a request after about a second of inactivity. Conversation and action selection include shell instructions and history. The Docker edition starts a fresh chat for each file selection and each source generation. Submitted content stays on the service after input changes, timeouts, reloads and “新しい会話”. The assistant retains its connected services and permissions. Keep secrets out of the input and check the chat before retrying.

Edits made with muse.ai survive reloads. If a revision changes anything beyond `skin.json`, the browser asks before letting that revision send data to the cloud. Cancelling blocks AI requests until you reload or switch revisions.

If you have the dictionary and font ROMs, set `d` to their directory. Only the optional muse.ai connection still needs Python.

<details>
<summary>Build the ROMs for the first time with uv and Noto Sans CJK JP</summary>

```sh
d=$(mktemp -d)
uv run python -B -m tools.xang.lexicon "$d/words.rom" --terms tools/host/shell/terms.tsv > "$d/words.sha256"
uv run --with pillow python -B -m tools.host.external.font "$d/font.rom"
```

The [shell vocabulary](host/shell/terms.tsv) includes にほん → 日本. To use IPADIC, keep `--terms` and pass the directory containing the EUC-JP CSV files and `matrix.def` to `--ipadic`. To keep custom terms, combine them with the shell vocabulary, pass the combined file to `--terms` and rebuild the ROM and hash in a new directory.

</details>

Run the following from the repository root in the same shell and open the printed URL. The server listens on loopback by default. For another device, append `--host` with a Tailscale IPv4 address and `--port` with a free port to the last command. Only untagged devices with the same owner can connect. They can use the models available on the host.

```sh
lab=$(mktemp -d)
sh tools/host/shell/build.sh "$lab"
mkdir "$lab/rom"
cp "$d/words.rom" "$d/words.sha256" "$d/font.rom" "$lab/rom/"
chmod -R a+rX "$lab/rom"
image=$(docker image inspect ubuntu:24.04 --format '{{.Id}}')
XOS_DEVICE="$lab/device" XOS_ROM="$lab/rom" \
  node "$lab/tree/tools/host/shell/server/main.mjs" --image "$image" --versions "$lab/versions"
```

Tap the model name or press `F4` to cycle through Codex, Muse, Claude and muse.ai. Each has a separate conversation and draft. Use `F3` to switch between AI変換 and IME. Select a suggestion with `Tab`, press `Enter` to insert it, then press `Enter` again to send. Select IME for the kana conversion example in the [usage guide](../docs/usage.en.md).

### Try the development shell on Tab5

This debug build requires a host. The Tab5 runs [layout, tap and key handling](tab5/landscape.xang) on RV32I. The development PC runs the shared xang shell, dictionary, Muse and boot checks for edits. A [USB bridge](host/tab5_shell.py) exchanges input events and frames. The Tab5 bridge uses only the local Muse provider. AI conversion shares drafts with Muse on the development PC.

Follow the steps above with a fresh `$lab`, start Muse and add `--host 127.0.0.1 --port 19070` to the shell server command. In another terminal with ESP-IDF 5.4.4 enabled, set `lab` to the same absolute path and run from the repository root.

```sh
node tools/tab5/build-layout.mjs "$lab" "$lab/layout.xsqt"
(
  cd adapters/boards/tab5
  uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
    -G "Unix Makefiles" -B "$lab/build-shell" -D SDKCONFIG="$lab/sdkconfig.shell" \
    -D XOS_SHELL=ON -D XOS_LAYOUT="$lab/layout.xsqt" build
)
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -B -m tools.tab5_elf \
  --boot "$lab/build-shell/xos_tab5.elf"
uv run --with pillow python -B -m unittest tests/test_tab5_shell.py
```

[Check the board and flash layout](../adapters/boards/tab5/README.md#実行と復元) before flashing this build. On the USB host, set `PORT` to the verified serial device and close any serial monitor. For a separate development PC, forward its loopback port over SSH with `-L 127.0.0.1:19070:127.0.0.1:19070`.

```sh
uv run tools/host/tab5_shell.py --serial "$PORT" --port 19070 --version-file "$HOME/.tab5-shell-version"
```

Try the [keyboard controls](../docs/usage.en.md#tab5-keyboard). The file stores the active revision ID only. Choose a separate file for each development environment. Restart the bridge after unplugging and reconnecting USB.

### Control web search

[Web search](host/shell/server/settings.mjs) is off by default. To allow it for Codex replies, prefix the launch command above with `XOS_WEB_SEARCH=live` before `XOS_DEVICE=...`. Search terms may leave the host.

Unset the variable or set it to `disabled` and restart to turn search off. Open `/?search=off` to opt out in one tab. This setting only affects Codex chat replies.

### Control apps from an external agent

For the calculator and games, build with `sh tools/host/shell/build.sh "$lab" --samples`. The standard build allows connections and viewing but rejects app operations with status 8.

Keep the server running. In a second terminal, replace the example origin with the one printed at startup. For a phone, use the Tailscale address reachable by the same owner.

```sh
node tools/host/shell/control.mjs http://127.0.0.1:8080
```

Open the first response’s `watch` link on the display. Send one JSON line at a time on stdin to place X in the center and O in the top left. Agents can use the same interface without clicking coordinates or calling a model.

```jsonl
{"action":"open","app":"lines"}
{"action":"move","position":5}
{"action":"move","position":1}
{"action":"state"}
```

- `open` supports `lines`, `lights`, `rise` and `calc`. Positions for `move` run from 1 through 9 in row order. Other actions are `high`, `low`, `reset`, `home` and `{"action":"calculate","expression":"120+45-8"}` (1–12 additions or subtractions, operands 0–999, optional leading minus).
- Check `state.app`, `state.result` and `state.status` (0 for success). For Lines, `board` uses 0 for empty, 1 for X and 2 for O. While `outcome` is 0, `turn` gives the next player. Outcomes 1 and 2 identify the winner, 3 a draw.
- Send `{"action":"close"}` to end the session and revoke the link. Each session starts from the factory image. It shares the six-terminal limit with interactive sessions and expires after one hour of inactivity or on eviction. Watching or reading state does not extend the lifetime.

#### HTTP clients

Use `POST /control` with `Content-Type: application/json` and the server’s exact `Origin`. Send `{"action":"start"}` and keep the returned `token` private. Add it and the latest response’s `sequence` to each subsequent command. Only `token` is required with the `state` action. Check state before retrying after a disconnect, HTTP 409 (stale sequence) or 429 (busy).

Share only the read-only link `/watch#<view>`. The display posts `view` and `after` (last displayed sequence, initially 0) to `/watch` for the latest PNG and `X-Sequence`. If nothing changes in 20 seconds, repeat after HTTP 204. Slow displays skip intermediate frames. HTTP 404 indicates an expired session.

### Shell tests

<details>
<summary>Automated checks</summary>

Stop the server and use the same shell to check I/O, glyphs, [self-editing and recovery](../tests/native_shell.mjs). These checks use scripted model responses.

```sh
node --test tests/native_device.mjs tests/native_muse.mjs tests/native_ai_parity.mjs
node tests/native_editor.mjs "$lab/tree"
node tests/native_dos_colors.mjs "$lab/tree"
node tests/native_app_parts.mjs "$lab/tree"
node tests/native_font.mjs "$lab/tree" "$lab/rom"
node tests/native_shell.mjs "$lab/tree" "$lab/rom" "$image"
node tests/native_live.mjs "$lab/tree" "$lab/rom" "$image"
```

For the sample build, append `--samples` to both of the last two test commands.

</details>

## Ask Muse with llama.cpp

On a development PC, install a C compiler, uv and llama.cpp. Set `GGUF` to the path of a Muse Glimmer model you can use, then start the server.

```sh
llama-server -m "$GGUF" --host 127.0.0.1 --port 8001 --alias muse-glimmer-1.5-30b --jinja
```

From the repository root in another terminal, run one request.

```sh
printf 'What is the capital of Japan? Just the city name.' | uv run python -B -m tools.host.llama_chat
```

The [XSQT format](../docs/subleq-os.en.md#xsqt-format) stores one or more SUBLEQ programs in a single file. A table maps each program number to its byte offset and length. In `apps/ai_panel.xsqt`, program 0 is the [controller](xang/ai_panel.py) that frames the request, parses the reply and matches its ID. The local llama-server runs inference. Standard boot needs neither a model nor a server.

Each invocation reads one UTF-8 prompt (1–512 bytes) and writes one answer (1–4096 bytes). The host is fixed to 127.0.0.1. Match `--port` and `--model` to the port and alias. Defaults are `--max-tokens 800 --timeout 600` (seconds). Truncated answers and model mismatches fail the request. Rebuild the controller with `uv run python -B -m tools.xang.ai_panel > apps/ai_panel.xsqt`.

### Ask over USB from Tab5

Build the [dedicated ESP-IDF firmware](../adapters/boards/tab5/README.md#usb-チャット端末) with `-D XOS_AI=ON` in its own build directory. Connect Tab5 over USB to the POSIX development PC running llama-server above. Close any serial monitor and set `PORT` to the verified device path.

```sh
uv run python -B -m tools.host.ai_bridge --serial "$PORT" --port 8001
```

Set **Count** (default 800), type a question and tap **Send**. **Stop waiting** releases the terminal while the PC finishes its request. The controller ignores stale reply IDs. The bridge handles one request at a time at 115200 bps, 8N1. Press Ctrl+C to exit. Omit `--serial` to test over stdin and stdout. LF terminates each `XAI1 id 4 max_tokens question` or `XAR1 id status reply` line. IDs are 1–999999. Status is 0 for success and 1 for failure. Text uses lowercase hex over UTF-8 bytes with the same limits as on the PC.

## Run an external app on a Mac

Put `program.bin` (forward SUBLEQ) and `panel.bin` (RGB565 palette and tile data) in a directory such as `../calc`. With Python 3.10 or later and uv, run this command from the repository root.

```sh
uv run --with unicorn==2.1.4 python -m tools.host.personal ../calc --open
```

The monitor takes its code from this repository. External HTML, scripts and manifests are ignored. Cells 19 to 21 receive raw x, y and either −1 for a tap, 0 for initial redraw or a character code. Cells 3, 4 and 13 to 17 identify seven rectangles to copy in order. Zero skips a slot. The program determines the content. Stop with Ctrl+C. Pass `--cpu rv32i` to resume with the same 24 cells and screen on another simulated CPU.

The monitor checks all seven outputs before saving. An invalid tile ID, a rectangle outside the panel or missing pixel data leaves the previous revision intact. The state file records each opaque tile once, in order of its last draw. This takes at most 256 extra bytes. The browser uses the `tiles` list from `GET /api/state` to restore the screen without replaying any inputs. Older files only retain the final seven outputs. Earlier pixels cannot be recovered from those files.

The directory name must match `[a-z0-9][a-z0-9._-]{0,95}`. State lives in `~/.xangios/<name>.state`. Use a fresh `--state-dir` after changing either binary. A stale request receives HTTP 409. This is a development tool. Testing it does not validate a board boot or formally verify the emulator.

## Check a controller and its display

Build the [development terminal](host/xang_native.cpp) on Linux with uv, a C compiler, a C++17 compiler and the zlib development headers. Arm64 uses the board's instruction loop. Other little-endian hosts use the C reference loop.

```sh
work=$(mktemp -d)
printf 'にほんご 日本語 10\nへんかん 変換 20\nへんかん 返還 30\n' > "$work/terms"
sh tools/build-xang.sh "$work/bin" --terms "$work/terms" --geometry-only
app=tools/xang/examples/touch.xang
"$work/bin/xang" app "$app" "$work/result" 2 120 50 0
"$work/bin/xang" check "$app" "$work/result/control.bin"
printf '000124\n' > "$work/add.xan"
"$work/bin/xang" xan "$work/add.xan" "$work/add.bin"
"$work/bin/xang" convert nihongohenkan
"$work/bin/xang" convert nihongohenkan 0 1
```

Once built, the terminal runs xang apps and assembles xan programs without Python. The two conversion commands print 日本語変換 and 日本語返還.

- The **xang** app [touch.xang](xang/examples/touch.xang) saves the tap's x coordinate in word 40. The circle in `result/frame.png` moves from (30, 120) to (120, 120). The terminal saves the event handler in `control.bin` and the last 104 committed words in `state.bin`.
- The **xan** program `000124` clears cell 0 and adds cell 4 to cell 2. The [assembler](xan/pack.xang) emits four SUBLEQ instructions. The `xan` command validates the instruction format and writes a new file. Execution and proofs against an application specification are separate steps. See the [instructions and initial values](xan/README.md).

After initialization, `app` accepts groups of four words giving the event (0 initialize, 1 tick, 2 tap, 3 key, 4 redraw), x, y and key. [event.xang](xang/src/event.xang) puts these in words 32–35. The app writes [drawing ports](xang/README.md#アプリの入出力), [assets.xang](xang/src/assets.xang) prepares colors and glyphs and [raster.xang](xang/src/raster.xang) draws the 360 × 480 frame. Words 24–127 and pixels are committed only after all three stages succeed.

- Omit `--geometry-only` for text and numbers with Noto Sans CJK Bold. Add characters from a UTF-8 file with `--chars FILE` and select font sizes with e.g. `--sizes 16 24`. Use `--latin` for Pillow's built-in Latin font. SUBLEQ handles colors, character widths, positioning and size selection. Missing characters, unavailable sizes and exhausted space cause rejection.
- The controller in `convert.bin` finalizes up to 420 characters of romaji and passes the reading to the kana-kanji decoder. Optionally supply zero-based candidate indexes for the segments. Each UTF-8 row of `--terms` contains a reading, spelling and cost separated by spaces. Use `--ipadic` with an EUC-JP dictionary directory or `--dictionary ROM SHA256` with the output of [lexicon](xang/lexicon.py). An empty dictionary passes the reading through. Keep personal builds private as they embed the vocabulary and font data.
- [Z3](host/xang_check.hpp) compares the generated instructions with the intermediate representation each time the assembler builds a xang program. It compares the next step, transfer request and registers, assuming no intermediate overflow. Use `check` for a saved image. The proof excludes the full application specification, termination for all inputs and the C implementation.
- Python prepares ROMs once and supports development and verification. The terminal accepts new apps without rebuilding the assembler. Run `sh tools/check.sh` to check reproducibility, altered instructions, transfers on both CPUs and state retention on rejection.

## Rebuilding the xang assembler with itself

Both the xang assembler and the [xan assembler](xan/pack.xang) are written in xang. We first rebuild the xang assembler and then use its second generation to assemble the xan assembler.

The standard `build-xang.sh` starts from [prebuilt SUBLEQ binaries](../apps/xang/) of these three programs.

- [assemble.xang](xang/src/assemble.xang) controls both stages. Failure in either prevents publication.
- [read.xang](xang/src/read.xang) parses source, resolves labels and writes expression records.
- [emit.xang](xang/src/emit.xang) turns those records into SUBLEQ instructions.

The [xangc development host](host/xangc.cpp) reads the three images from the selected directory, transfers source bytes, runs the CPU loop and checks the result with Z3 before writing it. SUBLEQ handles parsing and instruction selection. The executable contains no built-in assembler image.

The first command after creating the temporary directory prepares the Z3 development library and ROM kit. The variable `z3` identifies the directory containing `include/z3++.h` and `lib/libz3.so.4.15`. With these available, the remaining build runs without Python. Rebuilding just the assembler requires no dictionary or glyphs.

```sh
work=$(mktemp -d)
z3=$(uv run --with z3-solver==4.15.4.0 --with pillow==12.3.0 python -B \
  -m tools.xang.package "$work/kit" --geometry-only)
mkdir "$work/seed"
for part in read emit assemble; do
    cp "apps/xang/$part.bin" "$work/seed/"
done
sh tools/build-xangc.sh "$work/host" "$z3"
sh tools/selfhost.sh "$work/host/xangc" "$work/seed" tools/xang/src "$work/gen"
diff -qr apps/xang "$work/gen/second"
sh tools/build-xang.sh "$work/bin" --kit "$work/kit" "$z3"
diff -qr "$work/gen/second" "$work/bin/images"
```

[selfhost.sh](selfhost.sh) builds 11 images from the three seeds, then reloads the three newly built seeds to assemble the same sources again. It stops on any byte difference. The first `diff` also compares against the checked-in images. The normal terminal embeds the second generation. Use fresh output directories for each run.

Assemble a single edited file with `"$work/host/xangc" "$work/gen/second" input.xang output.bin`. See the [grammar and memory layout](xang/README.md). Self-hosting covers the xang programs. The C/C++ development host, CPU loop, Z3 and data for the dictionary, glyphs and romaji rules are prepared separately. Regenerate the kit if those data or their layout change.

## Where the app binaries come from

[`apps/`](../apps/) and [`samples/apps/`](../samples/apps/) hold portable SUBLEQ binaries. Programs can reach that format in several ways.

- The [xang tools](../apps/xang/) are assembled from [`.xang` sources](xang/src/). The [development shell](host/shell/os/) also uses xang for input and rendering.
- [arcade.py](arcade.py) generates instructions for games such as tic-tac-toe. We used [Z3 checks](prove_calc.py) to select the calculator’s [calc.bin](../samples/apps/calc.bin) from candidates generated by Muse. [calc_ui.py](calc_ui.py) generates its input and display programs.

## Local socket pair

Use the [two controllers](xang/peer.py) on little-endian Linux. Supply two XSQT tables, each containing its controller followed by the receive and send handlers in that order. Provide 24 initial signed 32-bit words in little-endian order. See the [port layout](../docs/subleq-os.en.md#local-communication-timing-and-io).

```sh
work=$(mktemp -d)
cc -std=c11 -O2 -Iadapters/arch tools/host/peer_socket.c \
  adapters/arch/transfer.c tools/host/reference_loop.c -o "$work/peer"
"$work/peer" offer.xsqt listen.xsqt initial.bin
```

On Arm64, substitute `adapters/arch/arm64/run.S` for the C reference loop. Pass `-` as the second argument to use a connected Unix `SOCK_SEQPACKET` on stdin. Each line on stdout contains the process ID and words 24–35. Use trusted images. No external network is involved.

## Binary images

Build the In Line prototype from checked-in binaries using the Python standard library. The output directory must be new. Tests also use Unicorn and QEMU with UEFI firmware.

```sh
uv run python -B -m tools.raw images
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_raw*.py' -v
```

- `images/tab5-ram.bin` targets ESP32-P4 RAM and an active USB Serial/JTAG interface. **Do not flash this image.** The display and touch demo uses a separate build.
- `images/BOOTAA64.EFI` targets Arm64 UEFI on the UNO Q. The test boots it on a temporary QEMU disk.

Both images start the game directly. They share the game's SUBLEQ code and its input and display logic. Each board adds one SUBLEQ driver and native startup, interpreter and I/O code. The [tests](../samples/tests/test_raw.py) compare all 24 cells. This revision still needs a hardware test.

Enter 1–9 to play in row-major order. The last character after the nine squares shows the next player (1 or 2), winner (X or O) or draw (=). Try 1, 4, 2, 5, 3 to get `XXXOO....X`. Use 0 to reset and # to exit. The UNO Q returns to firmware and the Tab5 waits for reset.

## Tab5 panel image

Build Pocket Arcade for Tab5 v3 (ST7121 display and ST712x touch). The standard packer uses the Python standard library and checked-in binaries. Choose new output paths.

```sh
uv run python -B -m tools.panel panel.bin
uv run python -B -m tools.panel --ram panel-ram.bin
uv run python -B -m tools.panel_probe panel-test-ram.bin
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_panel*.py' -v
```

Check the three calculator binaries without loading a model. Training and generation run only during development.

```sh
uv run --with unicorn==2.1.4 python -B -m unittest discover -s samples/tests -p 'test_calc*.py' -v
uv run --with z3-solver==4.15.4.0 python -B -m tools.prove_calc
```

Use `panel.bin` for normal operation. Check the board, partition layout and backup before updating the app partition. Preserve the existing ESP-IDF bootloader. The app uses ROM routines for delays and cache invalidation and links no SDK or GUI library. The optional `--trace` build sends diagnostics including touch coordinates over USB. Both RAM images are for the ROM loader only. **Do not flash them.**

To compare the two boot paths, build a three-segment diagnostic image with `uv run python -B -m tools.panel_probe --flash panel-test-flash.bin`. Replay opens CALC first and ends at HOME. Restore the normal image for finger input.

Tap LIGHTS to turn all the lights off, LINES to place three marks in a row, or RISE to predict the next number. RESET restarts the game and HOME opens the menu. CALC opens the three-digit calculator. Try `12 + 7 =` for 19 and `AC 8 − 13 =` for −5. Use HOME at the top right to return to the menu.

The [earlier on-device replay](../samples/tests/fixtures/tab5/README.md) checks the application state and framebuffer checksums. The initial version displayed the menu but missed finger input. The revised reader checks all ten contact slots. The Tab5 responded to a physical tap with the revised game image (`1902490`).

### Choose the menu order

Run `uv run python -B -m tools.panel sorted.bin --menu rise lights lines calc` to place RISE first. List each ID from the [catalogue](panel_apps.py) exactly once. Omit the option in a standard build to use the stored UI. Specifying an order rebuilds the artwork and touch program only. Requesting the default order produces the same bytes as a normal build.

An ID names the entry in `samples/apps/<ID>.bin`. Registration order fixes dispatch numbers independently of screen position. XSQT version 1 uses variable-length programs, 24 cells, touch and LCD. The builder rejects duplicates, unsupported versions or I/O, missing entries and invalid instructions. Key zero initializes an app. Touch events trigger actions and redraws. HOME returns to the menu. The next app reuses the scratch frame. This does not persist sessions or load arbitrary external programs.

### Add CALC to the three games

Build both images from the same sources on the development PC. These are for RAM loading only. **Do not flash them.**

```sh
uv run python -B -m tools.panel --ram three-ram.bin --games-only --menu rise lights lines
uv run python -B -m tools.panel --ram four-ram.bin --menu rise lights lines calc
```

With `--games-only`, the builder clears the fourth route, omits the CALC programs and draws only the background there. The three-game RAM build without `--trace` reads no CALC program files. To add CALC, drop the flag and include `calc` in the menu order. This fills the route with the action, input and view IDs and includes the [three CALC programs](../samples/apps/). The builder regenerates menu touch handling (SUBLEQ) and artwork. Tab5 machine code, drivers and peripheral data stay identical. This covers fixed slots and build-time registration only.

Run the `test_panel*.py` command above to [compare images](../samples/tests/test_panel_apps.py) and [execute RV32I](../samples/tests/test_panel.py). The RAM images measured 84,352 and 103,488 bytes respectively. Tapping the vacant card launched nothing. In the four-app build we entered `12 + 7 =` and other calculations, pressed HOME, opened LIGHTS and made a move. After each input the tests matched state and pixels against the reference and checked that the routes, directory and all programs stayed intact. The standard flash image is 103,536 bytes. This comparison ran on the development PC. Physical taps and display output remain unverified for this change.

## Run one SUBLEQ instruction on an Arm64 PC

[Native](host/native.py) calls the [Arm64 interpreter loop](../adapters/arch/arm64/loop.bin) from Python. The CPU executes the loop, which reads and runs the SUBLEQ instructions. The [Tab5](../adapters/boards/tab5/README.md) runs its own RV32I interpreter. The board boots and runs without Python or `Native`.

On an Apple Silicon Mac or Linux aarch64, use a 64-bit little-endian Arm64 build of Python 3.10 or later, `uv`, and either `clang` or `cc`. The first call builds a temporary library from [run.S](../adapters/arch/arm64/run.S) and `loop.bin`. This example uses only the Python standard library and the repository code. Run it from the root of a trusted checkout. It subtracts cell 0 from cell 1 and prints `5 - 2 = 3`.

```sh
uv run python - <<'PY'
from struct import pack, unpack
from tools.host.native import Native

program = pack("<I3H", 1, 0, 1, 1)
cells = pack("<2i", 2, 5) + bytes(88)
result = Native(program).execute(cells)
values = unpack("<24i", result)
assert values == (2, 3) + (0,) * 22
print("5 - 2 =", values[1])
PY
```

## Run SUBLEQ inference on DGX Spark

Choose the command at launch. [Ask Muse with llama.cpp](#ask-muse-with-llamacpp) runs the model in a local `llama-server`. The commands below use the xangiOS SUBLEQ programs to run the model.

[Build with `--spark`](../adapters/boards/spark/README.md) on a Linux Arm64 host with KVM to boot a freestanding xangiOS guest for each request. The guest runs the text path of Muse Glimmer 1.5 30B using the Arm64 SUBLEQ loop. Start with one generated token. Earlier CPU builds took tens of seconds per token on this 30B model. With `--spark --cuda`, run `spark-gpu` to dispatch parallel SUBLEQ blocks to the host GPU while one guest CPU controls execution. This requires shared CPU/GPU page tables. The standalone host runners are `cpu` and, with `--cuda`, `gpu`.

For Muse on DGX Spark, build with `--spark --cuda --prefill-batch 32 --compact-prefill` to share weight reads across 16 input positions. The [Spark instructions](../adapters/boards/spark/README.md) show how to keep weights resident, cap pinned memory with `XOS_PIN_MIB`, and check two complete answers. Resident matrices converted from BF16 use lossless 10-bit or 12-bit indices. Set `XOS_PACK_BITS=12` at startup to fix the dictionary index width at 12 bits. Matrices converted from Q4_K use a [separate compression scheme](../adapters/boards/spark/README.md#生成候補の検証).

This configuration groups post-projection normalization, residual addition and the next normalization by position. Within the first 1,024 positions, batches of at least four live inputs can scan the history together. Padding never enters the key or value history.

For speculative Muse generation, build with `--prefill-batch 16 --draft-batch 16`. The draft size must be 1–16 and at most the prefill size. The default of 1 disables speculation. SUBLEQ uses only confirmed generated IDs. It extrapolates the last three equally spaced single-token integers (0–999) with a common separator or copies a continuation after a matching eight-ID suffix within 64 positions (four IDs for a period of four or less). The `--ids-only` build supports copying only. Each guess is checked against greedy argmax in order. A mismatch resumes from the actual argmax. Generation runs sequentially without a proposal or once the KV window wraps.

For experimental tree verification on the Spark development host, add `--spark --cuda --muse-q4-k "$GGUF" --compact-prefill --prefill-batch 32 --draft-batch 16 --proposal-tree --text-stop 200008` to the text pack command. A prefill batch of 16 also works. Point `IMAGE` at the output directory, `GGUF` at the same weights used by the packer and `DRAFT` at the matching DFlash2 GGUF. Use trusted local files and CUDA-enabled PyTorch. Proposal weights and KV use memory outside the resident budget.

```sh
XOS_RESIDENT_MIB=39000 XOS_DEVICE_MIB=39000 XOS_PIN_MIB=0 TRACE=1 \
  uv run --with torch==2.13.0 --with numpy==2.5.5 python -m tools.host.inference.proposals \
  "$IMAGE" "$GGUF" "$DRAFT" 336
```

Use the XSR1 stream format described in the [Spark resident example](../adapters/boards/spark/README.md). Startup converts the proposal weights. Each request clears the proposal history. The [host Python and PyTorch process](host/inference/proposals.py) proposes up to 15 candidates. [SUBLEQ programs](inference/tree.py) verify them and select the output IDs. Include proposal and transfer time in generation measurements. Starting this image directly with `spark-gpu` leaves the input empty and runs generation sequentially. Other builds and launchers require no PyTorch.

Set `XOS_DEVICE_MIB` to cap the compressed matrices placed in CUDA device memory. The default of zero keeps them on the host. With `TRACE=1`, the resident launcher reports time to first token selection and time spent selecting subsequent tokens. Rebuild the image to use the multi-cell sum of squares for Muse post-projection normalization.

## Run SUBLEQ inference with a local model

Build the image once on a little-endian 64-bit Linux development host with GCC, OpenMP, Python 3.10 or later and uv. Reuse the same files for different inputs, output counts, context limits and model choices. Set `SNAPSHOT` to a local Muse directory and choose a new directory for the image. Standard board builds exclude this development runner.

```sh
image="$PWD/local-inference"
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.pack "$SNAPSHOT" --out "$image"
export OMP_NUM_THREADS=10 OMP_WAIT_POLICY=passive
printf '東京' | "$image/cpu" "$image" text 1 65536 muse_glimmer
printf '東京' | "$image/cpu" "$image" encode 1 auto
printf '11196' | "$image/cpu" "$image" decode 1 auto
printf '200000' | "$image/cpu" "$image" ids 3 auto
```

- [pack](host/inference/pack.py) reads `config.json` and BF16 tensor headers and assembles constants, tokenizer tables, programs and memory connections into `program.xsi`. The image directory links to `model.safetensors` or the shards in `model.safetensors.index.json`. Keep those files in place. Keep the image and the weights private. For ID-only use, pass `--ids-only` to omit the tokenizer and its build dependency.
- For the experimental Muse Glimmer 1.5 30B text Q4_K import (GGUF v3, 32-byte alignment), add `--muse-q4-k "$GGUF"` to the pack command above. Supply one matching BF16 snapshot for `config.json` and `tokenizer.json`. Omit `--ids-only`. Conversion runs offline with the existing text build dependency and GCC (`_Float16`, OpenMP). Allow about 52 GiB for `source-0`, used by the CPU or `--spark` KVM image. The installed runner uses the converted weights. Keep the original GGUF if you plan to launch the DFlash2 proposer. Projections use signed Q15 and the output layer uses Q13. Embeddings and gains use BF16. Generated text may differ from the BF16 model.
- Run `cpu IMAGE MODE COUNT LIMIT [MODEL]`. The `text` mode reads UTF-8 on stdin and decodes only the generated IDs. The `ids` mode reads comma-separated IDs and prints space-separated predictions followed by the final maximum score in Q16. The `encode` and `decode` modes only convert data and ignore the count and limit. No implicit start token or chat formatting is added. By default generation runs for the requested count, including any end tokens. For text, build with `--text-stop ID` to stop on that ID and omit it from the decoded response.
- Install one snapshot per type with `pack "$SNAPSHOT" "$RNN_SNAPSHOT" --out "$image"`. Omit the model or use `auto` to choose the first one. For the recurrent model try `printf '0,2' | "$image/cpu" "$image" ids 6 auto xos_rnn`. Only Muse supports text. Input count + output count − 1 must fit the supplied limit. Use `auto` for the model capacity. Oversized requests fail without truncation.

### Execution

Python assembles the text inference program at build time. `pack --spark` stores SUBLEQ programs, wiring and constants in `program.xsi`. The [source guide in Japanese](host/inference/README.md#推論コードの読み方) traces both the shared programs and the instructions generated for a particular build.

[Request handling](inference/boot.py), model selection, [splitting](inference/split.py), [BPE and decoding](inference/bpe.py) and count checks run in SUBLEQ. The [compiler](inference/core.py) uses SBQ3 as a build-time intermediate form. The [linker](inference/lower.py) turns row and column loops, address calculation, transfers and branches into SUBLEQ programs. The [arithmetic programs](../apps/inference/) perform dot products, advance positions and select the first maximum. Each selected ID feeds the next position.

Run `pack` again in a fresh output directory to enable the speedups. Eligible projections process 512 columns at a time. The build predecodes short SUBLEQ block pairs. The loader checks both programs and their pin layouts before using a predecoded pair. Set `TRACE=1` to see the match count. Use `pack --interpret` to interpret instructions individually. Both `--compact-prefill` and `--proposal-tree` require predecoded execution and cannot be used with `--interpret`.

The [GPU runner](host/inference/gpu.cu) includes CUDA C++ headers with the `.cuh` extension at build time. For example, the [integer projection](host/inference/integer.cuh) uses GPU matrix instructions after checking the program and its wiring. If the range checks cannot rule out overflow, the runner rechecks the computation using the original instruction sequence. The [inference guide](host/inference/README.md#繰り返す命令列の実行) describes these checks.

The [host runner](host/inference/machine.c) checks the XSI1 or XSI2 image, maps memory and connects pins to cells before and after each block. Each program uses 24 cells with forward-only internal branches. A block can fall through to the next block or take its successor from a cell of the executing program. Each parallel lane receives its number and the team width. Arm64 uses the existing machine code loop. Use `--cpu portable` for portable C. The installed runner needs neither Python nor an external API when launched directly. Fixed-point approximations can change predictions. Invalid addresses and subtraction overflow discard partial output. Only execute trusted images. Set `XOS_WATCHDOG` to bound the number of blocks per lane invocation.

- [Muse Glimmer 1.5 30B](inference/models/muse.py) uses `muse_glimmer` for text inference. Of its 52 layers, 39 reuse a circular window of 2,048 positions and 13 retain full history. Full attention introduces a quadratic time cost. The tested snapshot sets `text_config.max_position_embeddings` to 1,048,576. At that limit the plan requires 28,109,194,500 bytes of working RAM plus weights, fixed tables and runner overhead.
- The [recurrent adapter](inference/models/rnn.py) uses `xos_rnn` to test a different language model. Set `hidden_size` H, `vocab_size` V and `max_position_embeddings`. Both `embedding.weight` and `lm_head.weight` are V by H. The recurrent matrix `recurrent.weight` is H by H. At each step multiply the previous state (initially zero) by the recurrent matrix, add the embedding and apply ReLU. [Tests](../tests/test_inference_models.py) create temporary three-symbol weights.

To add a model, return a [Model](inference/model.py) from `configure`, implement `Graph.position` and `Graph.project`, then [register the adapter](inference/models/__init__.py). Per-layer banks keep each cache address within the signed 32-bit range. The runner reserves virtual memory up to the model capacity. Model RAM figures exclude weights, constant tables and tokenizer scratch space.

### Checks

The first command checks input length and weights without generation. The development wrappers `run` and `text` select the context limit from `--context-length`, `XOS_CONTEXT_LENGTH`, the legacy `MUSE_CONTEXT_LENGTH` for Muse, then model capacity. The second command compares the installed image with the local tokenizer. The third uses a small payload to test history wrap and feedback. The final two commands need no model files. Lean 4.28.0 and Z3 cover prompt preservation, output count, cache separation, address calculation and the accumulation loop. The proofs exclude the full runner and end-to-end numerical accuracy.

```sh
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.text "$SNAPSHOT" --file prompt.txt --context-length 65536 --plan 32000
uv run --with tokenizers==0.23.3 python -B -m tools.host.inference.check_text "$SNAPSHOT" "$image" --prompt prompt.txt
uv run python -B -m tools.host.inference.longcheck "$image/cpu" --shape 5001 5000
uv run --with unicorn==2.1.4 python -B -m unittest discover -s tests -p 'test_inference*.py' -v
sh formal/inference/check.sh
```

## Reproduce the checks

Use Lean 4.28.0, uv, Python 3.10 or later, C and C++ compilers, Clang with AArch64 and RV32I support, LLD, GNU Arm64 binutils, QEMU for Arm64 and its UEFI firmware. Set `XOS_EDK2` to the path of `QEMU_EFI.fd`.

```sh
sh formal/executor/check.sh --negative
sh tools/check.sh
sh samples/check.sh
```

1. Verify the [execution loops](../formal/executor/README.en.md) and check that mutations are detected.
2. Run the standard tests, including both CPU adapters, QEMU, xang and inference. These first two steps work without `samples/`.
3. Run the optional game, panel and calculator tests, including Z3 verification of calculator input, arithmetic and display.

The development repository uses manual dispatch only. The distribution repository also runs checks on pull requests targeting main and pushes to main. From a checkout of the target repository, set `branch` to the remote branch name. Run `gh workflow run core.yml --ref "$branch"` for checks 1 and 2 or `gh workflow run apps.yml --ref "$branch"` for check 3.

The [shell checks](#shell-tests) also use Docker. These tests do not flash any boards.

## Board builds

Run `uv run python -B -m unittest tests.test_inference_image -v` to check [DGX Spark](../adapters/boards/spark/README.md#起動と検査) without model weights. On Arm64 with KVM access, the test runs the standard boot check and synthetic inference with one and four virtual CPUs.

[QEMU virt](qemu/README.en.md) boots the ELF built by `sh tools/build-virt.sh xos.elf`. The [UNO Q](../adapters/boards/uno-q/README.md) build uses `sh tools/build-efi.sh xos.efi`. Both check subtraction and branching without loading an app.

Activate ESP-IDF 5.4.4 for ESP32-P4. The second build adds three games and requires the Tab5 BSP and LVGL. Run from the repository root.

```sh
(
  cd adapters/boards/tab5
  uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
    -G "Unix Makefiles" -B build-normal -D SDKCONFIG="$PWD/build-normal.config" build
  uv run --python "$IDF_PYTHON_ENV_PATH/bin/python" python "$IDF_PATH/tools/idf.py" \
    -G "Unix Makefiles" -B build-arcade -D SDKCONFIG="$PWD/build-arcade.config" -D XOS_ARCADE=ON build
)
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -m tools.tab5_elf --boot adapters/boards/tab5/build-normal/xos_tab5.elf
uv run --with unicorn==2.1.4 --with pyelftools==0.33 python -m tools.tab5_elf adapters/boards/tab5/build-arcade/xos_tab5.elf
```

The [Tab5 panel image](#tab5-panel-image) is a separate sample with an optional calculator.
