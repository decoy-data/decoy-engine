"""Build results/<dir>/summary.json from the per-job result files. Local, no node needed."""
import collections
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
rows = []
for sub in ("res-main", "res-sweep", "res-shapes"):
    for f in sorted((root / sub).glob("*.json")):
        if f.name.endswith(".qm.json") or ".qm." in f.name:
            continue
        r = json.loads(f.read_text())
        qm = {}
        q = f.with_name(f.stem + ".qm.json")
        if q.exists():
            qm = json.loads(q.read_text()).get("quality_metrics", {})
        back = collections.Counter()
        for k, v in qm.items():
            if k.startswith(("sequential_", "out_of_core_")) and isinstance(v, list):
                for e in v:
                    back[f"{k}:{e.get('executed_backend')}"] += 1
        for key in ("chunked_route",):
            c = qm.get(key)
            if isinstance(c, dict):
                for e in c.get("columns", []):
                    back[f"chunked:{e.get('strategy')}:{e.get('executed_backend')}"] += 1
        by_table = qm.get("chunked_route_by_table")
        for c in (by_table.values() if isinstance(by_table, dict) else []):
            for e in c.get("columns", []):
                back[f"chunked:{e.get('strategy')}:{e.get('executed_backend')}"] += 1
        mixed = qm.get("mixed_route")
        for c in ((mixed or {}).get("mask_tables") or {}).values():
            for e in (c.get("chunked_route") or {}).get("columns", []):
                back[f"mixed:{e.get('strategy')}:{e.get('executed_backend')}"] += 1
        rows.append({
            "name": f.stem, "dir": sub, "exit_code": r["exit_code"], "wall_s": round(r["wall_s"], 1),
            "peak_rss_gib": round(r["peak_rss_bytes"] / 2**30, 2), "route": r.get("route"),
            "phases": {p["name"]: round(p["elapsed_s"], 1) for p in r.get("phases", [])},
            "tables": [(t["name"], t["rows_out"], round(t["elapsed_s"] or 0, 1)) for t in r.get("tables", [])],
            "resources": r.get("resources"), "execution": qm.get("execution"),
            "backends": dict(back), "memory_max": r.get("memory_max_seen"),
            "loadavg_before": r.get("loadavg_before"), "argv": r.get("argv"),
        })
(root / "summary.json").write_text(json.dumps(rows, indent=1, default=str))
for x in rows:
    print(x["name"], x["exit_code"], x["wall_s"], x["peak_rss_gib"], (x["route"] or {}).get("execution_mode"), (x["route"] or {}).get("route_reason"), x["phases"])
