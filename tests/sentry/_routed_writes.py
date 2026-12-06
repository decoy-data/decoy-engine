"""The routed-write allowlist for the `private-file-sinks` sentry (plan RATCHET-BURNDOWN BD-E1b).

A private registry row leaves P2 without a baseline entry only when its sink statement is one of
three exact forms, each read together with the one statement just before it in the same list:

H1  `h = open_private(p)` then a Parquet or Arrow writer given the bare name `h`.
H2  a Parquet or Arrow writer given `h` as the first statement of `with open_private(p) as h:`.
C   `t = precreate_private(p)` then `conn.execute(f"COPY ... TO ? ({PRIVATE_COPY})", [t])`,
    one COPY statement with one `?`.

The helper and the option constant are bare names that resolve through imports to the configured
engine names (`RoutedNames`), and the import is the only place in the module that could bind them. Nothing is
searched for across the function, so a rebound name, an attribute handle, an inline helper call and a second
statement in the COPY text are all refused. Named limit: a `?` inside an interpolated SQL part
is not read (DuckDB fails the statement on a parameter count mismatch).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from tests.sentry.fa.resolve import build_import_map, module_name
from tests.sentry.fa.scan import Site

SRC = Path(__file__).parents[2] / "src"
Key = tuple[str, str, str, int]

HANDLE_WRITERS = {
    "pyarrow.parquet.write_table": (1, "where"),
    "pyarrow.parquet.ParquetWriter": (0, "where"),
    "pyarrow.ipc.new_file": (0, "sink"),
    "pyarrow.ipc.new_stream": (0, "sink"),
}
COPY_SINK = "duckdb.connection.execute"
COPY_TARGET = re.compile(r"\bTO\s+\?\s*\($", re.IGNORECASE)
COPY_END = re.compile(r"^\)\s*$")
COPY_WORD = re.compile(r"\bCOPY\b", re.IGNORECASE)
NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


@dataclass(frozen=True)
class RoutedNames:
    """The canonical dotted names the three forms accept."""

    open_private: str
    precreate_private: str
    copy_options: str


_SCRATCH = "decoy_engine.execution.out_of_core._scratch"
ENGINE_NAMES = RoutedNames(
    f"{_SCRATCH}.open_private",
    f"{_SCRATCH}.precreate_private",
    "decoy_engine.execution.out_of_core._duckdb.PRIVATE_COPY",
)
SEEDED_NAMES = RoutedNames(
    "pf.scratch.open_private", "pf.scratch.precreate_private", "pf.duckdb_options.PRIVATE_COPY"
)


@cache
def _parse(text: str) -> ast.Module:
    return ast.parse(text)


def _module_tree(path: Path) -> ast.Module:
    # Keyed by the source text: a path key goes stale when a test reuses a deleted temp dir.
    return _parse(path.read_text(encoding="utf-8"))


def _occurrences(tree: ast.Module, name: str) -> int:
    """How many places in the module could bind `name`. An allowlist, not a list of binding forms.

    Every AST string field equal to `name` counts, so a new syntax (type parameters in 3.12, a
    future target form) counts by default. Only the spellings that cannot bind are skipped: a
    read (`Name` in load context), a string constant, an attribute name, a call keyword, and the
    source name of an aliased import. A wildcard import counts too, because it can supply any name.
    """
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            continue
        if isinstance(node, (ast.Constant, ast.Attribute, ast.keyword)):
            continue
        if isinstance(node, ast.alias):
            count += node.name == "*" or (node.asname or node.name.split(".")[0]) == name
            continue
        for _, value in ast.iter_fields(node):
            values = value if isinstance(value, list) else [value]
            count += sum(1 for v in values if isinstance(v, str) and v == name)
    return count


def _resolves(name: str, expected: str, site: Site, root: Path) -> bool:
    """`name` has one binding in the module, the import of `expected`."""
    scope = site.scope_info.node if site.scope_info is not None else None
    path = root / site.module
    if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    tree = _module_tree(path)
    package = path.name == "__init__.py"
    current = module_name(path, root)
    found = build_import_map(scope.body, current, package).get(name)
    found = found or build_import_map(tree.body, current, package).get(name)
    if found != expected:
        return False
    # The import found above is the only place in the module that could bind the name.
    return _occurrences(tree, name) == 1


def _statement_lists(
    body: list[ast.stmt], owner: ast.stmt | None
) -> Iterable[tuple[list[ast.stmt], ast.stmt | None]]:
    """Every statement list of a function, with its owning statement; never a nested def."""
    yield body, owner
    for stmt in body:
        if isinstance(stmt, NESTED_SCOPES):
            continue
        for field in ("body", "orelse", "finalbody"):
            sub = getattr(stmt, field, None)
            if isinstance(sub, list):
                yield from _statement_lists(sub, stmt)
        for handler in getattr(stmt, "handlers", ()):
            yield from _statement_lists(handler.body, stmt)
        for case in getattr(stmt, "cases", ()):
            yield from _statement_lists(case.body, stmt)


def _sink_statement(
    site: Site,
) -> tuple[list[ast.stmt], ast.stmt | None, int] | None:
    """The statement that holds the sink call as its value, with its list, owner and index."""
    scope = site.scope_info.node if site.scope_info is not None else None
    if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    for stmts, owner in _statement_lists(scope.body, None):
        for index, stmt in enumerate(stmts):
            if isinstance(stmt, (ast.Expr, ast.AnnAssign)) and stmt.value is site.node:
                return stmts, owner, index
            if (
                isinstance(stmt, ast.Assign)
                and stmt.value is site.node
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], (ast.Name, ast.Attribute))
            ):
                return stmts, owner, index
    return None


def _helper_call(node: ast.AST | None, expected: str, site: Site, root: Path) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and _resolves(node.func.id, expected, site, root)
    )


def _assigned_helper(stmt: ast.stmt, expected: str, site: Site, root: Path) -> str | None:
    """`name = helper(...)`: the one bare name the helper's result is bound to."""
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
        and _helper_call(stmt.value, expected, site, root)
    ):
        return stmt.targets[0].id
    return None


def _handle_name(site: Site) -> str | None:
    index, keyword = HANDLE_WRITERS[site.sink]
    arg = next((k.value for k in site.node.keywords if k.arg == keyword), None)
    if arg is None and len(site.node.args) > index:
        arg = site.node.args[index]
    return arg.id if isinstance(arg, ast.Name) else None


def _routed_handle(site: Site, root: Path, names: RoutedNames) -> bool:
    """Forms H1 and H2: the writer gets the handle `open_private` returned, nothing between."""
    handle = _handle_name(site)
    located = _sink_statement(site)
    if handle is None or located is None:
        return False
    stmts, owner, index = located
    if index > 0:
        return _assigned_helper(stmts[index - 1], names.open_private, site, root) == handle
    if not (isinstance(owner, ast.With) and owner.body is stmts and len(owner.items) == 1):
        return False
    item = owner.items[0]
    return (
        _helper_call(item.context_expr, names.open_private, site, root)
        and isinstance(item.optional_vars, ast.Name)
        and item.optional_vars.id == handle
    )


def _copy_text(sql: ast.expr, names: RoutedNames, site: Site, root: Path) -> bool:
    """The f-string is one COPY ending `TO ? ({options})`, with one `?` and no second statement."""
    if not isinstance(sql, ast.JoinedStr) or len(sql.values) < 3:
        return False
    *_, target, options, end = sql.values
    texts = [
        p.value for p in sql.values if isinstance(p, ast.Constant) and isinstance(p.value, str)
    ]
    first = sql.values[0]
    return (
        isinstance(target, ast.Constant)
        and isinstance(target.value, str)
        and COPY_TARGET.search(target.value) is not None
        and isinstance(options, ast.FormattedValue)
        and options.conversion == -1
        and options.format_spec is None
        and isinstance(options.value, ast.Name)
        and _resolves(options.value.id, names.copy_options, site, root)
        and isinstance(end, ast.Constant)
        and isinstance(end.value, str)
        and COPY_END.match(end.value) is not None
        and isinstance(first, ast.Constant)
        and isinstance(first.value, str)
        and first.value.lstrip().upper().startswith("COPY")
        and not any(";" in t for t in texts)
        and len(COPY_WORD.findall("\0".join(texts))) == 1
        and sum(t.count("?") for t in texts) == 1
    )


def _routed_copy(site: Site, root: Path, names: RoutedNames) -> bool:
    """Form C: `target = precreate_private(p)`, then `execute(f"COPY ... TO ? (opts)", [target])`."""
    call = site.node
    located = _sink_statement(site)
    # `scratch_native(conn.execute, sql, params)` is the same call: its SQL and parameters follow
    # the method.
    wrapped = (call.func.id if isinstance(call.func, ast.Name) else "") == "scratch_native"
    args = call.args[1:] if wrapped else call.args
    if located is None or len(args) != 2 or call.keywords:
        return False
    stmts, _owner, index = located
    params = args[1]
    if not (
        index > 0
        and isinstance(stmts[index], ast.Expr)
        and isinstance(params, (ast.List, ast.Tuple))
        and len(params.elts) == 1
        and isinstance(params.elts[0], ast.Name)
    ):
        return False
    created = _assigned_helper(stmts[index - 1], names.precreate_private, site, root)
    return created == params.elts[0].id and _copy_text(args[0], names, site, root)


def is_routed(site: Site, root: Path, names: RoutedNames) -> bool:
    """The write is spelled in one of the three forms that prove a 0600 inode (plan 6.1)."""
    if site.sink == COPY_SINK:
        return _routed_copy(site, root, names)
    return site.sink in HANDLE_WRITERS and _routed_handle(site, root, names)


def routed_keys(
    sites: Iterable[Site], root: Path = SRC, names: RoutedNames = ENGINE_NAMES
) -> frozenset[Key]:
    return frozenset(s.key for s in sites if is_routed(s, root, names))
