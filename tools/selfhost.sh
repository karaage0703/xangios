#!/bin/sh
# Build two complete generations. Each invocation reads only the selected
# generation's three seeds, one source file and a fresh zero-filled workspace.
set -eu
compiler=$1
seed=$2
src=$3
out=$4
for part in read emit assemble; do
    test -s "$src/$part.xang"
    test -s "$seed/$part.bin"
done
mkdir "$out"
mkdir "$out/first" "$out/second" "$out/tables"
for file in "$src"/*.xang; do
    name=${file##*/}
    "$compiler" "$seed" "$file" "$out/first/${name%.xang}.bin"
done
for file in "$src"/*.xang; do
    name=${file##*/}
    name=${name%.xang}
    "$compiler" "$out/first" "$file" "$out/second/$name.bin" "$out/tables/$name.xsqt"
    cmp "$out/first/$name.bin" "$out/second/$name.bin"
done
