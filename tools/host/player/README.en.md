# Build an xang app once for distribution

[日本語](README.md) · [App development](../../../docs/app-development.en.md) · [Common player and porting guide](../../player/README.en.md)

Distribute the resulting `.bin` unchanged to devices supporting its format. This guide covers building an app and trying it in a browser. Open the app from the AI shell or play offline.

The builder writes an XAZ4 `.bin` for every app, up to 1 GiB expanded. Use an updated browser player or the [Tab5 player](../../tab5/player/README.md). HTML embedding is limited to 128 MiB compressed. For larger files, use the file picker in HTML built with `--player`.

## Make a project

Use Node.js 22.16 or later and uv. The build uses Pillow and the first face in `/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc`. Set `XANG_FONT` to use a different path. Copy the [short xang example](README.md#アプリを作る) into `../demo/demo.xang`. The project also needs these files.

- In `player.json` put `{"title":"Demo","bundle":"demo.xapp","width":1280,"height":720}`. Swap width and height for portrait.
- In `demo.xapp` put `{"version":1,"entry":"demo.xang"}`. List extra modules in `modules` to assign IDs starting at 1. Use 16,384 cells and the display list. Shell sprites, tiles and data pages are unsupported.
- Put `{}` in both `assets/ja.json` and `assets/art/index.json` for this example. Text and image IDs share the range 11–1009. For example, use `{"11":"Count ①"}` for text and `{"12":["icon.png",8,8]}` for a PNG with a pivot at (8,8). Keep images next to index.json. The build converts glyphs to images and treats alpha below 112 as transparent. Other pixels are opaque.

Run these commands at the xangiOS root.

```sh
node tools/host/player/build.mjs ../demo demo.bin
node start.mjs --app demo.bin --check
node start.mjs --app demo.bin
node tools/host/player/preview.mjs demo.bin demo.html
node --test tests/player.mjs
```

## Manage multiple apps

Collect XAZ4 files in a folder on the PC. To replace the internal library on [Tab5](../../tab5/player/README.md), set `IDF_PATH` to ESP-IDF 5.4.4, install a host C compiler (`cc`) and run `node tools/host/player/library.mjs usb ../my-apps PORT --replace` with the board’s serial port. **Apps missing from the folder disappear from the internal list.** Saves stay in NVS. For libraries that exceed 13 MiB use `/apps` on a FAT32 microSD card.

```sh
node tools/host/player/library.mjs install ../my-apps demo.bin
node tools/host/player/library.mjs install ../my-apps other.bin game
node tools/host/player/library.mjs list ../my-apps
node start.mjs --apps ../my-apps
```

- Choose **アプリ一覧** and press a name, or enter `/app game`. Use `/apps` or `/app` to refresh and `/apps 2` for the next 20 names. With `--apps`, `--check` checks the directory. The shell validates the selected file at launch.
- Run `node tools/host/player/library.mjs update ../my-apps new.bin game` to update or `node tools/host/player/library.mjs remove ../my-apps game` to remove. Installs and updates check boot and the first draw before renaming a temporary file. After a forced exit, remove an empty `.library.lock` directory only after all writers have stopped.
- Use one to 32 ASCII letters, digits, hyphens or underscores, starting with a letter or digit, followed by `.bin`. Avoid reserved names. The shell ignores links and ambiguous case-insensitive names.
- Each tab keeps one running version independent of changes on disk. Press **← シェル** or Esc to return. Choosing the same name and contents resumes play. Save before switching or opening an update.

## Open an app

- Run `node tools/host/player/preview.mjs --player player.html` once. In the browser use **追加・更新** to store or replace a file by name in IndexedDB. Storage is subject to browser settings, origin and quota. Use **保存せず開く** for a single session or **一覧に戻る** to switch.
- The generated `demo.html` opens the bundled app directly.
- `node start.mjs --app demo.bin` opens a manual session. Enter `/app`. The default server listens at http://127.0.0.1:49170. Set `XOS_PLAYER_PORT` to change it. This mode embeds up to 128 MiB of compressed data in HTML. `--apps` serves the selected binary directly.

Saves use localStorage in browsers and NVS on Tab5. They stay on each device and use the file CRC32. Changing the contents normally starts a separate save. Removing an app leaves its saves in place.

## Inputs and outputs

The top left is (0,0). RAM[24] holds boot (0), tap (1), timer (2), drag (4), hold (5) storage result (6) or control handoff (7). RAM[25..26] holds the endpoint and RAM[584..585] the drag origin. Displacement of at least 12 pixels on either axis takes priority over a hold of at least 600 ms. RAM[30] enables the nominal 100 ms timer. RAM[576] selects the next module, with zero ending dispatch. Each dispatch allows 32 modules, 20,000 transfers and 5 million instructions, or 80 million on boot.

RAM[28] sets the background. Draw RAM[27] records, up to 512, starting at RAM[8192]. Pad each row to eight cells. Colors use 0xRRGGBB. The player skips unchanged frames.

```text
0
1 left top width height color
2 x y imageID percent
3 centerX centerY textID value1 value2 value3 color
4 fromX fromY toX toY thickness color
```

Scale images from 1 to 400 percent. Text replaces ①②③ with nonnegative values and omits negative ones. Change RAM[596] to play a tone with frequency and duration in RAM[594..595] and volume in RAM[588] (0–100). Request a save or load by setting RAM[586] to 1 or 2. On event 6, RAM[587] is the request number for success or −1 for failure. Snapshots are keyed by the file CRC32 in browser localStorage or Tab5 NVS. They do not sync.

## Sampled effects

Place up to 32 mono PCM WAV files in `assets/sounds/` and add `"sounds":["pop.wav","cash.wav"]` to `player.json`. Use 16 kHz signed 16-bit PCM up to three seconds per clip. Use letters, digits, hyphens or underscores followed by `.wav`. This example plays the second file at volume 40.

```text
store 588 40
store 594 -2
store 595 0
load r0 596
store 596 1+r0
```

Negative selectors use the duration of the clip. The browser and Tab5 mix up to four clips and stop playback at volume zero. Tap once to unlock browser audio. Packages with clips require an SFX1-capable player.

## Model control

Run `node start.mjs muse --app demo.bin` for local Muse or use your usual shell argument (`codex`, `claude` or `muse.ai`) and credentials. Omit it to keep AI off. Change models in the shell by pressing the model name or F4 in the browser.

- `/apps` lists the mounted binary. Use `node start.mjs muse --apps ../my-apps` for a folder. `/panel` opens the built-in samples.
- Use `/app`, `/app demo` (the filename stem) or the launcher button. `/app demo Put a red square in the center` prefills the goal. You start in control.
- Review the goal and instructions under **AI への指示** and press **操作を任せる** or use a handoff button in the app. Touch the canvas to regain control even during inference.
- **← シェル** or Esc suspends the app and stops AI control. Enter `/app` in the same tab to resume. Save inside the app before reloading.

The selected shell model receives a text description of the app display, including labels, shapes and image positions. Codex also receives a PNG of the app canvas rendered on the host. The prompt includes the goal, instructions, published state and recent actions. It omits the shell transcript. Shell AI conversion also sends drafts as you type. Select IME to keep drafts local and check the service and costs before use. The app receives validated `tap`, `drag` and `hold` through its input path. `wait` pauses and `done` gives control back.

For offline testing, use **手動で一手ずつ試す** to copy state, paste an action such as `tap 100 200` and press **一手実行**.

The optional `player.json` fields `help`, `prompt` and `guide` provide the user guide, initial prompt and model instructions. Publish ranges using `observe` as an array of [start, length] pairs. For controls, supply `controls.start`, `count` (up to 128), three base addresses in `values` and a status label address in `status`. Each row contains center X and Y, half width and height, text ID, action, argument and style. For a map, set `map.count` to the address containing the row count and `map.columns` to column base addresses. Rows start at 1.

## Hand over control over USB

Install the apps on a [USB shell build of Tab5](../../tab5/player/README.md#usb-で操作を渡す) and connect it to the host. Close serial monitors and substitute the actual port. Direct input works without a model or a host copy of the app.

```sh
uv run tools/host/tab5_shell.py --serial /dev/cu.usbmodem101
```

Enter commands in that terminal or send one line at a time over stdin. Coordinates start at the top left of the app display.

```text
app Touch
tap 100 200
hold 150 300
drag 100 200 450 300
shell
```

- `app NAME` opens `NAME.bin` from internal storage first, then microSD. You can also open an app under **Apps** on Tab5. Give the start point of a drag first, then its end point. Use `shell` to pause and return to the shell. Save before switching apps or launching the same app again.
- For AI control, keep the same apps on the host and run `node start.mjs codex --apps ../my-apps --no-open` in another terminal. Start the serial command above with `--port 49170`. Open an app and enter `ai Move the red square to the center` or simply `ai`. Type `stop`, give direct input, touch the display or disconnect USB to take back control.
- The host matches the name and CRC32, then reconstructs the display from its local artwork and the device display list. A single app specified with `--app` matches by CRC32. A mismatch still allows direct input.
- For a handoff button in the app, enable `"handoff":true` in `player.json` and use [cell 590 and event 7](../../player/README.en.md). Pressing that button on the device or from the host sends all app RAM to the host, which shares the display and published fields with the model.

If the AI shell runs on a different computer, use `ssh -N -L 49170:127.0.0.1:49170 trusted-host` and run the same commands on the USB computer. Add `--version-file ./tab5.revision` to remember the shell revision. With `--stdio`, standard input and output carry USB traffic exclusively.

Use trusted devices and hosts only. Release the port with Ctrl+C before flashing.

## Compare devices

Write one input per LF-terminated line. Use `1 x y`, `2 0 0`, `4 endX endY startX startY` or `5 x y`. Use `# ticks 30` for 30 timer events and `# expect 100 7` to check cell 100 after the preceding input.

```sh
node tools/host/player/replay.mjs demo.bin acts.txt --strip replay.txt
node tools/host/player/replay.mjs demo.bin acts.txt --verify serial.log build/xang_tab5.bin
```

Use `--summary` for the final values to compare across platforms. The inputs written by `--strip` can be used on any target.

For the Tab5 example, build with `-DXANG_REPLAY=/absolute/path/to/replay.txt` and capture a full serial log before verification. Replay uses temporary storage. The verifier checks the embedded image and inputs byte for byte, then compares RAM and RGB565 frame checksums at boot, every gesture and timer events 1, 2 and 10. Clear both XANG_IMAGE and XANG_REPLAY for manual use.
