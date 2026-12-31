# Try xangiOS

[日本語](usage.md) · [Design](design.en.md) · [Start the development shell](../tools/README.en.md#start-the-shell)

On Mac, Windows or Linux, follow the [Quick Start](quick-start.en.md) and run `node start.mjs` to start without AI. With no arguments, neither edition connects to AI, sends drafts or allows model switching. The calculator, tic-tac-toe, `/source` and IME still work. With AI enabled, you can [build a mini game](quick-start.en.md#build-a-mini-game-without-docker) and customize the screen in the portable edition.

In a wide window, chat and type on the left and use apps on the right. Both Quick Start editions open the calculator and game launcher on the right. Choose the calculator, Lights, tic-tac-toe or High-Low. Enter `/panel` to return to the launcher. A manual build without samples lists your own apps. Enter a command such as `/app 1` to open one.

Enter `/source` or `/source os/user.xang` to read source. Scroll the right pane for longer files, then select 戻る to return to the app or launcher.

Narrowing the window keeps your conversation and game in a single portrait view. If you see アプリに戻る at the top right of the chat, select it to resume the app.

## Talk to the AI

Append `codex`, `claude` or `muse.ai` to the launch command for either edition. For example, after [setting up muse.ai](quick-start.en.md#try-muse-on-the-free-plan), run `node start.mjs muse.ai` for the portable edition.

Tap the model name or press `F4` to cycle through Codex, local Muse, Claude Code and muse.ai. In either edition, try “画面クロにして” to turn the background black. Use `/undo` to restore it.

Codex, Claude Code and muse.ai start in AI変換 mode, which sends drafts and uncommitted IME text to the cloud. Submitted requests include recent history. Edits can include source code and boot results. The Docker edition sends one complete source file. On muse.ai these stay in separate chats by purpose. Select IME before typing to stop draft submissions. See the [startup guide](../tools/README.en.md#start-the-shell) for setup.

Ask “What can I do on this screen?”

With the sample dictionary from the startup guide, type `dentaku` in かな mode. Select 変換 and then 確定 to enter 電卓 (calculator). The arrow keys `←` and `→` move the cursor while typing and select clauses during conversion. `Backspace` deletes to the left and `Delete` to the right.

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

Use the [Docker edition](quick-start.en.md#edit-the-shell-with-docker) to edit shell code such as `os/user.xang`. Each edit replaces one existing xang file. Ask “Set the self-edit retry limit to six attempts” and use `/source os/a_control.xang` to check that `set r1 5` became `set r1 6`. The next edit uses the new limit.

In the Docker edition, asking for a DOS-style interface changes the default palette to white and gray text on black. The shell keeps a custom palette if you have already chosen one.

The Docker edition holds up to eight mini apps. Ask it to “make a counter with two buttons to add and subtract.” The app opens above the keyboard or on the right in a wide window. Ask for a new app to add another one, or refer to “this app” to change the one on screen.

Enter `/apps` to list the apps, `/app 1` or `/app 2` to switch, and `/app` to reopen the last one. Scores and timer values survive switching. Only the visible app receives timer events. Reloading, editing or using `/undo` starts the apps again from the source in that revision with fresh state.

If typing or editing stops working, open `/?factory=1` in the same browser. If your URL specifies a model, append `&factory=1` to it, for example `/?model=muse&search=off&factory=1`. The browser boots the initial version for that model without calling AI or using the modified input handler. Saved revisions retain their original files, so this also lets you try a fresh build.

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
