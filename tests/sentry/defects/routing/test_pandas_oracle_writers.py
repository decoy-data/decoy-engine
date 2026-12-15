"""Sentry: only the dispatch witness, the planner and the registry name `PANDAS_ORACLE` (ROA E2).

A plan-derived claim that a column ran on pandas is the defect this slice removes: a column that
is off the native route reports what the adapter observed, never what the plan implies. By AST
over `src/decoy_engine`, the backend word may be named only in the places listed here.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy_engine

ROOT = Path(decoy_engine.__file__).parent
WORD = "pandas_oracle"
NAME = "PANDAS_ORACLE"
# file -> the functions that may name it (None = the whole file).
NAMING_SITES: dict[str, frozenset[str] | None] = {
    "execution/_operator_registry.py": None,
    "execution/pipeline/_route_summary.py": None,
    "execution/work_order/commits.py": frozenset({"WorkOrderRun._note_backend"}),
    "execution/native/_chunked_evidence.py": frozenset({"_planned_backend"}),
}


def _uses(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, enclosing function qualname) of each read of the name or the word."""
    found: list[tuple[int, str]] = []

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = (*scope, child.name)
            hit = (
                (isinstance(child, ast.Name) and child.id == NAME)
                or (isinstance(child, ast.Attribute) and child.attr == NAME)
                or (isinstance(child, ast.Constant) and child.value == WORD)
            )
            # A docstring or an `__all__` entry only mentions the word.
            if hit and not _is_prose(node, child):
                found.append((child.lineno, ".".join(inner)))
            walk(child, inner)

    def _is_prose(parent: ast.AST, child: ast.AST) -> bool:
        if not isinstance(child, ast.Constant):
            return False
        return isinstance(parent, ast.Expr | ast.List | ast.Tuple | ast.Set)

    walk(tree, ())
    return found


def test_pandas_oracle_is_named_only_where_it_is_observed_or_planned() -> None:
    bad: list[str] = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        allowed = NAMING_SITES.get(rel, frozenset())
        for line, scope in _uses(ast.parse(path.read_text(encoding="utf-8"))):
            if rel in NAMING_SITES and allowed is None:
                continue
            if allowed is not None and scope in allowed:
                continue
            bad.append(f"{rel}:{line} in {scope or '<module>'}")
    assert not bad, "PANDAS_ORACLE named outside the observed or planned sites:\n" + "\n".join(bad)
