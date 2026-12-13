"""Boundary-diff checker for the routing 1.x slices (docs/plans/2026-12-10-routing-1x.md 4.3).

Reads every baseline record file (the two R3 files and each `*baseline*.json` under
`tests/unit/execution/boundary/`), the slice budget and the slice allowlist from git blobs at
`--base` and `--head`, never from the working tree. It lists each scenario and field path that
differs and checks the list against the allowlist and budget. Problems are tagged with a rule
name and carry scenario names and field paths, never a recorded value.

A path is a tuple of segments (keys and list indexes), so `{"a.b": 1}` and `{"a": {"b": 1}}`
differ. A leaf is compared by JSON type and spelling, so `1` and `true` differ and `0.0` and `-0.0`
differ. A baseline is preserved by bytes: a file or record the budget does not open must be
byte-identical, and only the keys a budget line names may change. A pattern is a
tuple of segments where `"*"` is any one segment and a final `"**"` is any rest.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

BOUNDARY_DIR = "tests/unit/execution/boundary"
R3_FILES = (
    "tests/unit/execution/r3_within_route_baseline.json",
    "tests/unit/execution/r3_failure_trace_baseline.json",
)
BUDGETS_PATH = f"{BOUNDARY_DIR}/budgets.py"
ALLOWED_PATH = f"{BOUNDARY_DIR}/allowed_diffs.py"
Path_ = tuple[Any, ...]
_ORDERED_ROOTS = ("warnings", "row_errors")
_TABLE_ROOTS = ("tables", "sink_tables")


class Entry(NamedTuple):
    """One budget or allowlist line. `scenario` is a name or `"*"`; `field` is a pattern."""

    scenario: str
    field: Path_
    kind: str
    reason: str = ""


class FilePair(NamedTuple):
    base: bytes | None
    head: bytes | None


def _tag(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    return type(value).__name__


def leaves(doc: Any, prefix: Path_ = ()) -> dict[Path_, tuple[str, Any]]:
    """Every leaf of a JSON document by segment path, with its type tag. An empty dict or list is
    a leaf, so adding an empty container is a diff. Tuples count as lists."""
    if isinstance(doc, dict) and doc:
        out: dict[Path_, tuple[str, Any]] = {}
        for key, value in doc.items():
            out.update(leaves(value, (*prefix, str(key))))
        return out
    if isinstance(doc, (list, tuple)) and doc:
        out = {}
        for i, value in enumerate(doc):
            out.update(leaves(value, (*prefix, i)))
        return out
    if isinstance(doc, dict):
        return {prefix: ("dict", None)}
    if isinstance(doc, (list, tuple)):
        return {prefix: ("list", None)}
    return {prefix: (_tag(doc), json.dumps(doc, sort_keys=True, default=repr))}


def diff_paths(base: Any, head: Any) -> list[Path_]:
    """Every path whose type or value differs, or that exists on one side only."""
    left, right = leaves(base), leaves(head)
    paths = left.keys() | right.keys()
    return sorted((p for p in paths if left.get(p) != right.get(p)), key=_sort_key)


def _sort_key(path: Path_) -> tuple[tuple[int, str], ...]:
    return tuple((0, f"{s:09d}") if isinstance(s, int) else (1, s) for s in path)


def show(path: Path_) -> str:
    """A readable spelling for messages only; matching never uses it."""
    out = ""
    for seg in path:
        if isinstance(seg, int):
            out += f"[{seg}]"
        elif seg.isidentifier():
            out += f".{seg}" if out else seg
        else:
            out += f"[{json.dumps(seg)}]"
    return out or "<root>"


def _same_segment(pattern: Any, segment: Any) -> bool:
    return pattern == "*" or (type(pattern) is type(segment) and pattern == segment)


def matches(pattern: Path_, path: Path_) -> bool:
    """Literal segment match; `"*"` is one segment and a trailing `"**"` is any rest."""
    if pattern and pattern[-1] == "**":
        head = pattern[:-1]
        return len(path) >= len(head) and all(
            _same_segment(p, s) for p, s in zip(head, path, strict=False)
        )
    return len(pattern) == len(path) and all(
        _same_segment(p, s) for p, s in zip(pattern, path, strict=True)
    )


def _absent_at_base(left: Mapping[Path_, Any], path: Path_) -> bool:
    """True when no base leaf sits at, under or above `path`: the key is new at the head."""
    return not any(k[: len(path)] == path or path[: len(k)] == k for k in left)


def _entry_key(entry_field: Path_, path: Path_) -> Path_:
    """The concrete key an entry opens: its pattern up to a trailing `**`, cut from `path`."""
    width = len(entry_field) - (1 if entry_field and entry_field[-1] == "**" else 0)
    return path[:width]


def _scenario_matches(entry_scenario: str, name: str) -> bool:
    return entry_scenario in ("*", name)


def _is_failure_file(label: str) -> bool:
    return "failure" in Path(label).name


def _canonical(doc: Any) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode()


def _multiset(record: Mapping[str, Any], root: str) -> Counter[str]:
    return Counter(json.dumps(item, sort_keys=True) for item in record.get(root, []) or [])


def _covers(budget_field: Path_, entry_field: Path_) -> bool:
    """A budget pattern covers an entry pattern when everything the entry can match, the budget
    matches: an entry's own `*` needs a budget `*`, and its `**` needs a budget `**`."""
    if entry_field and entry_field[-1] == "**":
        if not (budget_field and budget_field[-1] == "**"):
            return False
        head = entry_field[:-1]
        return len(head) >= len(budget_field) - 1 and matches(budget_field, (*head, "*"))
    return matches(budget_field, entry_field)


def entries_outside_budget(allowlist: Sequence[Entry], budget: Sequence[Entry]) -> list[str]:
    """An entry is inside the budget when a budget line of the same kind covers its field and
    names its scenario (or `"*"`)."""
    return [
        f"entry-outside-budget: {e.scenario} {show(e.field)} {e.kind}"
        for e in allowlist
        if not any(
            b.kind == e.kind
            and _covers(b.field, e.field)
            and (b.scenario == "*" or b.scenario == e.scenario)
            for b in budget
        )
    ]


def _opened(budget: Sequence[Entry], name: str) -> bool:
    return any(_scenario_matches(b.scenario, name) for b in budget)


def _record_bytes(record: Any) -> bytes:
    return json.dumps(record, indent=1, sort_keys=True).encode()


def _parse(raw: bytes | None) -> dict[str, Any]:
    return json.loads(raw) if raw else {}


def check(
    files: Mapping[str, FilePair],
    allowlist: Sequence[Entry],
    budget: Sequence[Entry],
    changed_files: Iterable[str],
) -> list[str]:
    """One problem line per violation. `files` maps each baseline file to its raw bytes at the
    base and at the head."""
    problems = entries_outside_budget(allowlist, budget)
    changed = list(changed_files)
    touches_src = any(f.startswith("src/") for f in changed)
    if touches_src and BUDGETS_PATH in changed:
        problems.append("budget-edit-beside-src: budgets.py changed in a PR that touches src/")
    used = [False] * len(allowlist)
    for label, pair in sorted(files.items()):
        base, head = _parse(pair.base), _parse(pair.head)
        failure = _is_failure_file(label)
        # Canonical bytes make byte identity of an unchanged record follow from equal parsing.
        if pair.head is not None and pair.head != _canonical(head):
            problems.append(f"noncanonical-file: {label}")
        opened = {n for n in base.keys() & head.keys() if _opened(budget, n)}
        if not opened and base.keys() == head.keys() and pair.base != pair.head:
            problems.append(f"file-bytes-changed: {label}")
        for name in sorted(base.keys() & head.keys() - opened):
            if _record_bytes(base[name]) != _record_bytes(head[name]):
                problems.append(f"record-bytes-changed: {name}")
        for name in sorted(base.keys() - head.keys()):
            problems.append(f"deleted-scenario: {name}")
        if touches_src:
            problems.extend(
                f"new-scenario-beside-src: {n}" for n in sorted(head.keys() - base.keys())
            )
        for name in sorted(base.keys() & head.keys()):
            left = leaves(base[name])
            for path in diff_paths(base[name], head[name]):
                hits = [
                    i
                    for i, e in enumerate(allowlist)
                    if _scenario_matches(e.scenario, name) and matches(e.field, path)
                ]
                for i in hits:
                    used[i] = True
                where = f"{name} {show(path)}"
                if not hits:
                    problems.append(f"diff-without-entry: {where}")
                    continue
                kinds = {allowlist[i].kind for i in hits}
                root = path[0]
                if failure and root in ("sink_calls", "published_files"):
                    problems.append(f"never-allowed-sink-diff: {where}")
                if (
                    not failure
                    and root in _TABLE_ROOTS
                    and len(path) > 2
                    and path[2] in ("rows", "schema")
                    and "lane" not in kinds
                ):
                    problems.append(f"never-allowed-table-diff: {where}")
                if kinds == {"rebaseline"}:
                    if touches_src:
                        problems.append(f"rebaseline-beside-src: {where}")
                    # The key comes from the budget line, so a narrower entry cannot pick a new key.
                    keys = [
                        _entry_key(b.field, path)
                        for i in hits
                        for b in budget
                        if b.kind == "rebaseline"
                        and _scenario_matches(b.scenario, name)
                        and _covers(b.field, allowlist[i].field)
                    ]
                    if not keys or not all(_absent_at_base(left, k) for k in keys):
                        problems.append(f"rebaseline-not-an-addition: {where}")
                if "order" in kinds and root in _ORDERED_ROOTS:
                    if _multiset(base[name], root) != _multiset(head[name], root):
                        problems.append(f"order-changes-records: {where}")
    for i, e in enumerate(allowlist):
        if not used[i]:
            problems.append(f"entry-without-diff: {e.scenario} {show(e.field)} {e.kind}")
    return problems


def _run_git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    argv = ["git", "-C", str(root), *args]
    return subprocess.run(argv, capture_output=True, check=False)  # noqa: S603 - fixed argv, no shell


def _git(root: Path, *args: str) -> str:
    done = _run_git(root, *args)
    if done.returncode != 0:
        raise SystemExit(f"git {args[0]} failed: {done.stderr.decode().strip()}")
    return done.stdout.decode()


def _blob(root: Path, rev: str, path: str) -> bytes | None:
    done = _run_git(root, "show", f"{rev}:{path}")
    return done.stdout if done.returncode == 0 else None


def baseline_files(root: Path, base: str, head: str) -> list[str]:
    names = {
        p
        for rev in (base, head)
        for p in _git(root, "ls-tree", "-r", "--name-only", rev, BOUNDARY_DIR).split()
    }
    boundary = {p for p in names if p.endswith(".json") and "baseline" in p}
    return sorted({*R3_FILES, *boundary})


def _load_policy(root: Path, head: str, path: str) -> dict[str, Any]:
    """Run a policy file from its blob in an empty namespace. Policy files are plain data."""
    raw = _blob(root, head, path)
    if raw is None:
        raise SystemExit(f"{path} is missing at {head}")
    namespace: dict[str, Any] = {"__name__": Path(path).stem}
    exec(compile(raw, path, "exec"), namespace)  # noqa: S102 - the named commit's own policy data
    return namespace


def load_slice(root: Path, head: str, slice_id: str) -> tuple[list[Entry], list[Entry]]:
    budgets = _load_policy(root, head, BUDGETS_PATH)["BUDGETS"]
    allowed = _load_policy(root, head, ALLOWED_PATH)
    if slice_id not in budgets:
        raise SystemExit(f"unknown slice {slice_id!r}; budgets.py has {sorted(budgets)}")
    if allowed["SLICE"] != slice_id:
        raise SystemExit(f"allowed_diffs.py is for slice {allowed['SLICE']!r}, not {slice_id!r}")
    return [Entry(*e) for e in allowed["ALLOWED"]], [Entry(*e) for e in budgets[slice_id]]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="merge base commit")
    parser.add_argument("--head", default="HEAD", help="the commit under test")
    parser.add_argument("--slice", required=True, dest="slice_id")
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args(argv)
    root = Path(_git(Path(args.root), "rev-parse", "--show-toplevel").strip())
    allowlist, budget = load_slice(root, args.head, args.slice_id)
    files = {
        label: FilePair(_blob(root, args.base, label), _blob(root, args.head, label))
        for label in baseline_files(root, args.base, args.head)
    }
    changed = _git(root, "diff", "--name-only", args.base, args.head).split()
    problems = check(files, allowlist, budget, changed)
    for line in problems:
        print(line)
    print(f"boundary diff: {len(problems)} problem(s) for slice {args.slice_id}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
