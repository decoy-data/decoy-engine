#!/bin/bash
# Two more profiles: CSV 3-table job (first 130 s, covers the resolve phase) and the namespace-key job.
set -u
B=$HOME/decoy/bench-std; P=$B/venv/bin/python; PS=$B/venv/bin/py-spy
cd "$B/dw"; OUT=res-prof
flock ~/.cache/pytest-one.lock $P run_job.py --name prof_b_csv --config shape_b_csv.decoy --link in=$B/input-10m-csv --out $OUT \
  --wrap "$PS record --native --subprocesses --rate 50 --duration 130 -f raw -o $B/dw/$OUT/prof_b_csv.raw --" --args run JOB --json
flock ~/.cache/pytest-one.lock $P run_job.py --name prof_d_ns --config shape_d_namespace.decoy --link in=$B/input-10m --out $OUT \
  --wrap "$PS record --native --subprocesses --rate 50 -f raw -o $B/dw/$OUT/prof_d_ns.raw --" --args run JOB --json
echo ALLDONE3
