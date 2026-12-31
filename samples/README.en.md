# xangiOS samples

[日本語](README.md) · [Development shell](../tools/README.en.md#start-the-shell)

The calculator and three games are optional. The standard build works without this directory. The old task manager lives in a separate research experiment.

## Try the shell

In the [startup guide](../tools/README.en.md#start-the-shell), replace the shell build step with these two lines at the repository root. Use a fresh directory for each build.

```sh
lab=$(mktemp -d)
sh tools/host/shell/build.sh "$lab" --samples
```

Enter `/panel` for the menu, or try a command directly.

- `/calc 80-12+3` gives 71. The monitor (`/monitor`) shows the display value in cell 5 as `05:71`.
- `/lights` starts LIGHTS. Use `/move 5` to flip the center and its neighbors. Turn off every light to win.
- `/lines` starts tic-tac-toe. Enter moves like `/move 1` for 1, 4, 2, 5, 3 in order. X wins.
- `/rise` starts RISE. Predict the next number with `/high` or `/low`.

Use `/reset` to restart and `/home` to return home. Saved revisions retain their original files. Append `?factory=1` to the URL to open the new build.

## Boards and tests

The [Tab5 panel](../tools/README.en.md#tab5-panel-image) has four apps by default. Use `--games-only` to omit the calculator. The [ESP-IDF build](../tools/README.en.md#board-builds) includes three games with `-D XOS_ARCADE=ON`. The [standalone tic-tac-toe sample](../tools/README.en.md#binary-images) runs on Tab5 and UNO Q.

The shell builder copies [sample binaries](apps/) to the editable disk under `apps/`. Muse generated [calc.bin](apps/calc.bin), which passed [verification with Z3](../tools/prove_calc.py). [calc_ui.py](../tools/calc_ui.py) builds the input and display programs. [arcade.py](../tools/arcade.py) builds the games.

With the [test dependencies](../tools/README.en.md#reproduce-the-checks) installed, run `sh samples/check.sh` from the repository root. No flashing or model inference is required.
