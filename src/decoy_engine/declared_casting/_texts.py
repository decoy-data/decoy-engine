"""The source text of the typed columns a run casts, kept from the read just before the cast.

A caller asks for it when it will compare published values with what was written in the source:
the cast replaces the text, and a loader cannot be asked to read again. Only declared columns that
are neither strings nor rendered with an output format are kept, and only the rows the cast kept.
A run that streams its output keeps none: its check reads the text again in batches."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import pyarrow as pa

from decoy_engine._arrow_types import holds_text_or_view


class SourceTexts:
    """`columns` maps each table to the columns whose text to keep. `chunks` keeps the text of a
    table cast chunk by chunk too; without it only a table cast whole keeps its text."""

    def __init__(self, columns: Mapping[str, Sequence[str]], *, chunks: bool) -> None:
        self.whole = chunks
        self._columns = {t: tuple(c) for t, c in columns.items() if c}
        self._parts: dict[str, list[pa.Table]] = {}
        self._rows: dict[str, list[int]] = {}

    def keep(self, table: str, src: pa.Table, offset: int, dropped: Sequence[int]) -> None:
        """One batch of `table` as read: `offset` is the absolute row of its first row and
        `dropped` the indices within it that the cast removed."""
        names = [c for c in self._columns.get(table, ()) if c in src.column_names]
        if not (names and self.whole):
            return
        gone = set(dropped)
        rows = [i for i in range(src.num_rows) if i not in gone]
        part = src.select(names)
        self._parts.setdefault(table, []).append(
            part if not gone else part.take(pa.array(rows, pa.int64()))
        )
        self._rows.setdefault(table, []).extend(offset + i for i in rows)

    def take(self, removed: Callable[[str, int], bool]) -> dict[str, pa.Table]:
        """Each table's kept text, in row order, without the rows `removed` names since. The
        text is let go here: the check that takes it is the last to read it."""
        found: dict[str, pa.Table] = {}
        for name, parts in self._parts.items():
            table = pa.concat_tables(parts)
            stayed = [i for i, row in enumerate(self._rows[name]) if not removed(name, row)]
            if len(stayed) != table.num_rows:
                table = table.take(pa.array(stayed, pa.int64()))
            found[name] = table
        self._parts, self._rows = {}, {}
        return found

    def __bool__(self) -> bool:
        return bool(self._parts)

    def __repr__(self) -> str:
        return f"SourceTexts(columns={sum(len(c) for c in self._columns.values())})"


def text_columns(run: Any, kept: Collection[tuple[str, str]]) -> dict[str, tuple[str, ...]]:
    """The columns a run casts whose written text can differ from their typed value, less
    `kept`, the columns the config leaves as they are."""
    return {
        table: tuple(
            c.name
            for c in columns
            if c.fmt is None
            and c.model.logical_type != "string"
            and not c.binary
            and (table, c.name) not in kept
        )
        for table, columns in getattr(run, "_tables", {}).items()
    }


def keep_source_texts(run: Any, kept: Collection[tuple[str, str]], *, chunks: bool) -> None:
    """Have `run` keep, from here on, the text of its `text_columns`."""
    run._texts = SourceTexts(text_columns(run, kept), chunks=chunks)


def source_texts(run: Any) -> dict[str, pa.Table]:
    """The text `run` kept, without the rows quarantine removed after the cast."""
    texts = getattr(run, "_texts", None)
    if not texts:
        return {}
    return texts.take(run._ledger.is_quarantined)


def beside_text(
    run: Any, table: str, typed: pa.Table, raw: pa.Table, offset: int, columns: Sequence[str]
) -> pa.Table:
    """`typed`, one batch of the cast table, with each of `columns` as a (typed, text) pair.
    `raw` is the batch as read and `offset` the absolute row of its first row."""
    if not columns:
        return typed
    stayed = pa.array(
        [not run._ledger.is_quarantined(table, offset + i) for i in range(raw.num_rows)],
        pa.bool_(),
    )
    for name in columns:
        if name not in typed.column_names or name not in raw.column_names:
            continue
        written = raw.column(name).combine_chunks().filter(stayed)
        if holds_text_or_view(written.type):
            written = written.cast(pa.string())
        else:
            written = pa.nulls(len(written), pa.string())
        pair = pa.StructArray.from_arrays(
            [typed.column(name).combine_chunks(), written], names=["typed", "text"]
        )
        typed = typed.set_column(typed.column_names.index(name), name, pair)
    return typed
