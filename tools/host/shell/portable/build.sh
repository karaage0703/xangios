#!/bin/sh
# Maintainers only. Run from the root on Linux with clang/wasm-ld and Noto CJK.
set -eu
out=tools/host/shell/portable
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
clang --target=wasm32-unknown-unknown -ffreestanding -nostdlib -O3 \
  -Wl,--strip-all,--no-entry,--export=__heap_base,--export=xos_transfer_work,--export=xos_chain_work,--export=xos_app_work,--export=xos_module_work,--max-memory=134217728 \
  adapters/arch/transfer.c tools/host/reference_loop.c -o "$tmp/port.wasm"
uv run --with pillow==12.3.0 python -B -m tools.host.external.font --compact "$tmp/font.rom"
uv run python -B -m tools.xang.lexicon "$tmp/words.rom" --terms tools/host/shell/terms.tsv
for name in font words; do
  gzip -9nc "$tmp/$name.rom" > "$tmp/$name.rom.gz"
done
cp "$tmp"/port.wasm "$tmp"/*.rom.gz "$out/"
chmod 644 "$out"/port.wasm
