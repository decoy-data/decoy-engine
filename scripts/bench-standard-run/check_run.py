"""Run check_output on a kept job output. python check_run.py INPUT_DIR RESULT_JSON"""
import json
import sys
from pathlib import Path

import check_output

inp, res = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
manifest = json.loads((inp / "manifest.json").read_text())
problems = check_output.check(inp, Path(res["output_dir"]) / "out", manifest)
print("PROBLEMS", problems if problems else "none")
