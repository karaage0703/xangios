# xangiOS Quick Start

[日本語](quick-start.md) · [README](../README.en.md)

Start the shell in your browser, check the calculator and send your first message to an AI. You can use a Mac, Windows or Linux computer with [Node.js](https://nodejs.org/) 22 or later. You only need an AI account for the last step.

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

Look for **AI なし** (AI off) above the input field. If the browser stays closed, open the URL printed after `Open` in the terminal. Leave the terminal open.

## Check the calculator

Enter `/calc 80-12+3` in the browser and press Enter. The calculator should show **71**. In this mode the shell sends nothing to an AI.

![The shell with AI off and the app list on the right](images/desktop-local.png)

## Talk to the AI in the shell

Press `Ctrl+C` in the terminal to stop the shell. In the same terminal, run **one** command for a service you have set up.

- **Codex** — Sign in to the Codex CLI with `codex login`, then run `node start.mjs codex`.
- **Claude Code** — Sign in with `claude`, exit the CLI, then run `node start.mjs claude`.
- **muse.ai** — Follow the [initial setup](usage.en.md#try-muse-on-the-free-plan) or run `node start.mjs muse.ai` if you have already signed in.

### Send your first message

In the new browser tab, check the service name above the input field. **AI変換 sends drafts and uncommitted text to the cloud as you type.** Select **IME** or press `F3` before typing to keep drafts local.

Ask “What can I do on this screen?” and press Enter. Once you get a reply, you can keep chatting. Press `Ctrl+C` in the terminal when you finish.

![Chat on the left and tic-tac-toe on the right](images/desktop-shell.png)

The screenshot uses scripted replies.

[Troubleshoot the connection](usage.en.md#if-apps-work-but-ai-chat-fails) · [Explore the shell](usage.en.md)
