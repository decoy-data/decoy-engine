"""Every place that makes a Parquet reader says what it does with `read_as_text`.

A reader made without the argument reads the numbers and drops the user's declaration without a
word. So each call of a reader below in `src` must pass `read_as_text`; a file that the engine
wrote itself passes `()`. A Parquet file is opened only in the modules that hold these readers,
and each of them opens it through `as_text` of `io/_read_as_text.py`.
"""

from __future__ import annotations

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_READERS = {"LazySource", "ParquetFileSource", "SubsetSource"}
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


def unwrapped_opens(source: str) -> list[int]:
    """Lines that open a source file and do not hand the open file straight to `as_text`, unless
    the read only counts rows or learns how to open the file."""
    tree = ast.parse(source)
    wrapped = {
        id(argument)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and _called(call) == "as_text"
        for argument in call.args
    }
    return sorted(
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and _called(n) == "parquet_file" and id(n) not in wrapped
    )


def _hits(find: object, only: tuple[str, ...] = ("",)) -> list[str]:
    return [
        f"{rel}:{line}"
        for path in sorted(_SRC.rglob("*.py"))
        if (rel := path.relative_to(_SRC).as_posix()).startswith(only)
        for line in find(path.read_text(encoding="utf-8"))  # type: ignore[operator]
    ]


def test_no_reader_is_made_without_the_declaration() -> None:
    assert _hits(silent_readers) == []


def test_no_source_file_is_opened_past_the_declaration() -> None:
    assert _hits(unwrapped_opens, _SOURCE_LAYERS) == []


def test_the_sentry_sees_each_form() -> None:
    assert silent_readers("LazySource(path)\n") == [1]
    assert silent_readers("src.LazySource(Path(p), field_key=k)\n") == [1]
    assert silent_readers("SubsetSource(path=p, format=f)\n") == [1]
    assert silent_readers("class ParquetFileSource:\n    def f(cls):\n        return cls(p)\n") == [
        3
    ]
    assert silent_readers("LazySource(path, read_as_text=())\n") == []
    assert unwrapped_opens("pf = arrow_adapter.parquet_file(handle)\n") == [1]
    assert unwrapped_opens("pf = as_text(arrow_adapter.parquet_file(handle), cols, t)\n") == []
