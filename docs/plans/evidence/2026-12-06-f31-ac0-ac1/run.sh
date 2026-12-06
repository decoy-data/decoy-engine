#!/bin/sh
# Re-make the F31 AC1 caller tables. Usage: run.sh <cli checkout>
set -eu
here=$(dirname "$0")
src="$1/src/decoy"
seeds="cli/ci.py:_refuse distribution/first_install.py:_refuse cli/library/_cli.py:fail_library"
# shellcheck disable=SC2086
python3 -I "$here/sink_callers.py" helpers "$src" $seeds >"$here/helpers.tsv"
# shellcheck disable=SC2086
python3 -I "$here/sink_callers.py" calls "$src" $seeds >"$here/calls.tsv"
for mode in emit checks findings raises; do
    python3 -I "$here/sink_callers.py" "$mode" "$src" >"$here/$mode.tsv"
done
