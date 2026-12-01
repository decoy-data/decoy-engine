"""Sentry A (S5a-1b): one admitting function names every schema in the declaration gate.

In `profile/_declared_columns.py`, `arrow_columns` is called only inside `_admitted_columns`, and
`_admitted_columns` calls `check_source_schema` before it. So every schema the gate names (a
descriptor footer, a resident table, a declared loader schema, a loader result, a `source_schema`,
the first chunk and every later chunk) passes the source date schema rules first. A seeded direct
`arrow_columns(schema)` call in any other function of a copy of the module fails the sentry.
Import aliases and plain re-bindings are resolved.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.sentry._call_resolution import resolved_call_scopes, resolved_calls

MODULE = Path(__file__).parents[3] / "src" / "decoy_engine" / "profile" / "_declared_columns.py"
ADMITTING = "_admitted_columns"


def _tree() -> ast.Module:
    return ast.parse(MODULE.read_text(encoding="utf-8"))


def _scopes(tree: ast.AST, target: str) -> list[str]:
    return resolved_call_scopes(tree, target)


def _admitting_function(tree: ast.AST) -> ast.FunctionDef:
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == ADMITTING)


def _first_line(func: ast.FunctionDef, target: str) -> int:
    return min(call.lineno for call in resolved_calls(func, target))


def test_arrow_columns_is_named_only_inside_the_admitting_function() -> None:
    assert _scopes(_tree(), "arrow_columns") == [ADMITTING]


def test_the_admitting_function_checks_the_schema_before_it_names_it() -> None:
    func = _admitting_function(_tree())
    assert _first_line(func, "check_source_schema") < _first_line(func, "arrow_columns")


def test_a_direct_arrow_columns_call_elsewhere_fails_the_sentry() -> None:
    source = MODULE.read_text(encoding="utf-8")
    seeded = source + "\n\ndef _bypass(schema):\n    return arrow_columns(schema)\n"
    assert _scopes(ast.parse(seeded), "arrow_columns") == [ADMITTING, "_bypass"]


def test_an_aliased_direct_call_is_seen() -> None:
    source = MODULE.read_text(encoding="utf-8")
    seeded = (
        source
        + "\n\nfrom decoy_engine._pandas_meta import arrow_columns as _names\n"
        + "\n\ndef _bypass(schema):\n    return _names(schema)\n"
    )
    assert "_bypass" in _scopes(ast.parse(seeded), "arrow_columns")


def test_naming_before_the_check_fails_the_order_rule() -> None:
    tree = _tree()
    func = _admitting_function(tree)
    func.body = list(reversed(func.body))
    seeded = ast.parse(ast.unparse(tree))
    swapped = _admitting_function(seeded)
    assert _first_line(swapped, "check_source_schema") > _first_line(swapped, "arrow_columns")
