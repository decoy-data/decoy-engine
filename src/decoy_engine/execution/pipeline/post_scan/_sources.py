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
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine._arrow_types import holds_text_or_view
from decoy_engine.declared_casting import source_texts, stayed_rows, text_columns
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
        # Tables as a route masked them, already typed: a route that filters or loads its
        # sources hands each over, and the gate reads no source again.
        self.typed_copies: dict[str, LazySource] = {}

    def _casts(self, name: str, held: pa.Table | LazySource) -> bool:
        """Whether `held` still has to be typed by the run's declared casting."""
        cast = self.cast_run
        if cast is None or name not in cast.tables() or self.typed_copies.get(name) is held:
            return False
        return isinstance(held, LazySource) or held is self._inputs.get(name)

    def keep_typed(self, table: str, src: pa.Table, kept: list[int] | None, root: Path) -> None:
        """Hold `table`, as its route masked it, in scratch under `root`. `kept` names the rows
        the render did not remove."""
        from decoy_engine.execution.pipeline.post_scan._written import staged_copy

        rows = src if kept is None else src.take(pa.array(kept, pa.int64()))
        path = root / "rows.parquet"
        self.typed_copies[table] = staged_copy(path, rows, tuple(rows.column_names))

    def batches(
        self, name: str, held: pa.Table | LazySource, spelled: Sequence[str] = ()
    ) -> TableBatches:
        """The source of `name`, typed, in batches."""
        if not isinstance(held, LazySource):
            base = from_table(name, held)
        else:
            # A teed file is the engine's own copy of the route's read, not the caller's input.
            own = self._teed.get(name) is held or self.typed_copies.get(name) is held
            expected = None if own else self._facts.get(name)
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
            cast=lambda table, offset: _beside_text(
                cast,
                name,
                cast.reread(name, table, offset=offset),
                table,
                offset,
                spelled,
            ),
        )
        # The footer counts the rows as read; the checks compare the rows the run kept.
        paired = frozenset(c for c in spelled if c in view.schema.names)
        return replace(view, num_rows=base.num_rows - cast.removed_rows(name), paired=paired)

    def null_free(self, name: str, held: pa.Table | LazySource, columns: Sequence[str]) -> bool:
        """Whether `columns` of the typed source are known to hold no null. A lazy source that
        no cast types is not read for this, and counts as unknown."""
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
        if self.cast_run is None:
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
        """What the frame checks need beside the typed source: the rows `removed` from the
        output after masking, and the source text of the typed columns."""
        texts = {} if self.cast_run is None else source_texts(self.cast_run)
        return {"_typed": TypedRun(removed, texts, self.spelled(kept))}

    def resident(self, sources: Mapping[str, Any], tables: Collection[str]) -> dict[str, Any]:
        """`sources` with each of `tables` that still needs typing read once and typed, so the
        checks of a resident run share one read."""
        typed = dict(sources)
        for name in tables:
            if name in sources and self._casts(name, sources[name]):
                view = self.batches(name, sources[name])
                read = view.read(view.schema.names, _BATCH_ROWS)
                typed[name] = pa.Table.from_batches(list(read), schema=view.schema)
        return typed


def _beside_text(
    run: Any, table: str, typed: pa.Table, raw: pa.Table, offset: int, columns: Sequence[str]
) -> pa.Table:
    """`typed`, one batch of the cast table, with each of `columns` as a (typed, text) pair.
    `raw` is the batch as read and `offset` the absolute row of its first row."""
    if not columns:
        return typed
    stayed = pa.array(stayed_rows(run, table, offset, raw.num_rows), pa.bool_())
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
