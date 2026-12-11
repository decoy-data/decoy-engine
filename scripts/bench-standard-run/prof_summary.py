"""Summarize a py-spy raw profile: inclusive time per frame and self time per leaf.

    python prof_summary.py prof.raw --rate 50 [--top 40] [--process-contains hook_run]

Seconds = samples / rate. py-spy counts one sample per active thread, so the total over all
threads can exceed the wall time. Frames are 'func (file:line)'; inclusive time is keyed on
'func (file)' (line removed) so a frame counts once per stack.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys

ap = argparse.ArgumentParser()
ap.add_argument("raw")
ap.add_argument("--rate", type=float, default=50)
ap.add_argument("--top", type=int, default=45)
a = ap.parse_args()

incl: dict[str, int] = collections.Counter()
selfc: dict[str, int] = collections.Counter()
procs: dict[str, int] = collections.Counter()
total = 0
strip = re.compile(r":\d+\)")
for line in open(a.raw):
    stack, _, n = line.rstrip("\n").rpartition(" ")
    n = int(n)
    frames = stack.split(";")
    procs[frames[0][:60]] += n
    total += n
    seen = set()
    for f in frames[1:]:
        k = strip.sub(")", f)
        if k not in seen:
            incl[k] += n
            seen.add(k)
    selfc[strip.sub(")", frames[-1])] += n
print(f"total samples {total} = {total / a.rate:.1f} thread-seconds")
for p, n in procs.most_common(6):
    print(f"  proc {p}: {n / a.rate:.1f}s")
print("\nINCLUSIVE")
for k, n in incl.most_common(a.top):
    print(f"{n / a.rate:8.1f}s {100 * n / total:5.1f}%  {k[:150]}")
print("\nSELF (leaf)")
for k, n in selfc.most_common(a.top):
    print(f"{n / a.rate:8.1f}s {100 * n / total:5.1f}%  {k[:150]}")
