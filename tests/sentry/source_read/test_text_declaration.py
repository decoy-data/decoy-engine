"""Every place that makes a Parquet reader says what it does with `read_as_text`.

A reader made without the argument reads the numbers and drops the user's declaration without a
word. So each call of a reader below in `src` must pass `read_as_text`; a file that the engine
wrote itself passes `()`. The modules that hold these readers open and scan the file. Each such
call hands its result straight to `as_text` or `text_columns` of `decoy_engine.io`, or stands in a
function that first asks for the declaration (`if ... read_as_text`).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_READERS = {"LazySource", "ParquetFileSource", "SubsetSource"}
_CASTS = {"as_text", "text_columns"}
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


def _called(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else None


def silent_readers(source: str) -> list[int]:
    """Lines that make a reader without saying `read_as_text`. `cls(...)` counts in its class."""
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _called(n) in _READERS]
    for owner in ast.walk(tree):
        if isinstance(owner, ast.ClassDef) and owner.name in _READERS:
            calls += [n for n in ast.walk(owner) if isinstance(n, ast.Call) and _called(n) == "cls"]
    return sorted(c.lineno for c in calls if "read_as_text" not in {k.arg for k in c.keywords})


def _asks(function: ast.AST) -> bool:
    """The function branches on the declaration."""
    return any(
        isinstance(part, ast.Attribute) and part.attr == "read_as_text"
        for branch in ast.walk(function)
        if isinstance(branch, ast.If)
        for part in ast.walk(branch.test)
    )


def _from_memory(call: ast.Call) -> bool:
    return any(isinstance(a, ast.Call) and _called(a) == "BufferReader" for a in call.args)


def unwrapped_reads(source: str) -> list[int]:
    """Lines that open, read or scan a Parquet file and lose the declaration: the result goes past
    both casts, and the function never asks. Bytes the engine holds in memory are no source."""
    tree = ast.parse(source)
    known: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _called(node) in _CASTS:
            known |= {id(argument) for argument in node.args}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _asks(node):
            known |= {id(part) for part in ast.walk(node) if _called_scan(part)}
    return sorted(
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and _called(n) in _READS
        and id(n) not in known
        and not _from_memory(n)
    )


def _called_scan(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and _called(node) == "scan_parquet"


def _hits(find: object, only: tuple[str, ...] = ("",)) -> list[str]:
    return [
        f"{rel}:{line}"
        for path in sorted(_SRC.rglob("*.py"))
        if (rel := path.relative_to(_SRC).as_posix()).startswith(only)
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
    assert unwrapped_reads(f"t = as_text(adapter.{read}(handle), cols, name)\n") == []
    assert unwrapped_reads(f"t = text_columns(adapter.{read}(handle), cols, name)\n") == []
    late = f"def f(self):\n    t = {read}(handle)\n    return as_text(t, cols, name)\n"
    assert unwrapped_reads(late) == [2]


def test_only_a_scan_may_follow_a_question_for_the_declaration() -> None:
    asked = "def f(self):\n    if self.source.read_as_text:\n        return g()\n    return %s(h)\n"
    assert unwrapped_reads(asked % "scan_parquet") == []
    assert unwrapped_reads(asked % "read_unique_table") == [4]
    assert unwrapped_reads("def f(self):\n    return scan_parquet(h)\n") == [2]
    other = (
        "def f(self):\n    if self.source.path:\n        return g()\n    return scan_parquet(h)\n"
    )
    assert unwrapped_reads(other) == [4]
