import json
import sys

d = json.load(open(sys.argv[1]))
t = d["timings"]
print(type(t).__name__, len(t))
print(json.dumps(t, indent=0)[:900])
print("warnings", d["warnings"])
print("strategies sample", json.dumps(d["strategies"])[:300])
