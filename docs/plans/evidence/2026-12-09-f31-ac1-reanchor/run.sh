#!/bin/sh
# Re-make the F31 caller tables and the copy census on a CLI checkout.
# Usage: run.sh <cli checkout>
# The scripts are the ones of the two earlier evidence folders. They read the syntax tree,
# run no CLI code and print no source text.
set -eu
here=$(dirname "$0")
ac1="$here/../2026-12-06-f31-ac0-ac1"
audit="$here/../2026-11-24-f31-audit"
src="$1/src/decoy"
seeds="cli/ci.py:_refuse distribution/first_install.py:_refuse cli/library/_cli.py:fail_library"
# shellcheck disable=SC2086
python3 -I "$ac1/sink_callers.py" helpers "$src" $seeds >"$here/helpers.tsv"
# shellcheck disable=SC2086
python3 -I "$ac1/sink_callers.py" calls "$src" $seeds >"$here/calls.tsv"
for mode in emit checks findings raises; do
    python3 -I "$ac1/sink_callers.py" "$mode" "$src" >"$here/$mode.tsv"
done
python3 -I "$audit/copies.py" "$src" "$here/cli-copies.tsv"
python3 -I "$audit/triage.py" "$here/cli-copies.tsv" cli "$here/cli-triage.tsv"
