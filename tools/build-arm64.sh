#!/bin/sh
# Shared by build-efi.sh and build-virt.sh. Invoke from the repository root.
set -eu
kind=$1
shift
case "$kind" in
    efi) target=aarch64-windows-msvc; platform=adapters/boards/uno-q/efi.c ;;
    virt) target=aarch64-none-elf; platform="tools/qemu/virt.c tools/qemu/virt.S" ;;
    *) exit 2 ;;
esac
if [ "$#" -ne 1 ] || [ -z "$1" ] || [ "${1#-}" != "$1" ]; then
    echo "usage: sh tools/build-$kind.sh output" >&2
    exit 2
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for unit in adapters/arch/table.c adapters/arch/arm64/run.S tools/programs.S $platform; do
    clang --target="$target" -O2 -ffreestanding -nostdinc -mgeneral-regs-only -fno-stack-protector \
        -Wall -Wextra -Werror -Iadapters/arch -c "$unit" -o "$tmp/${unit##*/}.o"
done
if [ "$kind" = efi ]; then
    lld-link /machine:arm64 /subsystem:efi_application /entry:efi_main /nodefaultlib \
        /timestamp:0 /out:"$1" "$tmp"/*.o
else
    aarch64-linux-gnu-ld --build-id=none -T tools/qemu/virt.ld -o "$1" "$tmp"/*.o
fi
