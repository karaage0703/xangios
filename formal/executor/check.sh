#!/bin/sh
set -eu
case "$#:${1-}" in
    0:|1:--negative) ;;
    *) echo 'usage: sh formal/executor/check.sh [--negative]' >&2; exit 2 ;;
esac
CDPATH='' cd "$(dirname "$0")/../.."
tmp=$(mktemp -d "${TMPDIR:-/tmp}/xos-executor.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
export LEAN_PATH="$tmp"

lean --version
lean -DwarningAsError=true -R formal/executor -o "$tmp/Semantics.olean" formal/executor/Semantics.lean
lean -DwarningAsError=true -R formal/executor -o "$tmp/Execution.olean" formal/executor/Execution.lean

names='unique_result progress terminates unfoldRuns runs_iff loop_correct'
{
    echo 'import Execution'
    for name in $names; do
        echo "#print axioms Executor.$name"
    done
} > "$tmp/Check.lean"
lean -DwarningAsError=true -R "$tmp" "$tmp/Check.lean" > "$tmp/axioms" || {
    cat "$tmp/axioms"
    exit 1
}
cat "$tmp/axioms"
# Require exactly one report per theorem and only Lean's standard axioms.
awk -v names="$names" '
BEGIN { count = split(names, expected, " ") }
{
    if ($1 != "\047Executor." expected[NR] "\047") exit 1
    sub(/^[^ ]+ /, "")
    if ($0 == "does not depend on any axioms") next
    if ($0 !~ /^depends on axioms: \[(propext|Quot\.sound|Classical\.choice)(, (propext|Quot\.sound|Classical\.choice))*\]$/) exit 1
}
END { if (NR != count) exit 1 }
' "$tmp/axioms" || { echo 'Missing or unexpected axiom report' >&2; exit 1; }

uv run --with z3-solver==4.15.4.0 --with unicorn==2.1.4 python -B formal/executor/prove.py "$@"
