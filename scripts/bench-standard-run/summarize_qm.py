"""Print per-column backends and route facts from a hook dump (qm.json)."""
from __future__ import annotations

import json
import sys

d = json.load(open(sys.argv[1]))
qm = d["quality_metrics"]
print("execution:", json.dumps(qm.get("execution"), default=str))
for k in sorted(qm):
    if k.startswith(("sequential_", "out_of_core_", "full_frame_", "generate_")) or "backend" in k:
        print(k, json.dumps(qm[k], default=str)[:1500])
