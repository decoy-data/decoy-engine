"""The source text of the typed columns a run casts, kept from the read just before the cast.

A caller asks for it when it will compare published values with what was written in the source:
the cast replaces the text, and a loader cannot be asked to read again. Only declared columns that
are neither strings nor rendered with an output format are kept, and only the rows the cast kept."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pyarrow as pa


class SourceTexts:
    """`columns` maps each table to the columns whose text to keep."""

    def __init__(self, columns: Mapping[str, Sequence[str]]) -> None:
        self._columns = {t: tuple(c) for t, c in columns.items() if c}
        self._parts: dict[str, list[pa.Table]] = {}
        self._rows: dict[str, list[int]] = {}

    def keep(self, table: str, src: pa.Table, offset: int, dropped: Sequence[int]) -> None:
        """One batch of `table` as read: `offset` is the absolute row of its first row and
        `dropped` the indices within it that the cast removed."""
        names = [c for c in self._columns.get(table, ()) if c in src.column_names]
        if not names:
            return
        gone = set(dropped)
        rows = [i for i in range(src.num_rows) if i not in gone]
        part = src.select(names)
        self._parts.setdefault(table, []).append(
            part if not gone else part.take(pa.array(rows, pa.int64()))
        )
        self._rows.setdefault(table, []).extend(offset + i for i in rows)

    def tables(self, removed: Callable[[str, int], bool]) -> dict[str, pa.Table]:
        """Each table's kept text, in row order, without the rows `removed` names since."""
        found: dict[str, pa.Table] = {}
        for name, parts in self._parts.items():
            table = pa.concat_tables(parts)
            stayed = [i for i, row in enumerate(self._rows[name]) if not removed(name, row)]
            if len(stayed) != table.num_rows:
                table = table.take(pa.array(stayed, pa.int64()))
            found[name] = table
        return found


def keep_source_texts(run: Any) -> None:
    """Have `run` keep, from here on, the text of the typed columns it does not render."""
    run._texts = SourceTexts(
        {
            table: [
                c.name
                for c in columns
                if c.fmt is None and c.model.logical_type != "string" and not c.binary
            ]
            for table, columns in run._tables.items()
        }
    )


def source_texts(run: Any) -> dict[str, pa.Table]:
    """The text `run` kept, without the rows quarantine removed after the cast."""
    kept = run._texts
    return {} if kept is None else kept.tables(run._ledger.is_quarantined)
