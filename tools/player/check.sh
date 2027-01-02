#!/bin/sh
# Exercise the native and browser players on the host, without a board or SDK.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cc -std=c11 -Wall -Wextra -Werror -Itools/tab5/player/main tests/tab5_assist.c -o "$tmp/assist"
"$tmp/assist"
for name in player_native tab5_large; do
    adapter=""
    if [ "$name" = tab5_large ]; then adapter=tools/tab5/player/main/catalog.c; fi
    cc -Itools/tab5/player/main $adapter -std=c11 -O2 -Wall -Wextra -Werror -Iadapters/arch -Itools/player/native \
        "tests/$name.c" tools/player/native/runner.c tools/player/native/pages.c \
        adapters/arch/table.c adapters/arch/transfer.c tools/programs.S \
        tools/host/reference_loop.c -lz -o "$tmp/$name"
done
XOS_NATIVE_PLAYER="$tmp/player_native" node --test tests/player*.mjs
uv run python -B -m unittest discover -s tests -p test_tab5_usb.py
uv run python -B -m unittest discover -s tests -p test_player_fat.py
mkdir "$tmp/apps" "$tmp/apps/sub.bin"
for f in one two three four five six seven .tmp _broken 'bad name'; do
    touch "$tmp/apps/$f.bin"
done
uv run python -B tests/tab5_large.py "$tmp/apps/large.bin"
"$tmp/tab5_large" "$tmp/apps"
