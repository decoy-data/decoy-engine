"""A route opens its declared cast run only through `open_gated_cast_run`, which hands it to the
post-scan gate, and the gate reads a source only through `GateSources`. The gate compares an
output with its source typed as the route typed it; either hole compares text with typed values."""

from __future__ import annotations

import ast
from pathlib import Path

from tests.sentry._call_resolution import resolved_call_scopes

EXECUTION = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "execution"
OPENERS = ("open_cast_run", "DeclaredCastRun")
HELPER = "pipeline/post_scan/_gate.py::open_gated_cast_run"
# Types one table's columns for its transforms to read; no route runs on it.
TYPED_VIEW = "_transforms_table.py::_source_columns"
GATE = EXECUTION / "pipeline" / "post_scan"
SOURCE_READS = ("from_lazy", "materialize_source", "with_cast", "cast_batch", "reread")


def _scopes(source: str, names: tuple[str, ...]) -> list[str]:
    tree = ast.parse(source)
    return [scope for name in names for scope in resolved_call_scopes(tree, name)]


def test_only_the_helper_opens_a_cast_run_in_execution() -> None:
    openers = {
        f"{path.relative_to(EXECUTION).as_posix()}::{scope}"
        for path in EXECUTION.rglob("*.py")
        for scope in _scopes(path.read_text(encoding="utf-8"), OPENERS)
    }

    assert openers == {HELPER, TYPED_VIEW}


def test_the_gate_reads_a_source_in_one_module() -> None:
    readers = {
        path.name
        for path in GATE.glob("*.py")
        if _scopes(path.read_text(encoding="utf-8"), SOURCE_READS)
    }

    assert readers == {"_sources.py"}


def _asks_a_column_for_nulls(source: str) -> bool:
    return any(
        isinstance(node, ast.Attribute) and node.attr == "null_count"
        for node in ast.walk(ast.parse(source))
    )


def test_the_gate_asks_for_nulls_in_one_module() -> None:
    readers = {
        path.name
        for path in GATE.glob("*.py")
        if _asks_a_column_for_nulls(path.read_text(encoding="utf-8"))
    }

    assert readers == {"_sources.py"}
    assert _asks_a_column_for_nulls("sources[name].column(c).null_count")


def test_the_search_follows_an_alias() -> None:
    factory = "from decoy_engine.declared_casting import open_cast_run as start\n"
    assert _scopes(factory + "def a():\n    start(p, r)\n", OPENERS) == ["a"]
    boundary = "from decoy_engine.declared_casting import DeclaredCastRun as Run\n"
    assert _scopes(boundary + "def b():\n    Run(p)\n", OPENERS) == ["b"]
