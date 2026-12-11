"""Print selected quality_metrics keys of a hook dump, truncated.  python show_qm_key.py qm.json key..."""
import json
import sys

qm = json.load(open(sys.argv[1]))["quality_metrics"]
for k in sys.argv[2:]:
    print("==", k)
    print(json.dumps(qm.get(k), indent=1, default=str)[:2800])
