#!/bin/sh
# Run at the repository root. No compiler is present on the running machine.
set -eu
out=$1
include=${NODE_INCLUDE:-$(dirname "$(node -p 'process.execPath')")/../include/node}
loop=tools/host/reference_loop.c
if [ "$(uname -m)" = aarch64 ]; then loop=adapters/arch/arm64/run.S; fi
mkdir -p "$out"
cc -std=c11 -Wall -Wextra -Werror -fPIC -shared -O3 -Wl,-z,noexecstack \
   -I"$include" -Iadapters/arch tools/host/shell/runtime/port.c \
   adapters/arch/transfer.c "$loop" -o "$out/port.node"
