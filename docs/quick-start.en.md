# xangiOS Quick Start

[日本語](quick-start.md) · [README](../README.en.md)

On Mac, Windows and Linux, you can run the xangiOS shell with [Node.js](https://nodejs.org/) 22 or later and a browser. The calculator and games work without Docker or an AI login.

## Start the shell

1. Clone this repository or choose **Code → Download ZIP** on GitHub and extract the archive.
2. Open a terminal in the folder containing `start.mjs`.
   - **Mac** — Type `cd ` in Terminal, drag the folder into the window and press Enter.
   - **Windows** — Type `powershell` in the folder's File Explorer address bar and press Enter.
   - **Linux** — Choose **Open in Terminal** in your file manager or use `cd` to enter the folder.
3. Run the following command.

```sh
node start.mjs
```

Look for **AI なし** (AI off) above the input field in your browser. If the browser stays closed, open the URL printed after `Open`. Press `Ctrl+C` in the terminal to stop. Each launch starts a fresh session.

If Linux has no `xdg-open` or you prefer to choose your browser, run `node start.mjs --no-open` and open the printed URL in a browser on the same computer.

![The shell with AI off and the app list on the right](images/desktop-local.png)

With no arguments, the shell makes no AI connections and sends no drafts. You can use the calculator, tic-tac-toe, `/source` and IME.

## Ask Codex or Claude Code to start it

To have an agent do step 3, open the extracted folder in Codex or Claude Code and paste this prompt.

```text
Start the portable xangiOS shell on this computer.
In the folder containing start.mjs, check that Node.js 22 or later is available.
Run node start.mjs with no arguments to start the shell without AI.
Keep the server running and tell me the URL printed after Open and how to stop it.
If the browser does not open automatically, open that URL.
If startup fails, explain the cause and how to fix it.
```

To start with a configured provider, replace the third line with “Run `node start.mjs muse.ai`.” Choose `muse.ai`, `codex` or `claude` to match your setup.

## Make your first move

Paste `/calc 80-12+3` into the input field and press Enter. The calculator should show **71**.

Next, enter `/lines` to start tic-tac-toe. Click the center square to place X. It is now O's turn. Enter `/panel` to return to the app list.

## Talk to the AI in the shell

If the shell is running, stop it with `Ctrl+C`. To [try muse.ai for free](#try-muse-on-the-free-plan), follow the steps below. If you already signed in to a CLI, use `node start.mjs codex` for Codex or `node start.mjs claude` for Claude Code.

**Both editions start in AI変換 mode for Codex, Claude Code and muse.ai.** Drafts and uncommitted text go to the cloud as you type. To keep drafts local, select IME or press `F3` before typing.

Try asking “Where should I play next in tic-tac-toe?”

![Chat on the left and tic-tac-toe on the right](images/desktop-shell.png)

In a wide window, you can chat on the left and play on the right. The screenshot uses scripted replies.

Codex and Claude Code can suggest opening phrases in an empty field. With muse.ai, the shell waits until you start typing.

### Try Muse on the free plan

[muse.ai](https://muse.ai/) offers [free access with a usage limit](https://www.meta.com/help/subscriptions/1021145227643680/). You can use it without Codex or Claude Code. The shell lists this cloud service separately from the local Muse model.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run `uv tool install muse-cli`.
2. **The third-party muse-cli saves browser login data on your computer.** Only if you trust it, sign in to your own muse.ai account in Firefox and follow the [muse-cli login instructions](https://github.com/nikships/muse-cli#log-in-once). Keep credentials out of AI prompts.
3. Run `node start.mjs muse.ai --check`. When it prints `CLI login OK`, start the shell with the following command.

```sh
node start.mjs muse.ai
```

Look for **muse.ai** and **AI変換** above the input field. Type “こん” and pause for about a second to request suggestions. Completions can use your free allowance. Sent drafts and conversation history stay in chats on muse.ai.

### If apps work but AI chat fails

Check the model name above the input field. Stop the shell with `Ctrl+C` and run the matching check in the same terminal.

- For Codex, run `node start.mjs codex --check`.
- For Claude Code, run `node start.mjs claude --check`.
- For muse.ai, run `node start.mjs muse.ai --check`.

`CLI login OK` confirms that the shell can see your CLI login. For Codex, also look for `Codex exec options OK`. This means the CLI accepts the options used for editing. The check sends no chat message.

Restart with the command above, open the new URL and try sending “Hello”. To test editing separately in Codex, send `/rewrite Make the background black`. Use `/undo` to restore it. If the options check fails, update xangiOS and run `codex --version` and `node start.mjs codex --check` in the same terminal.

If the muse.ai check fails, run `uv tool dir` and `uv tool list` in the same terminal. Look for `muse-cli` in the list and review the [muse-cli setup](../tools/README.en.md#start-the-shell).

If Codex or Claude Code is missing, check that `codex --version` or `claude --version` works in that terminal. For Codex, run `codex login` and sign in with ChatGPT. For Claude Code, run `claude` and sign in. Keep keys and credential files private when sharing diagnostic results.

## Build a mini game without Docker

Start the portable edition with `node start.mjs codex`, `node start.mjs claude` or `node start.mjs muse.ai`. Paste this into the shell.

```text
Make a game where I tap falling stars to score points.
```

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

[Portable and Docker architecture](../tools/README.en.md#development-shell-architecture) · [Startup and troubleshooting](../tools/README.en.md#start-the-portable-shell) · [Using the shell](usage.en.md)
