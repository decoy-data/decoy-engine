#!/bin/bash
# Second batch: namespace-key job (no FK edge), small full-frame jobs with reports, two profiles.
set -u
B=$HOME/decoy/bench-std
P=$B/venv/bin/python
PS=$B/venv/bin/py-spy
OUT=${1:-res-shapes}
cd "$B/dw"
run() { local name=$1 cfg=$2 link=$3 mem=$4; shift 4
  flock ~/.cache/pytest-one.lock $P run_job.py --name "$name" --config "$cfg" --link "in=$link" --mem "$mem" --out "$OUT" "$@"; }
flock ~/.cache/pytest-one.lock $P gen_input.py --out $B/input-3m --scale 0.3 > /dev/null
run d_ns_32g       shape_d_namespace.decoy "$B/input-10m" 32G --args run JOB --json
run d_ns_8g        shape_d_namespace.decoy "$B/input-10m" 8G  --args run JOB --json
run c_1m_plain     standard_run.decoy      "$B/input-1m"  32G --args run JOB --json
run c_1m_fidelity  standard_run.decoy      "$B/input-1m"  32G --args run JOB --json --fidelity
run c_1m_postval   standard_run.decoy      "$B/input-1m"  32G --args run JOB --post-validate
run c_3m_fidelity  standard_run.decoy      "$B/input-3m"  32G --args run JOB --json --fidelity
run e_prof         shape_e_mixed.decoy     "$B/input-10m" 32G --wrap "$PS record --native --subprocesses --rate 50 -f raw -o $B/dw/$OUT/e_prof.raw --" --args run JOB --json
echo ALLDONE2
