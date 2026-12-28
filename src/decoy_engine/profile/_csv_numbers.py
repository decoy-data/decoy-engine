"""The typed CSV read that keeps a long exponent away from the pandas number parser.

pandas guesses the types while it reads, so a cell such as `1e2147483648` cannot be taken out
first (`io.number_text` has the defect). A `LongExponentWatch` sees each piece of the file just
before pandas does, and ends the stream when it finds one. Without such a cell, which is nearly
every file, the read is the plain one. With one, that read is dropped; the file is read once as
text to find the columns, and then typed again with those columns kept as text. The cell is text
that is no number, as `1e400` is in a plain read.

`read(watch, **options)` is one read of the file with those pandas options on top of its own, and
with the watch on the stream when there is one.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import closing
from itertools import islice
from typing import Any

from decoy_engine.io.number_text import LongExponentWatch, shorten_exponent

# Rows of text held at once while the columns are looked for.
TEXT_CHUNK_ROWS = 50_000

Read = Callable[..., Any]
Key = Callable[[str], Any]
Dtype = dict[Any, type[str]] | type[str]


def _in_index(index: Any) -> bool:
    if index.dtype.kind != "O":  # the plain row numbers
        return False
    levels = (index.get_level_values(level) for level in range(index.nlevels))
    return any(shorten_exponent(cell) is not None for level in levels for cell in level)


def text_columns(chunks: Iterable[Any], exact: Collection[str] = (), key: Key = str) -> Dtype:
    """The `dtype` that keeps every column with a long exponent as text.

    `chunks` is the file with every cell as text; `exact` names columns that are read as text
    already; `key` turns a name into what pandas calls the column. Records with more fields than
    the header make pandas use the first fields as an index, which no name can address: with such
    a cell in the index the file is read as text as a whole."""
    found: dict[Any, type[str]] = {}
    indexed = False
    for chunk in chunks:
        indexed = indexed or _in_index(chunk.index)
        for position, name in enumerate(chunk.columns):
            if name in exact or key(name) in found:
                continue
            if any(shorten_exponent(cell) is not None for cell in chunk.iloc[:, position]):
                found[key(name)] = str
    return str if indexed else found


def _again(read: Read, exact: Collection[str], key: Key, text_rows: int | None) -> Any:
    # No converters: pandas warns, with the column name, about a converter plus a dtype.
    text = read(None, dtype=str, converters=None, chunksize=text_rows)
    if text_rows is None:
        return read(None, dtype=text_columns([text], exact, key))
    with closing(text) as chunks:
        dtype = text_columns(chunks, exact, key)
    return read(None, dtype=dtype)


def typed_frame(
    read: Read,
    watch: LongExponentWatch,
    exact: Collection[str] = (),
    key: Key = str,
    text_rows: int | None = TEXT_CHUNK_ROWS,
) -> Any:
    """The frame of `read`, by the second way when `watch` finds a long exponent."""
    if not watch.found:
        try:
            frame = read(watch)
        except Exception:
            if not watch.found:  # else the file was cut, and the second read tells what is wrong
                raise
        else:
            if not watch.found:
                return frame
    return _again(read, exact, key, text_rows)


def typed_chunks(
    read: Read, watch: LongExponentWatch, exact: Collection[str] = (), key: Key = str
) -> Iterator[Any]:
    """`typed_frame` for a chunked read. Chunks already given out held no such cell and stand;
    the second read skips them, so each row comes once."""
    done = 0
    if not watch.found:
        with closing(read(watch)) as chunks:
            while True:
                try:
                    chunk = next(chunks, None)
                except Exception:
                    if not watch.found:
                        raise
                    break
                if watch.found:
                    break
                if chunk is None:
                    return
                yield chunk
                done += 1
    with closing(_again(read, exact, key, TEXT_CHUNK_ROWS)) as chunks:
        yield from islice(chunks, done, None)


__all__ = ["TEXT_CHUNK_ROWS", "Dtype", "text_columns", "typed_chunks", "typed_frame"]
