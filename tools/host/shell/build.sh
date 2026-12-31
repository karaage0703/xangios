#!/bin/sh
# Build a fresh development shell at the repository root.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || { [ "$#" = 2 ] && [ "$2" != --samples ]; }; then
    echo "usage: sh $0 OUT [--samples]" >&2
    exit 2
fi
mkdir -p "$1"
out=$(cd "$1" && pwd -P)
base=tools/host/shell
tree=$out/tree
mkdir "$out/device"
sh "$base/runtime/build-port.sh" "$out/device"
node "$base/runtime/stage.mjs" "$tree" "${2:-}"
XOS_DEVICE="$out/device" node "$base/runtime/compile.mjs" "$tree"
chmod -R a+rX "$tree" "$out/device"
