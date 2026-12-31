#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
uv run --with unicorn==2.1.4 --with z3-solver==4.15.4.0 --with pillow==12.3.0 python -B -m unittest discover -s samples/tests -v
uv run --with z3-solver==4.15.4.0 python -B -m tools.prove_calc
