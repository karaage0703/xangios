#!/bin/sh
set -eu
out=$1
board=adapters/boards/spark
shift
cc -O3 -std=c11 -Wall -Wextra -Werror -ffreestanding -fno-stack-protector \
    "$@" \
    -fno-pie -no-pie -static -nostdlib -mgeneral-regs-only -mno-outline-atomics \
    -Wl,--build-id=none -Wl,-T,"$board/board.ld" "$board/entry.S" "$board/board.c" \
    adapters/arch/arm64/run.S adapters/arch/table.c tools/programs.S -o "$out/xos.elf"
objcopy -O binary "$out/xos.elf" "$out/xos.bin"
