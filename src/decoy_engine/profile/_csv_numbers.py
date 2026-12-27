"""The typed CSV read that keeps a long exponent away from the pandas number parser.

pandas guesses the types while it reads, so a cell such as `1e2147483648` cannot be taken out
first (`io.number_text` has the defect). A `LongExponentWatch` sees the same bytes just before
pandas does. Without such a cell, which is nearly every file, the read is the plain one. With
one, the read stops before pandas converts that part; the file is read once as text to find the
columns, and then typed again with those columns kept as text. The cell is text that is no number,
as `1e400` is in a plain read.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import closing
from itertools import islice
from typing import Any

from decoy_engine.io.number_text import LongExponentFound, shorten_exponent

# Rows of text held at once while the columns are looked for.
TEXT_CHUNK_ROWS = 50_000

Dtype = dict[str, type[str]] | type[str]


def text_columns(chunks: Iterable[Any], exact: Collection[str] = ()) -> Dtype:
    """The `dtype` that keeps every column with a long exponent as text.

    `chunks` is the file with every cell as text; `exact` names columns that are read as text
    already. Records with more fields than the header make pandas use the first field as an index,
    which no name can address: that file is read as text as a whole."""
    found: dict[str, type[str]] = {}
    indexed = False
    for chunk in chunks:
        indexed = indexed or chunk.index.dtype.kind == "O"
        for position, name in enumerate(chunk.columns):
            if name in found or name in exact:
                continue
            if any(shorten_exponent(cell) is not None for cell in chunk.iloc[:, position]):
                found[name] = str
    return str if indexed else found


def typed_frame(
    first: Callable[[], Any],
    text: Callable[[], Iterable[Any]],
    again: Callable[[Dtype], Any],
    *,
    exact: Collection[str] = (),
) -> Any:
    """`first()`, or the read by column when its watch finds a long exponent."""
    try:
        return first()
    except LongExponentFound:
        pass
    return again(text_columns(text(), exact))


def typed_chunks(
    first: Callable[[], Iterator[Any]],
    text: Callable[[], Iterable[Any]],
    again: Callable[[Dtype], Iterator[Any]],
    *,
    exact: Collection[str] = (),
) -> Iterator[Any]:
    """`typed_frame` for a chunked read. Chunks already given out held no such cell and stand;
    the second read skips them, so each row comes once."""
    done = 0
    try:
        with closing(first()) as chunks:  # type: ignore[type-var]
            for chunk in chunks:
                yield chunk
                done += 1
            return
    except LongExponentFound:
        pass
    with closing(again(text_columns(text(), exact))) as chunks:  # type: ignore[type-var]
        yield from islice(chunks, done, None)


__all__ = ["TEXT_CHUNK_ROWS", "Dtype", "text_columns", "typed_chunks", "typed_frame"]
