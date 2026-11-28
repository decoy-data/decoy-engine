"""Static rules that keep every path the isolated driver makes under the run's cleanup ledger.

Four rules, each pure AST over the files it names:

1. Driver modules hold no `ExitStack`, no `.callback(` or `.pop_all(` receiver call and no
   `finalize` call. Those pop an entry before running it, so a cleanup that raises is lost.
2. Driver modules call no removal sink. The ledger and the publication owner remove; the driver
   only records and asks.
3. Driver modules call no direct Arrow writer. The staged-source writers take a stage handle.
4. `_create_level` is called only from `_make` (the caller-owned levels) or as the `create`
   argument of `CleanupLedger.acquire`, so a creation cannot happen before its record.
5. Evidence modules (the reason builders and the sink) run no root predicate on a path. They
   consume the owner's recorded outcome and look at nothing.

The pins are literals here, never read from the module under test.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.sentry.defects import _defect_scan as scan

DRIVER = (
    "execution/_isolated_run.py",
    "execution/_isolated_commit.py",
    "execution/_isolated_common.py",
)
EVIDENCE = ("execution/_isolated_reason.py", "execution/_transactional_sink.py")
PROTECTED_DIR = "fileaccess/_protected_dir.py"

_POPPERS = {"callback", "pop_all", "enter_context"}
_REMOVALS = {"rmtree", "remove_tree", "remove_confirmed", "unlink", "rmdir", "remove"}
_WRITERS = {"write_table", "ParquetWriter", "new_stream", "new_file"}
_ARROW_OWNERS = {"pq", "ipc", "pa"}
_PREDICATES = {"is_dir", "exists", "is_file", "is_symlink", "stat", "lstat", "isdir", "lexists"}


def _name(node: ast.AST) -> str | None:
    """The called name: the attribute (also on a call result such as `Path(p).exists`) or id."""
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _calls(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)]


def _driver_findings(rel: str, tree: ast.Module) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and _name(node) == "ExitStack":
            found.append(f"{rel}:{node.lineno}: ExitStack pops a callback before it runs")
    for call in _calls(tree):
        name = _name(call.func)
        chain = scan.attr_chain(call.func) or []
        where = f"{rel}:{call.lineno}"
        if isinstance(call.func, ast.Attribute) and name in {"callback", "pop_all"}:
            found.append(f"{where}: .{name}() releases a record before its removal is confirmed")
        elif name == "finalize":
            found.append(f"{where}: finalize registers cleanup one statement late")
        elif name in _REMOVALS and chain[:1] != ["ledger"] and "ledger" not in chain:
            found.append(f"{where}: {name}() removes outside the cleanup owner")
        elif name in _WRITERS and len(chain) > 1 and chain[-2] in _ARROW_OWNERS:
            found.append(f"{where}: a direct Arrow writer; use the file-access adapter")
    return found


def _acquire_create_args(tree: ast.Module) -> tuple[set[int], set[str]]:
    """Node ids inside the `create` argument of every `acquire(...)` call, and the names that
    argument names: a callable passed bare, or the factory whose result is passed."""
    inside: set[int] = set()
    names: set[str] = set()
    for call in _calls(tree):
        if _name(call.func) != "acquire":
            continue
        args = list(call.args[1:2]) + [k.value for k in call.keywords if k.arg == "create"]
        for arg in args:
            for node in ast.walk(arg):
                inside.add(id(node))
                if isinstance(node, ast.Name):
                    names.add(node.id)
    return inside, names


def _create_level_findings(rel: str, tree: ast.Module) -> list[str]:
    """`_create_level` runs only in `_make` (caller-owned levels), inside acquire's `create`
    argument, or in a function that argument names (the callback, or its factory)."""
    found: list[str] = []
    inside, names = _acquire_create_args(tree)
    owners = names | {"_make"}

    def walk(node: ast.AST, stack: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            now = stack
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                now = (*stack, child.name)
            if (
                isinstance(child, ast.Call)
                and _name(child.func) == "_create_level"
                and not owners.intersection(stack)
                and id(child) not in inside
            ):
                found.append(f"{rel}:{child.lineno}: _create_level runs outside acquire's create")
            walk(child, now)

    walk(tree, ())
    return found


def _evidence_findings(rel: str, tree: ast.Module) -> list[str]:
    found: list[str] = []
    for call in _calls(tree):
        name = _name(call.func)
        if isinstance(call.func, ast.Attribute) and name in _PREDICATES:
            found.append(f"{rel}:{call.lineno}: .{name}() looks at a path an owner already settled")
    return found


def scan_tree(src: Path) -> list[str]:
    """All findings under `src` (the `decoy_engine` package directory)."""
    found: list[str] = []
    for rel in DRIVER:
        found += _driver_findings(rel, ast.parse((src / rel).read_text(encoding="utf-8")))
    for rel in EVIDENCE:
        found += _evidence_findings(rel, ast.parse((src / rel).read_text(encoding="utf-8")))
    tree = ast.parse((src / PROTECTED_DIR).read_text(encoding="utf-8"))
    return found + _create_level_findings(PROTECTED_DIR, tree)
