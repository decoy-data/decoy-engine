"""Print one job's result: phases, tables, resources, route, and per-column backend counts.

    python job_report.py RESULT_DIR NAME
"""
import collections
import json
import sys
from pathlib import Path

d, name = Path(sys.argv[1]), sys.argv[2]
r = json.loads((d / f"{name}.json").read_text())
print("wall", round(r["wall_s"], 1), "rss_gib", round(r["peak_rss_bytes"] / 2**30, 2), "exit", r["exit_code"])
print("route", r.get("route"))
print("phases", [(p["name"], round(p["elapsed_s"], 1)) for p in r.get("phases", [])])
print("tables", [(t["name"], t["rows_out"], round(t["elapsed_s"] or 0, 1)) for t in r.get("tables", [])])
print("resources", r.get("resources"))
q = d / f"{name}.qm.json"
if q.exists():
    qm = json.loads(q.read_text())["quality_metrics"]
    print("qm keys", sorted(qm))
    print("execution", qm.get("execution"))
    for k in sorted(qm):
        v = qm[k]
        if k.startswith(("sequential_", "out_of_core_", "chunked_", "mixed_", "generate")) and isinstance(v, list):
            c = collections.Counter((e.get("executed_backend"), e.get("path")) for e in v if isinstance(e, dict))
            print(k, dict(c))
