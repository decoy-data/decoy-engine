#!/bin/bash
# Dry run for the F31 AE1c2 plan: apply the codemod to a COPY of src/ in a temp folder, run the
# same ruff steps the slice will run, and report sizes. Nothing in the checkout changes.
# Run from the repo root on a test node: PY=<venv python> bash docs/plans/evidence/2026-12-07-f31-ae1c2/dry_run.sh
set -uo pipefail
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/a" "$T/b"
cp -r src "$T/a/src"; cp -r src "$T/b/src"; cp pyproject.toml "$T/b/"
"$PY" - "$T/b" <<'PYEOF'
import importlib.util, sys
from pathlib import Path
root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("stc", "scripts/dev/codemods/safe_text_const.py")
tool = importlib.util.module_from_spec(spec); sys.modules["stc"] = tool; spec.loader.exec_module(tool)
src = root / "src" / "decoy_engine"
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    code = tool.main(["apply"], src_root=src)
print("apply exit", code)
rows, counts = tool.classify(src, None)
print("after apply", " ".join(f"{k}={counts[k]}" for k in tool.COUNT_KEYS))
PYEOF
echo "== diff after apply only"
diff -ru "$T/a/src" "$T/b/src" | grep -c '^[+-][^+-]' | sed 's/^/changed lines (added+removed): /'
cp -r "$T/b/src" "$T/apply_only"
(cd "$T/b" && "$PY" -m ruff check --select I --fix src >/dev/null 2>&1; echo "ruff isort exit $?"; "$PY" -m ruff format src 2>&1 | tail -1)
echo "== diff after apply + ruff"
diff -ru "$T/a/src" "$T/b/src" | grep -c '^+[^+]' | sed 's/^/added lines: /'
diff -ru "$T/a/src" "$T/b/src" | grep -c '^-[^-]' | sed 's/^/removed lines: /'
diff -rq "$T/a/src" "$T/b/src" | wc -l | sed 's/^/files changed: /'
echo "== files ruff touched beyond the apply output"
diff -rq "$T/apply_only" "$T/b/src" | sed "s#$T/[a-z_]*/##g" | awk '{print $2}'
echo "== line counts of changed files (wc -l): before after"
diff -rq "$T/a/src" "$T/b/src" | awk '{print $2}' | while read -r f; do
  rel=${f#"$T/a/"}; echo "$(wc -l < "$f") $(wc -l < "$T/b/$rel") $rel"
done | sort -k2 -rn
echo "== ruff check on the result"
(cd "$T/b" && "$PY" -m ruff check src --output-format concise 2>&1 | tail -4)
