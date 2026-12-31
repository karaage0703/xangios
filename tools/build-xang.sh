#!/bin/sh
# Build the development terminal with the second generation of firmware.
# --kit takes a locally prepared ROM directory and the Z3 development prefix.
set -eu
out=$1
shift
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
root=$(cd "$(dirname "$0")/.." && pwd)
if [ "${1:-}" = --kit ]; then
    test "$#" = 3
    kit=$(cd "$2" && pwd)
    z3=$(cd "$3" && pwd)
else
    kit=$tmp/rom
    z3=$(PYTHONPATH="$root" uv run --with z3-solver==4.15.4.0 --with pillow==12.3.0 \
        python -B -m tools.xang.package "$kit" "$@")
fi
sh "$root/tools/build-xangc.sh" "$out" "$z3"
out=$(cd "$out" && pwd)
cd "$root"
sh tools/selfhost.sh "$out/xangc" apps/xang tools/xang/src "$tmp/gen"
"$out/xangc" "$tmp/gen/second" tools/xan/pack.xang "$tmp/xan.bin" "$tmp/gen/tables/xan.xsqt"
sh tools/host/build-loop.sh "$tmp"
(cd "$kit" && cc -c bundle.S -o "$tmp/rom.o")
(
    cd "$tmp/gen/tables"
    echo '.section .rodata' > firmware.S
    for path in *.xsqt; do
        name=${path%.xsqt}
        case "$name" in *[!a-z0-9_]*) exit 1 ;; esac
        printf '.balign 4\n.globl fw_%s\nfw_%s: .incbin "%s"\n' \
            "$name" "$name" "$path" >> firmware.S
        printf 'extern "C" const unsigned char fw_%s[%s];\n' \
            "$name" "$(wc -c < "$path")" >> "$tmp/firmware.hpp"
    done
    cc -c firmware.S -o "$tmp/firmware.o"
)
c++ -O2 -std=c++17 -Wall -Wextra -Werror -I"$tmp" -isystem "$z3/include" \
    -I"$kit" tools/host/xang_native.cpp "$tmp/transfer.o" "$tmp/loop.o" \
    "$tmp/rom.o" "$tmp/firmware.o" \
    -L"$z3/lib" -Wl,-rpath,'$ORIGIN' -Wl,-z,noexecstack -lz3 -lz -o "$out/xang"
mv "$tmp/gen/second" "$out/images"
