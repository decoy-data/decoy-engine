"""A route opens its declared cast run only through `open_gated_cast_run`, which hands it to the
post-scan gate. The gate re-reads a run's raw sources, and without the cast run it compares source
text with typed output."""

from __future__ import annotations

import ast
from pathlib import Path

EXECUTION = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "execution"
HELPER = "pipeline/post_scan/_gate.py::open_gated_cast_run"
# Types one table's columns for its transforms to read; no route runs on it.
TYPED_VIEW = "_transforms_table.py::_source_columns"


def _openers(source: str) -> list[str]:
    """The functions of `source` that call `open_cast_run` or build a `DeclaredCastRun`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for call in ast.walk(node):
                func = getattr(call, "func", None)
                name = getattr(func, "id", getattr(func, "attr", None))
                if isinstance(call, ast.Call) and name in {"open_cast_run", "DeclaredCastRun"}:
                    found.append(node.name)
    return found


def test_only_the_helper_opens_a_cast_run_in_execution() -> None:
    openers = {
        f"{path.relative_to(EXECUTION).as_posix()}::{name}"
        for path in EXECUTION.rglob("*.py")
        for name in _openers(path.read_text(encoding="utf-8"))
    }

    assert openers == {HELPER, TYPED_VIEW}


def test_the_search_sees_both_ways_of_opening() -> None:
    assert _openers("def a():\n    open_cast_run(p, r)\n") == ["a"]
    assert _openers("def b():\n    boundary.DeclaredCastRun(p)\n") == ["b"]
