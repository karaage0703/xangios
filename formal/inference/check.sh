#!/bin/sh
# Check the mathematical lemmas and the stored programs independently.
set -eu
cd "$(dirname "$0")/../.."
for module in Token Context Cache; do
    lean -DwarningAsError=true "formal/inference/$module.lean"
done
uv run --with z3-solver==4.15.4.0 python -B -m formal.inference.prove
