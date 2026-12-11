"""Print an indented call tree of a py-spy raw file, keeping frames from decoy code and a few
named libraries; frames under MIN seconds are folded away.

    python prof_tree.py prof.raw --rate 50 --min 2
"""
from __future__ import annotations

import argparse
import re

ap = argparse.ArgumentParser()
ap.add_argument("raw")
ap.add_argument("--rate", type=float, default=50)
ap.add_argument("--min", type=float, default=2.0)
ap.add_argument("--maxdepth", type=int, default=40)
a = ap.parse_args()
KEEP = re.compile(r"decoy|pandas/|pyarrow/|duckdb|numpy/|faker")
strip = re.compile(r":\d+\)")
root: dict = {}
total = 0
for line in open(a.raw):
    stack, _, n = line.rstrip("\n").rpartition(" ")
    n = int(n)
    total += n
    frames = stack.split(";")
    proc = re.sub(r"^process (\d+):\"([^\"]*)\"", lambda m: "PROCESS " + m.group(2).split("/")[-1][:70], frames[0])
    node = root.setdefault(proc, [0, {}])[1]
    root[proc][0] += n
    for f in frames[1:]:
        if not KEEP.search(f) or "hook_run" in f or "typer/" in f:
            continue
        k = strip.sub(")", f)[:110]
        ent = node.setdefault(k, [0, {}])
        ent[0] += n
        node = ent[1]
    node.setdefault("<self>", [0, {}])[0] += n


def show(node: dict, depth: int) -> None:
    for k, (n, kids) in sorted(node.items(), key=lambda x: -x[1][0]):
        s = n / a.rate
        if s < a.min or depth > a.maxdepth:
            continue
        print(f"{'  ' * depth}{s:7.1f}s {100 * n / total:4.1f}% {k}")
        show(kids, depth + 1)


show(root, 0)
