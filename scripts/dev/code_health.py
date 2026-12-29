#!/usr/bin/env python3
"""Code health of `src/`: long functions and long parameter lists. They may not get worse.

Usage:
  code_health.py            print every function over a limit, with its number
  code_health.py --write    set the entries that are due to the live numbers: lower a `max` that is
                            SLACK or more above it, drop an entry that is within its limit now.
                            It never adds an entry or raises a `max`, and keeps the rest of the file.
  code_health.py --record   write the baseline from scratch (the first recording only)

The limits are LIMITS. The baseline `tests/sentry/baselines/code-health.json` lists what is over a
limit today, as `file::qualname::lines` and `file::qualname::params`, with `max` set to the live
number. A second definition of one name in a file is `qualname#2`, in source order.
`tests/sentry/layout/test_code_health.py` reads it: growth over `max` fails at once, a missing or
within-limit entry fails, and a number SLACK or more below `max` fails, so the baseline can only
shrink. A moved or renamed function keeps its entry through the ratchet (`scripts/dev/ratchet_check.py`
pairs the lost and the grown key); nothing in this file tracks moves. File size has its own sentry,
`test_module_size.py`.

After a merge conflict in the baseline, take the larger number for each key, then run
`python3 scripts/dev/code_health.py --write`.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tokenize
from pathlib import Path

LIMITS = {"lines": 100, "params": 12}
# A number this far below its `max` must be lowered. A small edit of a long function needs no
# baseline change, so parallel branches do not conflict there.
SLACK = {"lines": 10, "params": 1}
BASELINE = "tests/sentry/baselines/code-health.json"
SOURCE_ROOT = "src/"
REASON = "over the limit when the code-health ratchet was recorded (2026-12-29); may only shrink"
UNITS = {"lines": "lines", "params": "parameters"}
WHAT = {"lines": "function", "params": "parameter list"}
CONFLICT = (
    "The baseline does not parse. After a merge conflict take the larger number for each key, "
    "then run: python3 scripts/dev/code_health.py --write"
)


def measure_source(text: str, path: str) -> dict[str, int]:
    """The over-limit numbers of one file, as `{key: number}`. A file that does not parse raises."""
    tree = ast.parse(text)
    live: dict[str, int] = {}
    seen: dict[str, int] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = prefix
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                base = f"{prefix}.{child.name}" if prefix else child.name
                seen[base] = seen.get(base, 0) + 1
                name = base if seen[base] == 1 else f"{base}#{seen[base]}"
                if not isinstance(child, ast.ClassDef):
                    args = child.args
                    numbers = {
                        "lines": (child.end_lineno or child.lineno) - child.lineno + 1,
                        "params": len(args.args) + len(args.kwonlyargs) + len(args.posonlyargs),
                    }
                    for bound, number in numbers.items():
                        if number > LIMITS[bound]:
                            live[f"{path}::{name}::{bound}"] = number
            visit(child, name)

    visit(tree, "")
    return live


def measure_tree(root: Path) -> dict[str, int]:
    """The over-limit numbers of every tracked Python file under `src/`."""
    done = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(root), "ls-files", "-z", "--", SOURCE_ROOT],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    live: dict[str, int] = {}
    for rel in sorted(p for p in done.stdout.split("\0") if p.endswith(".py")):
        path = root / rel
        if path.is_file():
            with tokenize.open(path) as handle:  # the declared encoding, a byte-order mark included
                text = handle.read()
            try:
                live.update(measure_source(text, rel))
            except SyntaxError as error:
                raise SyntaxError(f"{rel} cannot be parsed ({error.msg}); fix it first") from error
    return live


def _bound(key: str) -> str:
    return key.rsplit("::", 1)[1]


def findings(live: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """What is wrong when `live` does not fit the baseline `max` numbers. Empty when it fits."""
    out: list[str] = []
    for key in sorted(live):
        bound, number = _bound(key), live[key]
        unit, what, limit = UNITS[bound], WHAT[bound], LIMITS[bound]
        if key not in baseline:
            out.append(
                f"{key}: {number} {unit}, over the limit of {limit}, and not in the baseline. "
                f"Split it: move a step into a named helper. A new {what} stays within {limit} "
                f"{unit}. Do not add an entry."
            )
        elif number > baseline[key]:
            out.append(
                f"{key}: grew from {baseline[key]} to {number} {unit}. A {what} in the baseline "
                f"may not get longer. Take a step out into a helper."
            )
        elif baseline[key] - number >= SLACK[bound]:
            out.append(
                f"{key}: now {number} {unit}, the baseline says {baseline[key]}. "
                f"Set max to {number}: python3 scripts/dev/code_health.py --write"
            )
    for key in sorted(set(baseline) - set(live)):
        out.append(
            f"{key}: within its limit now, or gone. Delete the entry: "
            "python3 scripts/dev/code_health.py --write. "
            "If the code moved or was renamed, rename the key to its new place instead."
        )
    return out


def read_baseline(root: Path) -> dict[str, dict[str, object]]:
    path = root / BASELINE
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("entries", {})


def _load(path: Path) -> dict[str, object]:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError as error:
        raise SystemExit(CONFLICT) from error


def write_baseline(root: Path, live: dict[str, int], *, record: bool) -> int:
    """Write the baseline. Without `record` it touches only what is due: it lowers a `max` that is
    SLACK or more above the live number and drops an entry that is within its limit now. Every other
    entry, and every other top-level key such as a move declaration, stays as it is."""
    path = root / BASELINE
    doc = _load(path)
    entries = dict(doc.get("entries", {}))
    out: dict[str, dict[str, object]] = {}
    for key, number in sorted(live.items()):
        if key in entries:
            entry = dict(entries[key])
            if int(entry["max"]) - number >= SLACK[_bound(key)]:
                entry["max"] = number
            out[key] = entry
        elif record:
            out[key] = {"reason": REASON, "max": number}
    doc = {"sentry_id": "code-health", "created_in": "CODE-HEALTH", **doc, "entries": out}
    path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return len(out)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parents[2]
    live = measure_tree(root)
    if "--write" in args or "--record" in args:
        print(f"{write_baseline(root, live, record='--record' in args)} entries written")
        return 0
    for key in sorted(live):
        print(f"{live[key]:6} {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
