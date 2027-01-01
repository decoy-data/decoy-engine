"""The source side of the post-scan gate: one answer per table to what its output is compared with.

That is the table typed as the route typed it, rows aligned, cast exactly once. Rawness is a fact
of the table: the run's own input object, a lazy source and the gate's teed copy hold the values as
read, so a declared one is cast here; any other table is one the route built, already typed, and is
never cast again. Columns, distribution, keys, the report-only suite and the row masks of
conditional columns all read through here.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from typing import Any

import pyarrow as pa

from decoy_engine._arrow_types import holds_text_or_view
from decoy_engine.declared_casting import beside_text, source_texts, text_columns
from decoy_engine.execution._chunked_input import SourceFacts, check_opened
from decoy_engine.execution._pipeline_sources import materialize_source
from decoy_engine.profile import LazySource
from decoy_engine.verification.postmask import (
    TableBatches,
    TypedRun,
    from_lazy,
    from_table,
    with_cast,
)

# Rows per batch when a lazy source is typed into a resident table.
_BATCH_ROWS = 65_536


def written_batches(name: str, copy: LazySource) -> TableBatches:
    """The engine's own copy of the key columns a run wrote, in batches. It is the output side of
    a check: it holds masked values, so no declared cast applies to it."""
    return from_lazy(name, copy)


class GateSources:
    """`inputs` are the run's sources as the caller gave them; `teed` the gate's own copies of the
    route's reads; `facts` the footer facts of each lazy input before any read."""

    def __init__(
        self,
        inputs: Mapping[str, Any],
        teed: Mapping[str, LazySource],
        facts: Mapping[str, SourceFacts],
    ) -> None:
        self._inputs = inputs
        self._teed = teed
        self._facts = facts
        self.cast_run: Any = None
        # Set for a sequential run that hands its outputs back. That route transforms, limits and
        # loads its tables itself, so the caller's input is not what it masked: typing the input
        # again can parse a row the route never read, and typed values differ from a column's
        # rendered text. Until the route hands over its own read, such a run is compared with
        # the input as it stands: the frame checks read it untyped, the batch checks cast it
        # without the route's quarantine.
        self.input_as_read = False

    def _casts(self, name: str, held: pa.Table | LazySource) -> bool:
        """Whether `held` still has to be typed by the run's declared casting."""
        cast = self.cast_run
        if cast is None or name not in cast.tables():
            return False
        return isinstance(held, LazySource) or held is self._inputs.get(name)

    def batches(
        self, name: str, held: pa.Table | LazySource, spelled: Sequence[str] = ()
    ) -> TableBatches:
        """The source of `name`, typed, in batches."""
        if not isinstance(held, LazySource):
            base = from_table(name, held)
        else:
            # A teed file is the engine's own copy of the route's read, not the caller's input.
            expected = None if self._teed.get(name) is held else self._facts.get(name)
            if expected is None:
                base = from_lazy(name, held)
            else:
                base = from_lazy(
                    name, held, on_open=lambda opened: check_opened(opened, expected, table=name)
                )
        if not self._casts(name, held):
            return base
        cast = self.cast_run
        typed = cast.typed_empty(name, base.schema.empty_table()).schema
        for column in spelled:
            at = typed.get_field_index(column)
            if at >= 0:
                pair = pa.struct([("typed", typed.field(at).type), ("text", pa.string())])
                typed = typed.set(at, pa.field(column, pair))
        view = with_cast(
            base,
            needs=cast.declared_columns(name),
            schema=typed,
            drops_rows=name in cast.quarantine_tables(),
            cast=lambda table, offset: (
                cast.cast_batch(name, table, offset=offset, record=False).table
                if self.input_as_read
                else beside_text(
                    cast,
                    name,
                    cast.reread(name, table, offset=offset),
                    table,
                    offset,
                    spelled,
                )
            ),
        )
        if self.input_as_read:
            return view
        # The footer counts the rows as read; the checks compare the rows the run kept.
        return replace(view, num_rows=base.num_rows - cast.removed_rows(name))

    def null_free(self, name: str, held: pa.Table | LazySource, columns: Sequence[str]) -> bool:
        """Whether `columns` of the typed source are known to hold no null. A lazy source that
        no cast types is not read for this, and counts as unknown."""
        if self.input_as_read:
            return isinstance(held, pa.Table) and not any(
                held.column(c).null_count for c in columns
            )
        if isinstance(held, LazySource) and not self._casts(name, held):
            return False
        view = self.batches(name, held)
        return not any(
            batch.column(i).null_count
            for batch in view.read(columns, _BATCH_ROWS)
            for i in range(batch.num_columns)
        )

    @staticmethod
    def table(held: pa.Table | LazySource) -> pa.Table:
        """`held` as one table, for the frame checks. `resident` has typed what needed it."""
        return materialize_source(held)

    def spelled(self, kept: Collection[tuple[str, str]]) -> dict[str, tuple[str, ...]]:
        """The typed columns an unchanged cell of which can be published as its source text."""
        if self.cast_run is None or self.input_as_read:
            return {}
        return text_columns(self.cast_run, kept)

    def staged_spelled(
        self,
        kept: Collection[tuple[str, str]],
        staged: Mapping[str, TableBatches],
        tables: Collection[str],
    ) -> dict[str, list[str]]:
        """`spelled`, for the columns a staged output holds as text: only those are read as
        pairs, so the text is read again only where it can match."""
        found = self.spelled(kept)
        return {
            name: [
                c
                for c in found.get(name, ())
                if c in staged[name].schema.names
                and holds_text_or_view(staged[name].schema.field(c).type)
            ]
            for name in tables
        }

    def baseline(
        self, removed: Mapping[str, Collection[int]], kept: Collection[tuple[str, str]]
    ) -> dict[str, Any]:
        """What the frame checks need beside the source itself: the rows `removed` from the
        output after masking, and the source text of the typed columns. A run compared with its
        input as it stands gets neither, since neither counts in the input's rows, and its
        published cells are compared with that input as they were written."""
        if self.input_as_read:
            return {}
        texts = {} if self.cast_run is None else source_texts(self.cast_run)
        return {"_typed": TypedRun(removed, texts, self.spelled(kept))}

    def resident(self, sources: Mapping[str, Any], tables: Collection[str]) -> dict[str, Any]:
        """`sources` with each of `tables` that still needs typing read once and typed, so the
        checks of a resident run share one read."""
        typed = dict(sources)
        if self.input_as_read:
            return typed
        for name in tables:
            if name in sources and self._casts(name, sources[name]):
                view = self.batches(name, sources[name])
                read = view.read(view.schema.names, _BATCH_ROWS)
                typed[name] = pa.Table.from_batches(list(read), schema=view.schema)
        return typed
