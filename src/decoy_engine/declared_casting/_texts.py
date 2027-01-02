"""The source text of the typed columns a run casts, kept from the read just before the cast.

A caller asks for it when it will compare published values with what was written in the source:
the cast replaces the text, and a loader cannot be asked to read again. Only declared columns that
are neither strings nor rendered with an output format are kept, and only the rows the cast kept.
A run that streams its output keeps none: its check reads the text again in batches."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import pyarrow as pa


class SourceTexts:
    """`columns` maps each table to the columns whose text to keep. Whether a cast keeps its text is
    an argument of that cast; without one, `chunks` (asked at each batch) says whether the run holds
    its output. Nothing here is set for the whole run by one table."""

    def __init__(
        self, columns: Mapping[str, Sequence[str]], *, chunks: bool | Callable[[], bool]
    ) -> None:
        self._chunks = chunks if callable(chunks) else lambda: chunks  # asked at each batch
        self._columns = {t: tuple(c) for t, c in columns.items() if c}
        self._parts: dict[str, list[pa.Table]] = {}
        self._rows: dict[str, list[int]] = {}

    def keep(
        self,
        table: str,
        src: pa.Table,
        offset: int,
        dropped: Sequence[int],
        wanted: bool | None = None,
    ) -> None:
        """One batch of `table` as read: `offset` is the absolute row of its first row and
        `dropped` the indices within it that the cast removed. `wanted` is the cast's own answer."""
        names = [c for c in self._columns.get(table, ()) if c in src.column_names]
        if not (names and (self._chunks() if wanted is None else wanted)):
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

    def take_table(self, table: str, removed: Callable[[str, int], bool]) -> pa.Table | None:
        """`take` for one table, letting go of that table's text only."""
        parts = self._parts.pop(table, None)
        rows = self._rows.pop(table, [])
        if parts is None:
            return None
        found = pa.concat_tables(parts)
        stayed = [i for i, row in enumerate(rows) if not removed(table, row)]
        return found if len(stayed) == found.num_rows else found.take(pa.array(stayed, pa.int64()))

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


def keep_source_texts(
    run: Any, kept: Collection[tuple[str, str]], *, chunks: bool | Callable[[], bool]
) -> None:
    """Have `run` keep, from here on, the text of its `text_columns`."""
    run._texts = SourceTexts(text_columns(run, kept), chunks=chunks)


def source_texts(run: Any, table: str | None = None) -> dict[str, pa.Table]:
    """The text `run` kept, without the rows quarantine removed after the cast. With `table`,
    only that table's, and the check that takes it is the last to read it."""
    texts = getattr(run, "_texts", None)
    if not texts:
        return {}
    if table is None:
        return texts.take(run._ledger.is_quarantined)
    found = texts.take_table(table, run._ledger.is_quarantined)
    return {} if found is None else {table: found}


def stayed_rows(run: Any, table: str, offset: int, rows: int) -> list[bool]:
    """Which of `rows` rows of `table` from absolute row `offset` the cast did not remove."""
    return [not run._ledger.is_quarantined(table, offset + i) for i in range(rows)]
