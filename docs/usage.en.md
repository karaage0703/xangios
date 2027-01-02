# Try xangiOS

[日本語](usage.md) · [Design](design.en.md) · [Start the development shell](../tools/README.en.md#start-the-shell)

On Mac, Windows or Linux, follow the [Quick Start](quick-start.en.md) and run `node start.mjs` to start without AI. With no arguments, neither edition connects to AI, sends drafts or allows model switching. The calculator, tic-tac-toe, `/source` and IME still work. With AI enabled, you can [build a mini game](#build-a-mini-game-without-docker) and customize the screen in the portable edition.

In a wide window, chat and type on the left and use apps on the right. The portable and Docker editions both open the calculator and game launcher on the right. Choose the calculator, Lights, tic-tac-toe or High-Low. Enter `/panel` to return to the launcher. A manual build without samples lists your own apps. Enter a command such as `/app 1` to open one.

Enter `/source` or `/source os/user.xang` to read source. Scroll the right pane for longer files, then select 戻る to return to the app or launcher.

Narrowing the window keeps your conversation and game in a single portrait view. If you see アプリに戻る at the top right of the chat, select it to resume the app.

[Play Factory](#play-xangios-factory) · [Talk to the AI](#talk-to-the-ai) · [Build a mini game](#build-a-mini-game-without-docker) · [Edit the shell with Docker](#edit-the-shell-with-docker)

## Open an external mini app

The portable shell can open a local `.xang` file from another repository. This example checks and then starts the included harbor app.

```sh
node start.mjs --check --app samples/apps/harbor.xang
node start.mjs --app samples/apps/harbor.xang
```

Substitute the path on your machine. With `--check`, the launcher assembles the app, boots it, draws the first frame and exits. A normal launch runs the same checks. Add `--no-open` to print the URL and open the browser yourself.

- For a standalone `.xang`, supply one ASCII source up to 16 KiB. The launcher reads it once at startup. Restart the server to pick up changes.
- Built-in AI chat stays off for .xang and .xapp files. You cannot specify a provider. The shell leaves the file untouched and does not run scripts from its directory.
- After selecting 戻る, enter `/app` in the same tab to resume. Reloading or opening a new tab starts a fresh instance.

Tap the harbor scene to pause it and tap again to resume. The [harbor example](../samples/apps/harbor.xang) uses 4096 cells and 83 sprites. These settings work in both shell editions.

- Add `# @memory 4096` to request 4096 private cells. The default is 2048 and the maximum is 65536. The shell budgets transfers and copied words independently of RAM size. Startup gets 16 times the normal instruction budget. Each event allows up to 20000 transfers and 40960000 copied words. Diagnostics include the phase and the applicable limit.
- Declare a sprite with `# @sprite 1 FFCC00 003344`, followed by rows such as `# |.12.|` of equal width, up to 16 × 16. A dot is transparent. Digits 1 through 9 and letters A through F select colors in order. Use IDs 1 through 64.
- Store the sprite count (0 to 256) in cell 27 and groups of four values starting at cell 640 (x, y, ID, integer scale from 1 to 8). Sprites appear in list order above the rectangles and clip to 320 × 320. Without a sprite declaration, these cells are available for other uses.
- With `# @tilemap 2048 17 17 18 88`, put 17 × 17 sprite IDs in row order from cell 2048. Reserve enough memory with `@memory`. The map starts at cell 1664 or higher. Tiles scale to 18 pixels per side (allowed range 4–64). ID 0 is transparent. The optional last argument selects two cells for the viewport origin in pixels. It defaults to (0, 0). Only visible tiles are checked and drawn, between the background and rectangles. Tiles use no sprite list slots.

## Play xangiOS Factory

[Download the HTML file](https://github.com/karaage0703/xangios-factory/releases/download/v0.1.0/xangios-factory-v0.1.0.html) and open it in your browser. The player is included, so you can play offline. Build a factory on the island and make your first serving of zangi (fried chicken).

Look for the island on the left and four buildings on the right.

![The starting island and the four building choices marked with plus signs](images/factory-start.png)

1. Select each **＋** on the right, choose an empty plot and press **ここに決定** (build here). Build the chicken farm, flour mill, oil press and fryer in any order.
2. Press **＋ つなぐ** (connect) for chicken, flour and oil. All three lines to the fryer should turn green.
3. Select **ザンギを作る**, leave the quantity at 1 and press **ザンギを揚げる**. Wait for **在庫1** (one in stock). Press **出荷** to sell it for four coins.

**Save manually** with **保存** before closing the tab. To continue, open the same file in the same browser at the same address, hold **読込** for at least 0.6 seconds and release. See the [app development guide](app-development.en.md) to explore how Factory works.

### Run Factory in the shell

Use a copy of xangiOS that includes `tools/host/player/build.mjs` and supports XAZ4. Stop any running shell with `Ctrl+C`.

**Already have a compatible `factory.bin`?** Put it next to `start.mjs`, run `node start.mjs --app factory.bin` and skip to the **▶ xangiOS Factory** button. To build from source, follow these steps.

1. Open [xangiOS Factory](https://github.com/karaage0703/xangios-factory), select **Code → Download ZIP** and extract the archive. Rename the folder containing `player.json` to **xangios-factory** and place it next to the xangiOS folder.
2. Open a terminal in the xangiOS folder containing `start.mjs`.

Use Node.js 22.16 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Noto Sans CJK Bold. If the font is outside the [default location](../tools/host/player/README.en.md#make-a-project), set `XANG_FONT` to its absolute file path.

Run the following commands in order. Skip the first line if `dist` already exists.

```sh
mkdir ../xangios-factory/dist
node tools/host/player/build.mjs ../xangios-factory ../xangios-factory/dist/factory.bin
node start.mjs --app ../xangios-factory/dist/factory.bin
```

For later launches with the same file, run just the last line. Leave the terminal open. If the browser stays closed, open the URL printed after `Open`.

In the shell, click **▶ xangiOS Factory** or enter `/app` to open the island.

## Open the same app on different devices

For apps like Factory, see the [app development guide](app-development.en.md) to build a single binary from multiple programs and assets.

Use the same `.bin` on any target with the current player. Run `node tools/host/player/preview.mjs --player player.html` once to create a reusable [browser player](../tools/player/README.en.md). Open `player.html` and choose **追加・更新** or follow the loading instructions for the embedded device. The app specifies its orientation. Saves stay on the device.

Run `node start.mjs --apps ../my-apps` to choose from a folder using **アプリ一覧**. Transfer the folder to Tab5 over USB or use `/apps` on microSD for larger libraries. See [installing and updating apps](../tools/host/player/README.en.md#manage-multiple-apps).

Run `node start.mjs muse --app demo.bin` to open the AI shell with a mounted app. Use your usual shell model or omit `muse` to play manually. Enter `/apps` for the app name and `/app` or `/app demo` to launch. **← シェル** or Esc suspends the app. Use `/app` in the same tab to resume.

Use `/app demo Place a square` to prefill a goal and **AI への指示** to [hand control to the shell model](../tools/host/player/README.en.md#model-control). Touch the canvas to regain control. The same handoff works on a [USB device with shell support](../tools/host/player/README.en.md#hand-over-control-over-usb). Binary apps do not support `--agent`.

## Control and edit a running app

The portable `--agent` option lets a local AI controller or test program drive a single app over standard input and output. Each message is one JSON line. The launcher makes no model requests. The browser only shows the live screen. Try it by hand with the [island depot](../samples/apps/island.xang).

```sh
node start.mjs --app samples/apps/island.xang --agent
```

The first response includes a watch URL, `sequence` 1 and `state.observe` holding stock and total shipments, initially `[0,0]`. Enter these lines in order, waiting for each reply.

```jsonl
{"action":"act","sequence":1,"values":[1]}
{"action":"source"}
{"action":"edit","sequence":2,"before":":make\nset r1 1+r1","after":":make\nset r1 3+r1"}
{"action":"act","sequence":3,"values":[1]}
{"action":"act","sequence":4,"values":[2]}
{"action":"undo","sequence":5}
{"action":"close","sequence":6}
```

The first action makes one crate. Change the output per action to three, keeping that first crate in stock. The next action brings the total to four. Shipping yields `[0,4]`. Undo restores both code and memory to the point before the edit, including stock `[1,0]`. It also undoes subsequent actions. Only one checkpoint is kept.

- With `--agent`, a controller can read, replace and restore source code via `source`, `edit` and `undo` on standard input. Use a trusted controller. Rewritten code can also change which data the app exposes. The file stays untouched. Edits disappear on exit.
- `{"action":"state"}` returns the latest sequence and state. Reads (`state` and `source`) leave the sequence unchanged. Mutations require the latest number. Stale numbers, invalid commands, execution failures and rejected edits leave the sequence and state intact.
- `act` takes exactly `state.actionWords` signed 32-bit integers. When `state.ticking` is true, send e.g. `{"action":"tick","sequence":1}` to advance one timer step. Watching or waiting never runs the timer. Each request can use up to 65536 bytes before the newline. EOF also closes the session.
- Declare `# @observe 80 2` to publish cells 80 and 81 and `# @action 84 1` for one input at cell 84 during event 3. The shell clears that input after the event. Each range must fit entirely in cells 32–39, 65–255 or 1664 and above. Observations can span up to 4096 cells including tiles. Actions can span up to 32 cells and cannot overlap observations, tiles or camera cells.
- `edit` replaces a unique literal match and normally preserves live state. Changing the optional `# @state` version, memory size, tile or camera layout, sprite list usage or communication ranges starts the new code with its initial state. The response then reports `state.restarted` as `true`. In either case, `undo` restores the code and state from just before the edit.

## Run a multi-module app

In the portable shell an `.xapp` file lists an entry point, other modules and the data capacity. The [warehouse example](../samples/apps/warehouse/warehouse.xapp) splits input, inventory and display across three files. Select one of 262144 warehouses with the arrows. Tap plus to receive a crate or minus to remove one. The score shows the warehouse number. Left from warehouse 0 wraps to the last one. Stock survives navigation within a tab and resets on reload.

```sh
node start.mjs --check --app samples/apps/warehouse/warehouse.xapp
node start.mjs --app samples/apps/warehouse/warehouse.xapp
```

Normal startup snapshots the sources and any initial data into a private temporary directory. Each module is assembled on first use. Add `--check` to assemble every module and test startup before exiting. Allow disk space for the initial data file if supplied. The sample starts with empty pages and requires no large file.

### Edit just the inventory module

```sh
node start.mjs --app samples/apps/warehouse/warehouse.xapp --agent
```

Send each line separately. Receive one crate in the last warehouse, then change the quantity per delivery to four.

```jsonl
{"action":"modules"}
{"action":"act","sequence":1,"values":[1,262143]}
{"action":"source","module":1}
{"action":"edit","module":1,"sequence":2,"before":"set r2 1+r2","after":"set r2 4+r2"}
{"action":"act","sequence":3,"values":[1,262143]}
{"action":"undo","sequence":4}
{"action":"act","sequence":5,"values":[1,262143]}
{"action":"close","sequence":6}
```

`state.observe` holds the warehouse number and stock. Stock increases to five. Undo restores one crate, and the next delivery brings stock to two. Use the index returned by `modules` as the `module` field. Omitting it selects entry 0. The module order and data capacity are fixed for the session.

### Package format

The JSON manifest has `version` 1, an `entry` filename, an optional ordered `modules` array, a `pages` count (default 0, maximum 262144) and an optional `data` filename. Use simple ASCII filenames in the same directory, without links. The entry and modules are up to 1024 ASCII `.xang` files in total, each at most 16 KiB. Put all layout declarations in the entry. The `.xdata` file holds signed little-endian 32-bit words, zero-filled up to the declared capacity.

The entry runs first on every event. Modules share RAM. Each starts with fresh registers and cells 576 through 579 cleared. Before `ok`, put the next module number in 576 (0 ends the event). Cell 577 selects a page operation (0 none, 1 read, 2 write). Set 578 to the zero-based page number and 579 to the first of 1024 working cells at or above 1664. The transfer runs before the next module. Up to 32 modules including the entry share one event budget. An error discards the event's writes to RAM and pages. A tab can change up to 16384 distinct pages. Edits and writes stay local to the session.

## Talk to the AI

Append `codex`, `claude` or `muse.ai` to the launch command for either edition. For example, after [setting up muse.ai](#try-muse-on-the-free-plan), run `node start.mjs muse.ai` for the portable edition.

Tap the model name or press `F4` to cycle through Codex, local Muse, Claude Code and muse.ai. In either edition, try “画面クロにして” to turn the background black. Use `/undo` to restore it.

Codex, Claude Code and muse.ai start in AI変換 mode, which sends drafts and uncommitted IME text to the cloud. Submitted requests include recent history. Edits can include source code and boot results. The Docker edition sends one complete source file. On muse.ai these stay in separate chats by purpose. Select IME before typing to stop draft submissions. See the [startup guide](../tools/README.en.md#start-the-shell) for setup.

[Send your first message](quick-start.en.md#send-your-first-message)

With the sample dictionary from the startup guide, type `dentaku` in かな mode. Select 変換 and then 確定 to enter 電卓 (calculator). The arrow keys `←` and `→` move the cursor while typing and select clauses during conversion. `Backspace` deletes to the left and `Delete` to the right.

Codex and Claude Code can suggest opening phrases in an empty field. With muse.ai, the shell waits until you start typing.

### Try Muse on the free plan

[muse.ai](https://muse.ai/) offers [free access with a usage limit](https://www.meta.com/help/subscriptions/1021145227643680/). You can use it without Codex or Claude Code. The shell lists this cloud service separately from the local Muse model.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run `uv tool install muse-cli`.
2. **The third-party muse-cli saves browser login data on your computer.** Only if you trust it, sign in to your own muse.ai account in Firefox and follow the [muse-cli login instructions](https://github.com/nikships/muse-cli#log-in-once). Keep credentials out of AI prompts.
3. Run `node start.mjs muse.ai --check`. When it prints `CLI login OK`, start the shell with the following command.

```sh
node start.mjs muse.ai
```

Look for **muse.ai** above the input field. In **AI変換** mode, pausing for about a second while typing requests suggestions. Completions can use your free allowance. Sent drafts and conversation history stay in chats on muse.ai. Select **IME** before typing to keep drafts local.

[Send your first message](quick-start.en.md#send-your-first-message)

### If apps work but AI chat fails

Check the model name above the input field. Stop the shell with `Ctrl+C` and run the matching check in the same terminal.

- For Codex, run `node start.mjs codex --check`.
- For Claude Code, run `node start.mjs claude --check`.
- For muse.ai, run `node start.mjs muse.ai --check`.

`CLI login OK` confirms that the shell can see your CLI login. For Codex, also look for `Codex exec options OK`. This means the CLI accepts the options used for editing. The check sends no chat message.

Restart with the [command for your service](quick-start.en.md#talk-to-the-ai-in-the-shell), open the new URL and try sending “Hello”. To test editing separately in Codex, send `/rewrite Make the background black`. Use `/undo` to restore it. If the options check fails, update xangiOS and run `codex --version` and `node start.mjs codex --check` in the same terminal.

If the muse.ai check fails, run `uv tool dir` and `uv tool list` in the same terminal. Look for `muse-cli` in the list and review the [muse-cli setup](../tools/README.en.md#start-the-shell).

If Codex or Claude Code is missing, check that `codex --version` or `claude --version` works in that terminal. For Codex, run `codex login` and sign in with ChatGPT. For Claude Code, run `claude` and sign in. Keep keys and credential files private when sharing diagnostic results.

## Tab5 keyboard

The [USB test build](../tools/README.en.md#try-the-development-shell-on-tab5) shows the draft and suggestions on the left and the conversation on the right. Press `Ctrl+S` to swap the panes locally. Rebooting restores the default layout. When `TAB5 KEYBOARD` appears, type `konn` in AI conversion and kana mode. Wait for suggestions, use `Tab` to select one and `Enter` to insert it. Press `Enter` again to send. Use `Ctrl+J` to switch between AI conversion and IME and `Ctrl+L` for kana or Latin input.

Tap かな to select 英数 (Latin input). Hold `Sym` and press the `*` key just below `8` to type `/`. See the blue symbol at the top right of the [key label](https://docs.m5stack.com/en/tab5/Tab5_Keyboard). Type `/factory` and press `Enter` to restore the default shell.

With an empty draft, use `Ctrl+D` for a Japanese request to change the interface to DOS style or `Ctrl+U` for `/undo`. Review the draft and press `Enter` to send. Edits apply to the development shell. The board firmware and key mappings stay unchanged.

## Change the interface you are using

With AI enabled, try the following in either edition.

> Give this screen a DOS-style interface.

When the new version boots, use its input box to change how the shell responds to a phrase.

```text
/rewrite Reply with 「SUBLEQ」 when I type 「合言葉」
```

Enter `合言葉` to check the reply. If the new version fails its boot checks, the previous version stays active.

| Command | Result |
|---|---|
| `/version` | Show the revision history |
| `/undo` | Return to the previous revision |
| `/factory` | Restore the default version of this build |

The portable edition lets you change appearance, fixed replies and one mini app with taps and a timer. Enter `/app` to reopen it. If you replace the app, use `/undo` to recover the previous one. Each AI provider has its own revisions. Reloading the same URL keeps the revision and resets chat and game progress. Stopping the server clears all portable edits.

Use the [Docker edition](#edit-the-shell-with-docker) to edit shell code such as `os/user.xang`. Each edit replaces one existing xang file. Ask “Set the self-edit retry limit to six attempts” and use `/source os/a_control.xang` to check that `set r1 5` became `set r1 6`. The next edit uses the new limit.

In the Docker edition, asking for a DOS-style interface changes the default palette to white and gray text on black. The shell keeps a custom palette if you have already chosen one.

The Docker edition holds up to eight mini apps. Ask it to “make a counter with two buttons to add and subtract.” The app opens above the keyboard or on the right in a wide window. Ask for a new app to add another one, or refer to “this app” to change the one on screen.

Enter `/apps` to list the apps, `/app 1` or `/app 2` to switch, and `/app` to reopen the last one. Scores and timer values survive switching. Only the visible app receives timer events. Reloading, editing or using `/undo` starts the apps again from the source in that revision with fresh state.

If typing or editing stops working, open `/?factory=1` in the same browser. If your URL specifies a model, append `&factory=1` to it, for example `/?model=muse&search=off&factory=1`. The browser boots the initial version for that model without calling AI or using the modified input handler. Saved revisions retain their original files, so this also lets you try a fresh build.

## Build a mini game without Docker

Start the portable edition with `node start.mjs codex`, `node start.mjs claude` or `node start.mjs muse.ai`. In the shell, ask the AI to make a game where you tap falling stars to score points.

The game opens after it passes the boot checks. Click a star to score a point, then try “Make the stars fall half as fast.” If the AI only replies in chat, prefix your request with `/rewrite ` to ask the editor directly.

![Game request on the left and one point scored on the right](images/desktop-app.png)

The screenshot uses a scripted reply containing the [Star Catch example](../samples/apps/star.xang). Generated games can look and play differently.

- Select 戻る to close the game and enter `/app` to resume it. Use `/source os/app.xang` to see the start of the code.
- Use `/undo` for the previous version or `/factory` to start over. **Stopping the server clears your edits.**
- Portable edits cover appearance, fixed replies and one mini app. The editor sends the relevant settings and source to your chosen AI.

## Edit the shell with Docker

Use the Docker edition to change input handling or the code of the shell itself.

On Linux, start Docker Engine or Docker Desktop. On Mac and Windows, start Docker Desktop. On Windows, use a WSL shell with Docker integration and install Node.js 22 or later inside WSL. Check that `docker info` succeeds in your terminal, then run this command from the repository root.

```sh
sh tools/host/shell/quick-start.sh
```

This starts the shell without AI. For self-editing, append `codex`, `claude` or `muse.ai` to select a signed-in CLI. If using WSL, sign in inside WSL.

Docker downloads the build environment on first use. Open the full URL printed after `Open`. If you specify an AI provider, the shell starts in AI変換 mode. Select IME before typing to keep drafts local.

With AI enabled, send “Give this screen a DOS look.” After the change, use `/undo` to restore the previous version. Press `Ctrl+C` to quit.

[Portable and Docker architecture](../tools/README.en.md#development-shell-architecture) · [Startup and troubleshooting](../tools/README.en.md#start-the-portable-shell)

## Try the calculator and tic-tac-toe

In the **sample build**, enter `/panel` to see [the calculator and three games](../samples/README.en.md). You can also open them directly.

- **Tic-tac-toe** — Enter `/lines`, then play `/move 1`, `/move 4`, `/move 2`, `/move 5` and `/move 3`. X fills the top row and wins. Use `/home` to return home.
- **Calculator** — Enter `/calc 80-12+3` to compute 71 locally. With AI enabled, ask “Use the calculator to subtract 12 from 80 and add 3” to have the AI interpret the request and use the calculator.

## Look inside the computer

With 71 still on the display, enter `/monitor`. The running binary is `calc.bin`. The **`05:71`** entry in the monitor shows that RAM cell 5 holds the number on the calculator display.

<p>
  <img src="images/calculator.png" width="240" alt="The calculator displays 71 after evaluating 80−12+3">
  <img src="images/monitor.png" width="240" alt="The monitor shows all 24 RAM cells for calc.bin, with 71 in cell 5 and 2 in cell 8">
</p>

`08:2` means the calculator is displaying a result. [Cell meanings](subleq-os.en.md#running-the-calculator) depend on the app. The monitor is unavailable on the home screen.

Even in the standard build, you can read the shell’s input handler with `/source os/user.xang`. If you tried the `合言葉` edit, compare the source before and after `/undo`.
