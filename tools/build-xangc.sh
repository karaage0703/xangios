#!/bin/sh
# Native development host only. No firmware is linked into this executable.
set -eu
out=$1
z3=$(cd "$2" && pwd)
mkdir "$out"
out=$(cd "$out" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$(dirname "$0")/.."
sh tools/host/build-loop.sh "$tmp"
cp "$z3/lib/libz3.so.4.15" "$out/"
c++ -O2 -std=c++17 -Wall -Wextra -Werror -isystem "$z3/include" \
    tools/host/xangc.cpp "$tmp/transfer.o" "$tmp/loop.o" \
    -L"$z3/lib" -Wl,-rpath,'$ORIGIN' -Wl,-z,noexecstack -lz3 -o "$out/xangc"
