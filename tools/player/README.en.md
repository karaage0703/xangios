# Open the same xang app on different platforms

[日本語](README.md) · [Build an app](../host/player/README.en.md) · [Binary format](../../docs/subleq-os.en.md#development-player-image)

The goal is to open one unchanged `.bin` on every platform that implements the xangiOS player interface. The file carries the instructions, images, glyphs and logical screen dimensions. Each new platform provides an executor and device I/O once. App authors can distribute the same bytes without rebuilding for each device.

## Try an app

- **In a browser** open `player.html`. Use **追加・更新** to register apps or **保存せず開く** to play once. Save in the app before using **一覧に戻る** to switch.
- **On a PC** run `node start.mjs --apps ../my-apps` to [pick from a folder](../host/player/README.en.md#manage-multiple-apps).
- **To distribute a player** run `node tools/host/player/preview.mjs --player player.html` once at the repository root. This HTML file contains the runtime and no app. You can distribute it separately from any app. The browser needs WebAssembly and DecompressionStream.
- **For a new device** connect the common runtime to the platform as described below. The [Tab5 adapter](../tab5/player/README.md) is one example. Install the files on internal storage over USB or select them from `/apps` on microSD.

## What stays the same

| App | Platform |
|---|---|
| Instructions, initial state and meaning of actions | SUBLEQ execution and memory allocation |
| Logical dimensions, coordinates, layers, images and glyphs | Scaling, rotation and margins on the physical display |
| Responses to taps, holds and drags | Mapping input devices into logical coordinates |
| Timer, sound and storage requests | Clock, audio output, local storage and failure reporting |

Given the same app, initial state and ordered inputs, compare logical frames and RAM. Wall-clock speed, physical colors and volume can vary. Save slots are local. Model access is optional.

The builder writes XAZ4 for every app. The player supports 1280×720 or 720×1280 logical pixels, 16,384 cells and an expanded archive of up to 1 GiB. The [Tab5 player](../tab5/player/README.md) reads pages on demand. Browsers keep the full expansion in JavaScript and copy one XSQT module at a time to WebAssembly.

The player accepts only XAZ4. Rebuild older apps from source. Saves are keyed by the CRC of the entire file, so saves from older formats do not carry over.

## Port the player

Follow the [I/O and display rules](../host/player/README.en.md#inputs-and-outputs) and the [archive layout](../../docs/subleq-os.en.md#development-player-image). Both the [WebAssembly runtime](wasm/runtime.mjs) and the [native interface](native/runner.h) are independent of individual apps.

1. Validate the header, dimensions and lengths, inflate the payload and use the target's SUBLEQ executor for the same XSQT modules. In the WebAssembly implementation, call `openPackage`.
2. With the [native loader](native/pages.h), reject zero from `package_workspace`. Allocate that many bytes and separate app RAM. Pass a `package_t` with the byte length and either an open file or a memory pointer, the workspace, its capacity and a zlib inflater to `load_package`. Keep the file immutable and all buffers alive while playing. This implementation assumes little-endian words, four-byte alignment and one active app. Provide `runner_error`, `play_sound` and `snapshot` callbacks.
3. Send boot once. Apply the inverse of the display transform to input coordinates. For instance, the center (320,180) of a 640×360 viewport maps to (640,360) in a 1280×720 app. Undo rotation as well. This keeps button positions unchanged in the app.
4. Present frames and send timers when requested. Report storage failure if necessary. Apps can keep running without audio. See the [headless adapter](../../tests/player_native.c) for a minimal implementation.

When RAM[596] changes, interpret positive RAM[594] as Hz and negative values as sample selectors. Pass the negative value unchanged to `sound_clip()` in C to access the 16 kHz PCM and its sample count. Stop playback on a zero volume notification. See [sampled effects](../host/player/README.en.md#sampled-effects).

## Optional control handoff

AI can operate a visible app without changes to the app. On a linked Tab5, enter `ai` on the host to start. Enter `stop` or touch the display to take back control. The following interface is for apps with their own handoff button.

See the [host setup](../host/player/README.en.md#hand-over-control-over-usb). Reserve RAM[590] for manual control (0), handoff to the active shell model (1) and return to the shell (−1). Both local and direct host input can press the handoff button. Send internal event 7 with X set to 0 for stop, 1 for connected, 2 for unavailable, 3 for return or 4 for missing shell. Clear RAM[590] on stop, connection failure and return. Suspend timers and sound while the app is in the background.

After a successful restore, the player clears RAM[590] before notifying the app via event 6. The device ends AI control and discards any outstanding replies. Saving or failing to restore leaves control unchanged.

Cancel pending replies on finger down and consume that gesture. Check the session, turn and coordinates before dispatching normal input. Only the device advances the clock, including while waiting for the model.

## Check a port

Use the same `demo.bin` and [input sequence](../host/player/README.en.md#compare-devices). This example requires a development C compiler and zlib.

Run `sh tools/player/check.sh` to compare the native and browser players and check every pixel of a synthetic 1 GiB archive on the host. The test uses highly compressible textures.

```sh
lab=$(mktemp -d)
cc -std=c11 -O2 -Iadapters/arch -Itools/player/native \
  tests/player_native.c tools/player/native/runner.c tools/player/native/pages.c \
  adapters/arch/table.c adapters/arch/transfer.c \
  tools/programs.S tools/host/reference_loop.c -lz -o "$lab/xos-player"
XOS_NATIVE_PLAYER="$lab/xos-player" node --test tests/player.mjs
printf '1 100 50\n4 200 100 100 50\n' > "$lab/acts.txt"
node tools/host/player/replay.mjs demo.bin "$lab/acts.txt" --summary --strip "$lab/replay.txt"
"$lab/xos-player" demo.bin "$lab/replay.txt"
```

Compare the last two results for input count, FNV-1a over all cells and CRC32 over the RGB565 frame. Both checksums use little-endian bytes. Replay the same sequence on the new device and compare the same values. Check physical display, input positions, audio and persistence separately.
