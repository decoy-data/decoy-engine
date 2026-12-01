"""F26 E3a-1 (AT-E24): the callers of the descriptor walk are a closed list.

`_rmtree_fd` empties a caller's own root when the caller passes a `proof` marker name. Only the
callers below may do that. The one caller with no proof passes `name=`, so the walker judges its
root. A new caller, or a call that passes neither, fails here.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"
PINNED = {
    ("decoy_engine/fileaccess/_output.py", "_mark_publication_stage"),
    ("decoy_engine/fileaccess/_output.py", "_discard"),
    ("decoy_engine/fileaccess/_scratch.py", "_apply_arena_reclaim"),
    ("decoy_engine/fileaccess/_scratch.py", "ScratchArena.fresh"),
    ("decoy_engine/fileaccess/_scratch.py", "_remove_tree_at"),
}


def _uses(tree: ast.AST, scope: str = "") -> list[tuple[str, ast.AST, ast.Call | None]]:
    """Every reference to `_rmtree_fd` as `(enclosing function, node, call or None)`."""
    found: list[tuple[str, ast.AST, ast.Call | None]] = []
    for node in ast.iter_child_nodes(tree):
        inner = scope
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inner = f"{scope}.{node.name}" if scope else node.name
        found.extend(_uses(node, inner))
        named = (isinstance(node, ast.Name) and node.id == "_rmtree_fd") or (
            isinstance(node, ast.Attribute) and node.attr == "_rmtree_fd"
        )
        if named:
            found.append((scope, node, None))
    for index, (where, node, _) in enumerate(found):
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and call.func is node:
                found[index] = (where, node, call)
    return found


def callers(src: Path) -> tuple[set[tuple[str, str]], list[str]]:
    sites: set[tuple[str, str]] = set()
    problems: list[str] = []
    for path in sorted((src / "decoy_engine").rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        for where, _node, call in _uses(ast.parse(path.read_text(encoding="utf-8"))):
            sites.add((rel, where))
            if call is None:
                continue
            proof = call.args[2] if len(call.args) > 2 else None
            named = any(k.arg == "name" for k in call.keywords)
            literal_none = isinstance(proof, ast.Constant) and proof.value is None
            if (literal_none and not named) or (named and not literal_none):
                problems.append(f"{rel}:{call.lineno} {where}: proof None needs name=, and only it")
    return sites, problems


def test_rmtree_fd_callers_are_pinned() -> None:
    sites, problems = callers(SRC)
    assert sites - {("decoy_engine/fileaccess/_fdtree.py", "")} == PINNED
    assert problems == []


def test_a_new_caller_and_a_missing_name_are_seen(tmp_path: Path) -> None:
    pkg = tmp_path / "decoy_engine"
    pkg.mkdir()
    (pkg / "extra.py").write_text("def go(a, b):\n    _rmtree_fd(a, b, None)\n")
    sites, problems = callers(tmp_path)
    assert ("decoy_engine/extra.py", "go") in sites and len(problems) == 1


def test_every_engine_directory_prefix_is_reserved() -> None:
    """A stage or arena prefix the engine creates is on the walker's reserved list. A new label in
    the registry is reserved by derivation, and a prefix spelled anywhere else fails here."""
    from decoy_engine.fileaccess import _fdtree, _output

    created = {
        *_output.STAGE_PREFIX.values(),
        _fdtree.STAGE_RECLAIM_PREFIX,
        _fdtree.ARENA_PREFIX,
        _fdtree.ARENA_RECLAIM_PREFIX,
        _fdtree.ARENA_PENDING_PREFIX,
    }
    assert created <= set(_fdtree._RESERVED_PREFIXES)
    assert _output.STAGE_PREFIX is _fdtree.STAGE_PREFIX
