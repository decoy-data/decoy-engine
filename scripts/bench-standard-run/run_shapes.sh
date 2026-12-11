#!/bin/bash
# Run the five shape jobs one at a time under the box-wide lock. Usage: run_shapes.sh OUTDIR
set -u
B=$HOME/decoy/bench-std
P=$B/venv/bin/python
OUT=${1:-res-shapes}
cd "$B/dw"
run() { # name config link mem args...
  local name=$1 cfg=$2 link=$3 mem=$4; shift 4
  flock ~/.cache/pytest-one.lock $P run_job.py --name "$name" --config "$cfg" --link "in=$link" --mem "$mem" --out "$OUT" --args "$@"
}
run a_customers_5m  shape_a_customers.decoy "$B/input-c5m"     32G run JOB --json
run b_csv_10m       shape_b_csv.decoy       "$B/input-10m-csv" 32G run JOB --json
run c1_fidelity     standard_run.decoy      "$B/input-10m"     32G run JOB --json --fidelity
run c2_postvalidate standard_run.decoy      "$B/input-10m"     32G run JOB --post-validate
run d_mem8g         standard_run.decoy      "$B/input-10m"     8G  run JOB --json
run e_mixed         shape_e_mixed.decoy     "$B/input-10m"     32G run JOB --json
echo ALLDONE
