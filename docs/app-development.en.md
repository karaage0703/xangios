# Developing xangiOS apps

[日本語](app-development.md) · [Design](design.en.md) · [Common player build instructions](../tools/host/player/README.en.md#make-a-project) · [Introduction to formal verification](formal-verification.en.md)

We recommend [xangiOS Factory](https://github.com/karaage0703/xangios-factory) as an example of an app that packages several programs, images and sounds in a single file. You build workshops on an island, process materials and launch a ship. We will follow one rule, paying for construction, from the specification to the file you distribute.

For a small standalone app, start by [opening the harbor example](usage.en.md#open-an-external-mini-app).

## Decide which behavior to preserve

A chicken farm costs three units of wood and one stone. You can buy missing materials for one coin per unit. Suppose you have one unit of wood, no stone and an empty plot.

| Coins available | Outcome |
| --- | --- |
| Three | You build the farm and have no coins or materials left |
| Two | The plot stays empty and you keep your wood and both coins |

Record the example and the rule in `spec/README.md` — if the player cannot afford the shortfall, consume nothing. The `construction` function in `formal/properties.py` uses variables for the amounts on hand to express whether construction succeeds and how many coins and materials remain. Keep these properties when replacing the implementation.

## Recommended project layout

```text
factory/
├── spec/                  Goals, rules and examples
├── formal/                Properties to keep across implementations
├── test/                  Input sequences and expected outcomes
├── assets/                Images, sounds and text
├── player.json            Screen dimensions and path to the app bundle
├── generated/
│   ├── xang/
│   │   ├── factory.xapp   Entry point and module list
│   │   ├── factory.xang   Program called on startup
│   │   └── build.xang     Construction logic
│   └── verification/
│       ├── bindings.py    Mapping from the specification to modules and RAM
│       ├── regression.py  Split and mutate this implementation
│       └── result.json    Verified version and results
└── dist/
    └── factory.bin        App for distribution
```

AI-generated xang is the input to the assembler. For now, keep the checked `.xapp` and `.xang` files in Git because the AI may produce different implementations from the same specification. The current common player build accepts xang modules in a `.xapp` bundle.

Factory sets `bundle` in `player.json` to `generated/xang/factory.xapp`. In that file, `entry` points to `factory.xang` in the same directory and `modules` lists the other programs. See the [minimal project](../tools/host/player/README.en.md#make-a-project) to start a new app.

## Check the distribution file

Set up the [build environment](../tools/host/player/README.en.md#make-a-project). Place the version of Factory that includes the verification files in a directory named `factory` next to your xangiOS checkout. The verifier runs the app's `formal/properties.py` and `generated/verification/bindings.py` as Python. Review both files and use only trusted code. Start in the xangiOS repository root.

```sh
export XOS="$(pwd)"
cd ../factory
mkdir -p dist
node "$XOS/tools/host/player/build.mjs" . dist/factory.bin
node "$XOS/start.mjs" --check --app "$PWD/dist/factory.bin"
uv run "$XOS/tools/host/verify_app/check.py" dist/factory.bin
```

The `--check` option tests startup and the first frame. The [shared verifier](../tools/host/verify_app/check.py) follows `player.json` from the app root to the module list and uses Z3 to look for counterexamples in the packaged SUBLEQ instructions. Factory's `bindings.py` maps coins to RAM word 65 and identifies the modules that handle construction. To exercise the sequence from construction to launch, run the replay.

```sh
node "$XOS/tools/host/player/replay.mjs" dist/factory.bin test/sail.txt --summary
```

## Map properties to an implementation

- In `formal/properties.py`, `cases()` yields cases with a unique `name`, a list of `assumptions` and app-defined inputs and expectations.
- In `bindings.py`, `prepare(data, modules)` receives the unpacked binary and a dictionary mapping module names to indices. Return any initial values or `None` if none are needed.
- `bind(case, init, modules)` returns a sequence of module names without extensions, input RAM, extra assumptions and expected RAM. The `init` argument holds the result of `prepare`. Both RAM dictionaries map addresses to values. Each read needs an input or a preceding write.

For example, split construction into cost lookup, shortfall calculation and settlement with placement. Return `("build", "shortfall", "settle")` as the sequence. Early exits and jumps to other modules along the way count as counterexamples. In Factory, run `uv run generated/verification/regression.py` to split a temporary copy and check it against the original properties.

The [symbolic executor](../tools/host/verify_app/subleq.py) reads XSQT from XAZ3 or XAZ4 images and checks the specified segment. The player runs up to 32 modules per dispatch sequence, including entry module 0. Each call counts, even if it repeats a module. A segment starting after entry can include at most 31 calls.

On the 32nd call, every feasible path must leave the next module number in `RAM[576]` at 0 to finish. For example, `dispatch limit=32 next=7` means the 32nd call tried to invoke module 7. Shorter segments can end with a valid transition to another module.

The verifier resets registers and RAM words 576 through 579 on entry to each module. It allows up to 512 control calls per module and shares the instruction and copy limits of one normal input event across the segment. Unsupported instructions or exceeded limits fail the check.

The checker explores branches within the segment. Each case has a fixed sequence of modules. The proof does not cover whether callers always meet the assumptions or how much of the event budget remains on entry. Review the translation, mappings and extra assumptions to make sure they cover the intended inputs.

## After regenerating an app

The current builder and player use XAZ4. If the saved Factory report is for an XAZ3 binary, rebuilding it as XAZ4 causes a mismatch with `--check-result` even when all properties pass. Run the checker without options first and review the results before updating the report.

1. Read the specification and properties. Review `bindings.py` if the modules or memory layout changed.
2. Verify the new binary and run the replay. Use `uv run "$XOS/tools/host/verify_app/check.py" dist/factory.bin --check-result` to compare the new results with the saved report.
3. To record a new version, replace `--check-result` with `--write-result`. The checker updates `result.json` only when all checks pass.

The report records the scope, verdict and SHA-256 hashes of inputs including the specification, properties, bindings and binary. Even an image change that alters the binary will cause a mismatch. Our goal is to [distribute a Lean 4 proof with the binary and check it on the device](design.en.md#checking-ai-generated-programs). The current report cannot serve as that proof.
