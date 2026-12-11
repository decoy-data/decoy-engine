"""Print the key tree of a decoy --json result (first list element only, depth 4)."""
import json
import sys


def walk(o, p="", depth=0):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (dict, list)) and depth < 4:
                print(p + k + ("{}" if isinstance(v, dict) else "[]"))
                walk(v, p + "  ", depth + 1)
            else:
                print(p + k + " = " + json.dumps(v)[:100])
    elif isinstance(o, list) and o:
        walk(o[0], p + "  ", depth + 1)


walk(json.load(open(sys.argv[1])))
