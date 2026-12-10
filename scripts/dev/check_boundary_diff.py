"""Boundary-diff checker for the routing 1.x slices (docs/plans/2026-12-10-routing-1x.md 4.3).

Reads every baseline record file (the two R3 files and each `*baseline*.json` under
`tests/unit/execution/boundary/`) at a base commit and in the working tree, lists each
scenario and field path that differs, and checks the list against the slice's allowlist
(`allowed_diffs.py`) and budget (`budgets.py`). Problems are tagged with a rule name and
carry scenario names and field paths, never a recorded value.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

BOUNDARY_DIR = "tests/unit/execution/boundary"
R3_FILES = (
    "tests/unit/execution/r3_within_route_baseline.json",
    "tests/unit/execution/r3_failure_trace_baseline.json",
)
BUDGETS_PATH = f"{BOUNDARY_DIR}/budgets.py"
_TABLE_BODY = re.compile(r"^(sink_)?tables\.[^.\[]+\.(rows|schema)")
_ORDERED_ROOTS = ("warnings", "row_errors")
_MISSING = object()


def flatten(doc: Any, prefix: str = "") -> dict[str, Any]:
    """Leaf paths of a JSON document: `a.b` for keys, `a[2]` for list items. An empty dict or
    list is a leaf, so adding an empty container shows up as a diff."""
    if isinstance(doc, dict) and doc:
        out: dict[str, Any] = {}
        for key, value in doc.items():
            out.update(flatten(value, f"{prefix}.{key}" if prefix else str(key)))
        return out
    if isinstance(doc, list) and doc:
        out = {}
        for i, value in enumerate(doc):
            out.update(flatten(value, f"{prefix}[{i}]"))
        return out
    return {prefix: doc}


def diff_paths(base: Any, head: Any) -> list[str]:
    """Every leaf path whose value differs between two records, or exists on one side only."""
    left, right = flatten(base), flatten(head)
    return sorted(
        p for p in left.keys() | right.keys() if left.get(p, _MISSING) != right.get(p, _MISSING)
    )


def matches(pattern: str, value: str) -> bool:
    return fnmatchcase(value, pattern)


def _root(path: str) -> str:
    return re.split(r"[.\[]", path, maxsplit=1)[0]


def _is_failure_file(label: str) -> bool:
    return "failure" in Path(label).name


def _multiset(record: Mapping[str, Any], root: str) -> Counter[str]:
    return Counter(json.dumps(item, sort_keys=True) for item in record.get(root, []) or [])


def check(
    docs: Mapping[str, tuple[Mapping[str, Any], Mapping[str, Any]]],
    allowlist: Sequence[Any],
    budget: Sequence[Any],
    changed_files: Iterable[str],
) -> list[str]:
    """`docs` maps a baseline file to its (base, head) scenario records. Entries need
    `.scenario`, `.field`, `.kind`. Returns one problem line per violation."""
    problems: list[str] = []
    changed = list(changed_files)
    touches_src = any(f.startswith("src/") for f in changed)
    if touches_src and BUDGETS_PATH in changed:
        problems.append("budget-edit-beside-src: budgets.py changed in a PR that touches src/")
    used = [False] * len(allowlist)
    for label, (base, head) in sorted(docs.items()):
        failure = _is_failure_file(label)
        for name in sorted(base.keys() - head.keys()):
            problems.append(f"deleted-scenario: {name}")
        if touches_src:
            problems.extend(
                f"new-scenario-beside-src: {n}" for n in sorted(head.keys() - base.keys())
            )
        for name in sorted(base.keys() & head.keys()):
            for path in diff_paths(base[name], head[name]):
                hits = [
                    i
                    for i, e in enumerate(allowlist)
                    if matches(e.scenario, name) and matches(e.field, path)
                ]
                for i in hits:
                    used[i] = True
                where = f"{name} {path}"
                if not hits:
                    problems.append(f"diff-without-entry: {where}")
                    continue
                kinds = {allowlist[i].kind for i in hits}
                if failure and _root(path) in ("sink_calls", "published_files"):
                    problems.append(f"never-allowed-sink-diff: {where}")
                if not failure and _TABLE_BODY.match(path) and "lane" not in kinds:
                    problems.append(f"never-allowed-table-diff: {where}")
                if "order" in kinds and _root(path) in _ORDERED_ROOTS:
                    root = _root(path)
                    if _multiset(base[name], root) != _multiset(head[name], root):
                        problems.append(f"order-changes-records: {where}")
    for i, e in enumerate(allowlist):
        if not used[i]:
            problems.append(f"entry-without-diff: {e.scenario} {e.field} {e.kind}")
        if not any(
            b.kind == e.kind and matches(b.scenario, e.scenario) and matches(b.field, e.field)
            for b in budget
        ):
            problems.append(f"entry-outside-budget: {e.scenario} {e.field} {e.kind}")
    return problems


def _run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    argv = ["git", "-C", str(root), *args]
    return subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - fixed argv, no shell


def _git(root: Path, *args: str) -> str:
    done = _run_git(root, *args)
    if done.returncode != 0:
        raise SystemExit(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def _show(root: Path, base: str, path: str) -> dict[str, Any]:
    done = _run_git(root, "show", f"{base}:{path}")
    return json.loads(done.stdout) if done.returncode == 0 else {}


def baseline_files(root: Path, base: str) -> list[str]:
    at_base = _git(root, "ls-tree", "-r", "--name-only", base, BOUNDARY_DIR).split()
    here = [str(p.relative_to(root)) for p in (root / BOUNDARY_DIR).glob("*baseline*.json")]
    boundary = {p for p in (*at_base, *here) if p.endswith(".json") and "baseline" in p}
    return sorted({*R3_FILES, *boundary})


def changed_files(root: Path, base: str) -> list[str]:
    tracked = _git(root, "diff", "--name-only", base).split()
    untracked = _git(root, "ls-files", "--others", "--exclude-standard").split()
    return sorted({*tracked, *untracked})


def _slice_entries(root: Path, slice_id: str) -> tuple[list[Any], list[Any]]:
    sys.path.insert(0, str(root))
    budgets = importlib.import_module("tests.unit.execution.boundary.budgets")
    allowed = importlib.import_module("tests.unit.execution.boundary.allowed_diffs")
    if slice_id not in budgets.BUDGETS:
        raise SystemExit(f"unknown slice {slice_id!r}; budgets.py has {sorted(budgets.BUDGETS)}")
    return list(allowed.ALLOWED), list(budgets.BUDGETS[slice_id])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="merge base commit")
    parser.add_argument("--slice", required=True, dest="slice_id")
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args(argv)
    root = Path(_git(Path(args.root), "rev-parse", "--show-toplevel").strip())
    allowlist, budget = _slice_entries(root, args.slice_id)
    docs = {}
    for label in baseline_files(root, args.base):
        path = root / label
        head = json.loads(path.read_text()) if path.exists() else {}
        docs[label] = (_show(root, args.base, label), head)
    problems = check(docs, allowlist, budget, changed_files(root, args.base))
    for line in problems:
        print(line)
    print(f"boundary diff: {len(problems)} problem(s) for slice {args.slice_id}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
