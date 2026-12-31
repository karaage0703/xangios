#!/bin/sh
# Run from the repository root, with the object directory as the first argument.
set -eu
loop=tools/host/reference_loop.c
if [ "$(uname -m)" = aarch64 ]; then
    loop=adapters/arch/arm64/run.S
fi
cc -O3 -ffreestanding -c "$loop" -o "$1/loop.o"
cc -O3 -ffreestanding -c adapters/arch/transfer.c -o "$1/transfer.o"
