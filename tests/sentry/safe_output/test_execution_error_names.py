"""Sentry: an execution error never formats a raw table or column name into its message.

A table or column name is physical data: a file header or a source-map key can be a credential or
a locator. `decoy_engine._execution_error` holds the one rule (`name_text`, `name_repr`,
`names_text`: each name passes `approve_name`, else shows as `<name>`), and `source_location_text`
and `ExecutionError.column` apply it too. This test fails when a message of `ExecutionError` or one
of its subclasses interpolates a name-shaped expression outside those helpers. There is no
allowlist: route the interpolation through a helper.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy_engine"

ERROR_CLASSES = frozenset(
    {
        "ExecutionError",
        "StrategyError",
        "DeclaredCastRouteError",
        "DeclaredCastValueError",
        "QuarantineError",
        "CgroupMappingError",
    }
)
HELPERS = frozenset({"name_text", "name_repr", "names_text"})
# The last identifier of an interpolated expression that names a table or a column.
NAME_IDENTIFIERS = frozenset(
    {
        "table",
        "column",
        "columns",
        "col",
        "col_name",
        "name",
        "names",
        "table_name",
        "undeclared",
        "missing",
        "out_col",
        "ptable",
        "group_by",
        "key_by",
        "anchor",
        "pcol",
    }
)
NAME_SUFFIXES = ("_by", "_table", "_col", "_column", "_columns", "_key_column")


def _last_identifier(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        key = node.slice
        if isinstance(key, ast.Constant) and key.value == "table":
            return "table"
        return _last_identifier(node.value)
    return None


def _is_name_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.BoolOp):
        return any(_is_name_expr(v) for v in node.values)
    if isinstance(node, ast.Attribute) and node.attr == "target":
        return True  # a nested rule's target path names fields
    ident = _last_identifier(node)
    return ident is not None and (ident in NAME_IDENTIFIERS or ident.endswith(NAME_SUFFIXES))


def _class_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


def raw_name_sites(source: str, label: str = "<src>") -> list[str]:
    """One `label:line expression` per name-shaped interpolation outside the three helpers."""
    found: list[str] = []
    for call in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)):
        if _class_name(call) not in ERROR_CLASSES:
            continue
        for kw in call.keywords:
            if kw.arg != "message":
                continue
            for part in ast.walk(kw.value):
                if isinstance(part, ast.FormattedValue) and _is_name_expr(part.value):
                    found.append(f"{label}:{part.value.lineno} {ast.unparse(part.value)}")
    return found


def helper_sites(source: str) -> int:
    count = 0
    for call in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)):
        if _class_name(call) not in ERROR_CLASSES:
            continue
        for kw in call.keywords:
            if kw.arg == "message":
                count += sum(
                    1
                    for p in ast.walk(kw.value)
                    if isinstance(p, ast.Call) and _class_name(p) in HELPERS
                )
    return count


def test_no_execution_error_message_formats_a_raw_name() -> None:
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        found += raw_name_sites(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    assert found == []


def test_the_scan_sees_the_routed_sites() -> None:
    routed = sum(helper_sites(p.read_text(encoding="utf-8")) for p in SRC.rglob("*.py"))
    assert routed > 100


def test_a_raw_name_in_a_message_is_a_finding() -> None:
    source = (
        "def f(table, column, node, batch):\n"
        "    raise ExecutionError(code='c', message=f'table {table!r} column {column}')\n"
        "    raise StrategyError(code='c', strategy='s', message=f'{node.table}.{node.columns}')\n"
        "    raise ExecutionError(code='c', message=f\"{batch['table']} {x.parent_col}\")\n"
    )
    found = raw_name_sites(source)
    assert [s.split(" ", 1)[1] for s in found] == [
        "table",
        "column",
        "node.table",
        "node.columns",
        "batch['table']",
        "x.parent_col",
    ]


def test_a_by_field_and_a_rule_target_are_findings() -> None:
    source = (
        "def f(group_by, rule, key_by):\n"
        "    raise ExecutionError(code='c', message=f'{group_by!r} {rule.target!r} {key_by}')\n"
    )
    assert [s.split(" ", 1)[1] for s in raw_name_sites(source)] == [
        "group_by",
        "rule.target",
        "key_by",
    ]


def test_a_helper_call_a_count_and_a_type_are_not_findings() -> None:
    source = (
        "def f(table, column, n, strategy):\n"
        "    raise ExecutionError(code='c', message=f'{name_repr(table)} {name_text(column)} "
        "{names_text(table)} {n} {strategy!r} {len(table)}')\n"
        "    raise ValueError(f'{table}')\n"
    )
    assert raw_name_sites(source) == []
