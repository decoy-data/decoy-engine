"""Sentry: an Arrow reader reaches DuckDB only through `register_stream`.

DuckDB scans a registered `RecordBatchReader` through a `pyarrow.dataset` scanner that reads ahead
on background threads, outside `memory_limit`, so a file staged to bound memory is loaded into it
anyway. Passing a reader or a dataset scanner to `conn.register` or `conn.from_arrow` therefore
fails here, whether called directly or through a wrapper such as
`scratch_native(conn.register, ...)`. The C stream is taken in one function only, because that
function also types the reader's failures.

A reader is recognised by the call that makes it (as an attribute, or by the name it was imported
under), by a name bound to one in the same function (assignment, `with ... as`), or by its
annotation.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.sentry._call_resolution import local_names

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"

OWNER = ("execution/out_of_core/_duckdb.py", "register_stream")
_SINKS = frozenset({"register", "from_arrow"})
_READER_TYPES = frozenset({"RecordBatchReader", "Scanner"})
_READER_CALLS = frozenset(
    {
        "fetch_record_batch",
        "open_reader",
        "open_stream",
        "scanner",
        "to_arrow_reader",
        "to_reader",
    }
)
# Marks a module-level name for a reader factory, beside the names bound to readers.
_FACTORY = "factory:"
_C_STREAM = "__arrow_c_stream__"
_Function = ast.FunctionDef | ast.AsyncFunctionDef


def _names_reader_type(node: ast.AST | None) -> bool:
    if node is None:
        return False
    return any(
        (isinstance(n, ast.Attribute) and n.attr in _READER_TYPES)
        or (isinstance(n, ast.Name) and n.id in _READER_TYPES)
        or (isinstance(n, ast.Constant) and any(t in str(n.value) for t in _READER_TYPES))
        for n in ast.walk(node)
    )


def _is_reader(node: ast.AST, bound: set[str]) -> bool:
    """`node` is, or picks between, readers. A call on or over a reader is not one unless named."""
    if isinstance(node, ast.Name):
        return node.id in bound
    if isinstance(node, ast.IfExp):
        return _is_reader(node.body, bound) or _is_reader(node.orelse, bound)
    if isinstance(node, ast.BoolOp):
        return any(_is_reader(v, bound) for v in node.values)
    if isinstance(node, ast.NamedExpr):
        return _is_reader(node.value, bound)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            of_alias = isinstance(func.value, ast.Name) and _FACTORY + func.value.id in bound
            # RecordBatchReader.from_batches(...)
            made_by_type = of_alias or _names_reader_type(func.value)
            return made_by_type or func.attr in _READER_CALLS
        if isinstance(func, ast.Name) and _FACTORY + func.id in bound:
            return True
        if any(isinstance(a, ast.Name) and _FACTORY + a.id in bound for a in node.args):
            return True
        wrapped = [a for a in node.args if isinstance(a, ast.Attribute)]  # wrapper(x.to_reader)
        return any(a.attr in _READER_CALLS or _names_reader_type(a.value) for a in wrapped)
    return False


def _own_nodes(scope: ast.AST) -> list[ast.AST]:
    """The nodes of `scope`, not those of a function nested in it."""
    out: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        out.append(node)
        if not isinstance(node, _Function):
            stack.extend(ast.iter_child_nodes(node))
    return out


def _bound_readers(scope: ast.AST, nodes: list[ast.AST], outer: set[str]) -> set[str]:
    bound = set(outer)
    if isinstance(scope, _Function):
        every = [*scope.args.posonlyargs, *scope.args.args, *scope.args.kwonlyargs]
        bound |= {a.arg for a in every if _names_reader_type(a.annotation)}
    pairs: list[tuple[ast.AST, ast.AST]] = []
    for node in nodes:
        if isinstance(node, ast.Assign):
            pairs += [(t, node.value) for t in node.targets]
        elif isinstance(node, ast.NamedExpr):
            pairs.append((node.target, node.value))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            pairs.append((node.optional_vars, node.context_expr))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if _names_reader_type(node.annotation):
                bound.add(node.target.id)
            elif node.value is not None:
                pairs.append((node.target, node.value))
    while True:  # `a = reader; b = a`, in any order of the walk
        new = {t.id for t, v in pairs if isinstance(t, ast.Name) and _is_reader(v, bound)} - bound
        if not new:
            return bound
        bound |= new


def _violations(scope: ast.AST, name: str, outer: set[str]) -> list[tuple[str, str]]:
    nodes = _own_nodes(scope)
    bound = _bound_readers(scope, nodes, outer)
    sinks = {
        t.id
        for n in nodes
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Attribute)
        if n.value.attr in _SINKS
        for t in n.targets
        if isinstance(t, ast.Name)
    }

    def is_sink(node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in sinks
        return isinstance(node, ast.Attribute) and node.attr in _SINKS

    found = []
    for node in nodes:
        if isinstance(node, _Function):
            found += _violations(node, node.name, bound)
        elif isinstance(node, ast.Attribute) and node.attr == _C_STREAM:
            found.append((name, "takes the C stream"))
        elif isinstance(node, ast.Call) and (is_sink(node.func) or any(map(is_sink, node.args))):
            given = [*node.args, *(k.value for k in node.keywords)]
            if any(_is_reader(a, bound) for a in given):
                found.append((name, "registers a reader"))
    return found


def reader_registrations(root: Path) -> list[tuple[str, str, str]]:
    out = []
    for path in sorted(root.rglob("*.py")):
        module = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        factories = {
            _FACTORY + name
            for target in _READER_CALLS | _READER_TYPES
            for name in local_names(tree, target)
        }
        out += [(module, *v) for v in _violations(tree, "<module>", factories)]
    return out


def test_a_reader_reaches_duckdb_only_through_register_stream() -> None:
    assert reader_registrations(SRC) == [(*OWNER, "takes the C stream")], (
        "use execution.out_of_core._duckdb.register_stream"
    )


@pytest.mark.parametrize(
    "body",
    [
        "conn.register('t', pa.RecordBatchReader.from_batches(s, b))",
        "r = pa.RecordBatchReader.from_batches(s, b)\n    conn.register('t', r)",
        "r = pa.RecordBatchReader.from_batches(s, b)\n    scratch_native(conn.register, 't', r)",
        "r = table.to_reader()\n    q = r\n    conn.register('t', q)",
        "conn.register(view_name='t', python_object=table.to_reader())",
        "with keys.open_reader() as r:\n        self._conn.register('t', r)",
        "with pa.ipc.open_stream(f) as r:\n        conn.from_arrow(r)",
        "r = scratch_native(cur.to_arrow_reader, 10)\n    conn.register('t', r)",
        "put = conn.register\n    put('t', table.to_reader())",
        "conn.register('t', ds.Scanner.from_batches(b))",
        "conn.register('t', table if small else table.to_reader())",
        "conn.register('t', table.to_reader().__arrow_c_stream__())",
        "r = table.to_reader()\n    def inner():\n        conn.register('t', r)",
    ],
)
def test_the_scan_flags_each_form(tmp_path: Path, body: str) -> None:
    (tmp_path / "seed.py").write_text(f"def f(conn):\n    {body}\n", encoding="utf-8")
    assert reader_registrations(tmp_path), body


@pytest.mark.parametrize(
    "source",
    [
        "from pyarrow.ipc import open_stream\n"
        "def f(conn, src):\n    with open_stream(src) as r:\n        conn.register('t', r)\n",
        "from pyarrow.ipc import open_stream as opened\n"
        "def f(conn, src):\n    conn.register('t', opened(src))\n",
        "from pyarrow import RecordBatchReader as Rows\n"
        "def f(conn, s, b):\n    r = Rows.from_batches(s, b)\n    conn.register('t', r)\n",
    ],
)
def test_the_scan_follows_a_direct_import(tmp_path: Path, source: str) -> None:
    (tmp_path / "seed.py").write_text(source, encoding="utf-8")
    assert reader_registrations(tmp_path) == [("seed.py", "f", "registers a reader")]


def test_the_scan_follows_a_parameter_annotation(tmp_path: Path) -> None:
    seed = "def f(conn, r: 'pa.RecordBatchReader'):\n    conn.register('t', r)\n"
    (tmp_path / "seed.py").write_text(seed, encoding="utf-8")
    assert reader_registrations(tmp_path) == [("seed.py", "f", "registers a reader")]


@pytest.mark.parametrize(
    "body",
    [
        "conn.register('t', pa.Table.from_batches([b]))",
        "conn.register('t', table.to_reader().read_all())",
        "registry.register(provider)",
        "with register_stream(conn, 't', table.to_reader()):\n        pass",
    ],
)
def test_the_scan_passes_a_table_and_the_helper(tmp_path: Path, body: str) -> None:
    (tmp_path / "seed.py").write_text(f"def f(conn):\n    {body}\n", encoding="utf-8")
    assert reader_registrations(tmp_path) == []
