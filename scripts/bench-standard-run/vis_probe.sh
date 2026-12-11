#!/bin/bash
# Capture what a user sees for one job at small scale: card, --verbose stderr, --json, evidence, report show.
# Usage: vis_probe.sh NAME CONFIG INPUT_DIR [extra run flags...]   (run on the node, under the lock)
set -u
NAME=$1; CFG=$2; IN=$3; shift 3
B=$HOME/decoy/bench-std; D=$B/venv/bin/decoy
OUT=$B/dw/res-vis/$NAME; W=$B/dw/work/vis_$NAME
rm -rf "$W" "$OUT"; mkdir -p "$W" "$OUT"; cp "$B/dw/$CFG" "$W/"; ln -s "$IN" "$W/in"
cd "$W"; export DECOY_MASK_SECRET=${DECOY_MASK_SECRET:-$(openssl rand -hex 32)} NO_COLOR=1 COLUMNS=110 TMPDIR=$B/dw/work/tmp
# 1 card (default output) with evidence
$D run "$CFG" --evidence-out "$OUT/evidence.json" "$@" > "$OUT/card.txt" 2> "$OUT/card.stderr"; echo "card exit $?" >> "$OUT/exits.txt"
# 2 verbose
$D run "$CFG" --verbose "$@" > "$OUT/verbose.stdout" 2> "$OUT/verbose.stderr"; echo "verbose exit $?" >> "$OUT/exits.txt"
# 3 explain-plan
$D run "$CFG" --explain-plan "$@" > "$OUT/explain.stdout" 2> "$OUT/explain.stderr"; echo "explain exit $?" >> "$OUT/exits.txt"
# 4 report
[ -f "$OUT/evidence.json" ] && { $D report show "$OUT/evidence.json" > "$OUT/report_show.txt" 2>&1; $D report verify "$OUT/evidence.json" > "$OUT/report_verify.txt" 2>&1; }
ls -la "$OUT" > "$OUT/ls.txt"
