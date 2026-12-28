"""Every place that makes a Parquet reader says what it does with `read_as_text`.

A reader made without the argument reads the numbers and drops the user's declaration without a
word. So each call of a reader below in `src` must pass `read_as_text`; a file that the engine
wrote itself passes `()`. Only `io/_read_as_text.py` opens or reads a Parquet source.
Outside it, a Polars scan is left for a source without the setting. It stands where the code has
already found no declaration: under `if not x.read_as_text`, or after an `if x.read_as_text` whose
body returns or raises. A scan before the question, or on its declared side, is a finding.

Calls are found by the shared resolver (`tests/sentry/_call_resolution.py`): the name, an import
alias, a plain re-binding, or an attribute. A function passed on as a value is not followed.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.sentry._call_resolution import resolved_calls

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_READERS = {"LazySource", "ParquetFileSource", "SubsetSource"}
_HOME = "io/_read_as_text.py"
_READS = {
    "ParquetFile",
    "parquet_file",
    "read_memory_parquet",
    "read_parquet",
    "read_parquet_bytes",
    "read_table",
    "read_unique_table",
    "scan_parquet",
}
_SOURCE_LAYERS = ("profile/", "profiling/", "subset/", "io/")


def _calls(tree: ast.AST, targets: set[str]) -> list[ast.Call]:
    return [call for target in sorted(targets) for call in resolved_calls(tree, target)]


def silent_readers(source: str) -> list[int]:
    """Lines that make a reader without saying `read_as_text`. `cls(...)` counts in its class."""
    tree = ast.parse(source)
    calls = _calls(tree, _READERS)
    for owner in ast.walk(tree):
        if isinstance(owner, ast.ClassDef) and owner.name in _READERS:
            calls += resolved_calls(owner, "cls")
    return sorted(c.lineno for c in calls if "read_as_text" not in {k.arg for k in c.keywords})


def _asks(test: ast.expr) -> bool:
    return isinstance(test, ast.Attribute) and test.attr == "read_as_text"


def _leaves(block: list[ast.stmt]) -> bool:
    """The block always returns or raises."""
    last = block[-1] if block else None
    if isinstance(last, ast.With):
        return _leaves(last.body)
    return isinstance(last, (ast.Return, ast.Raise))


def _undeclared(block: list[ast.stmt]) -> Iterator[ast.stmt]:
    """The statements of `block`, at any depth, that run only when no column is declared."""
    for position, stmt in enumerate(block):
        if isinstance(stmt, ast.If):
            negated = isinstance(stmt.test, ast.UnaryOp) and isinstance(stmt.test.op, ast.Not)
            test = stmt.test.operand if isinstance(stmt.test, ast.UnaryOp) else stmt.test
            if _asks(test):
                declared, free = (stmt.orelse, stmt.body) if negated else (stmt.body, stmt.orelse)
                yield from free
                yield from _undeclared(declared)
                if _leaves(declared):
                    yield from block[position + 1 :]
                    return
                continue
        for inner in ("body", "orelse", "finalbody"):
            yield from _undeclared(getattr(stmt, inner, []))
        for handler in getattr(stmt, "handlers", []):
            yield from _undeclared(handler.body)


def _from_memory(call: ast.Call) -> bool:
    return any(resolved_calls(argument, "BufferReader") for argument in call.args)


def unwrapped_reads(source: str) -> list[int]:
    """Lines that open, read or scan a Parquet file themselves, except a scan where the code has
    found no declaration. Bytes the engine holds in memory are no source."""
    tree = ast.parse(source)
    free = {id(node) for stmt in _undeclared(tree.body) for node in ast.walk(stmt)}
    reads = _calls(tree, _READS - {"scan_parquet"})
    reads += [scan for scan in resolved_calls(tree, "scan_parquet") if id(scan) not in free]
    return sorted(call.lineno for call in reads if not _from_memory(call))


def _hits(find: object, only: tuple[str, ...] = ("",)) -> list[str]:
    return [
        f"{rel}:{line}"
        for path in sorted(_SRC.rglob("*.py"))
        if (rel := path.relative_to(_SRC).as_posix()).startswith(only) and rel != _HOME
        for line in find(path.read_text(encoding="utf-8"))  # type: ignore[operator]
    ]


def test_no_reader_is_made_without_the_declaration() -> None:
    assert _hits(silent_readers) == []


def test_no_source_file_is_read_past_the_declaration() -> None:
    assert _hits(unwrapped_reads, _SOURCE_LAYERS) == []


def test_the_sentry_sees_each_form() -> None:
    assert silent_readers("LazySource(path)\n") == [1]
    assert silent_readers("src.LazySource(Path(p), field_key=k)\n") == [1]
    assert silent_readers("SubsetSource(path=p, format=f)\n") == [1]
    assert silent_readers("class ParquetFileSource:\n    def f(cls):\n        return cls(p)\n") == [
        3
    ]
    assert silent_readers("LazySource(path, read_as_text=())\n") == []


@pytest.mark.parametrize("read", sorted(_READS))
def test_the_sentry_sees_each_way_past_the_declaration(read: str) -> None:
    assert unwrapped_reads(f"t = adapter.{read}(handle)\n") == [1]
    held = f"def f(h):\n    t = {read}(h)\n    return cast(t)\n"
    assert unwrapped_reads(held) == [2]


def test_the_sentry_sees_an_import_alias_and_a_re_binding() -> None:
    alias = "from pyarrow.parquet import read_table as rt\ndef f(handle):\n    return rt(handle)\n"
    assert unwrapped_reads(alias) == [3]
    assert unwrapped_reads("rt = pq.read_table\nt = rt(handle)\n") == [2]
    assert silent_readers("from x import LazySource as L\nL(path)\n") == [2]


ASK = "    if self.source.read_as_text:\n"
ASK_NOT = "    if not self.source.read_as_text:\n"
SCAN = "scan_parquet(h)\n"


@pytest.mark.parametrize(
    "body",
    [
        f"{ASK}        return g()\n    return {SCAN}",
        f"{ASK}        with g() as file:\n            return file\n    with h:\n        x = {SCAN}",
        f"{ASK_NOT}        return {SCAN}    return g()\n",
        f"{ASK}        x = g()\n    else:\n        x = {SCAN}",
    ],
)
def test_a_scan_is_free_where_no_column_is_declared(body: str) -> None:
    assert unwrapped_reads(f"def f(self):\n{body}") == []


@pytest.mark.parametrize(
    ("body", "line"),
    [
        (f"    x = {SCAN}{ASK}        return g()\n    return x\n", 2),
        (f"{ASK}        return {SCAN}    return g()\n", 3),
        (f"{ASK}        log()\n    return {SCAN}", 4),
        (f"{ASK_NOT}        return g()\n    return {SCAN}", 4),
        (f"    if self.source.path:\n        return g()\n    return {SCAN}", 4),
        (f"    return {SCAN}", 2),
        (f"{ASK}        return g()\n    return read_unique_table(h)\n", 4),
    ],
)
def test_any_other_scan_is_a_finding(body: str, line: int) -> None:
    assert unwrapped_reads(f"def f(self):\n{body}") == [line]
