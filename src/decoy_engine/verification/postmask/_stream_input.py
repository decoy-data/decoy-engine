"""One table as re-readable, column-projected Arrow batches.

A post-scan check reads a table the way the run holds it: a resident `pa.Table` or a lazy
Parquet or CSV source. `TableBatches` hides the difference, so a check asks for named columns in
bounded batches and never needs the whole table.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.detection import batches_are_whole, stated_columns
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.internal.cell_identity import IdentityFacts, IdentityFailure
from decoy_engine.internal.memory_limit import parse_megabytes
from decoy_engine.profiling import KEY_BATCH_ROWS, KeyBatches
from decoy_engine.verification.postmask._contracts import Compare, OutputContract, compare_column

if TYPE_CHECKING:
    # Imported for typing only: decoy_engine.profile imports the profiling package.
    from decoy_engine.profile import LazySource
    from decoy_engine.verification.postmask._date_sentinels import DeclaredSentinels


@dataclass(frozen=True)
class CellView:
    """What a frame column's own cells say, read before any Arrow conversion: their distinct
    count (or the count's failure class), and whether the comparison authority refused them. A
    refused column is held in the table as a length-matched null placeholder."""

    distinct: int
    distinct_error: str | None
    # The class name of the failure that refused the cells, or None.
    refused: str | None = None


@dataclass(frozen=True)
class TableBatches:
    """A table's name, schema and row count, and a way to read named columns in batches.

    `read(columns, batch_rows)` can be called again: each call starts a new read."""

    name: str
    schema: pa.Schema
    num_rows: int
    read: Callable[[Sequence[str], int], Iterator[pa.RecordBatch]]
    bounded: bool = True
    # Set only for a resident table, whose model passes read it whole.
    resident: pa.Table | None = None
    # True when a read may return fewer rows than `num_rows` declares: a declared cast drops
    # quarantined rows, and the footer count is the count before the drop.
    drops_rows: bool = False
    # Per column of a resident frame, read from its original cells; empty on every other table.
    cell_views: Mapping[str, CellView] = field(default_factory=dict)
    # The identity of each paired column of a resident frame, computed on the original cells
    # before conversion; None on every other table, whose batches are compared instead.
    identity: Mapping[str, IdentityFacts | IdentityFailure] | None = None
    # column -> whether the whole column holds whole decimals, filled on first use. A subset of
    # rows is handed the answers of the column it was taken from.
    whole_columns: dict[str, bool] = field(default_factory=dict)
    # The columns the engine itself reads as (typed, text) pairs (a source table only). Never
    # told from a column's shape: a caller's struct can carry any field names.
    paired: frozenset[str] = frozenset()
    # Column -> how its published cells are read back for identity (an output table only).
    contracts: Mapping[str, OutputContract] = field(default_factory=dict)

    def compare(
        self,
        column: str,
        compare: Compare,
        source: pa.Array,
        out: pa.Array,
        declared: DeclaredSentinels | None,
    ) -> IdentityFacts | IdentityFailure:
        """The identity of `column` of this output against `source` (`compare_column`)."""
        return compare_column(self.contracts.get(column), compare, source, out, declared)

    def sides(self, column: str, source: pa.Array, out: pa.Array) -> tuple[Any, Any]:
        """`source` and `out` as the values to compare cell by cell."""
        contract = self.contracts.get(column)
        return (source, out) if contract is None else contract.sides(source, out)

    @contextmanager
    def reading(self, column: str) -> Iterator[None]:
        """For the detectors that read batches of `column`: the answer about the whole column."""
        with stated_columns(self.whole_answer(column)):
            yield

    def whole_answer(self, column: str) -> dict[str, bool]:
        """`{column: answer}` for a column of decimals with places, else empty. An answer
        handed over with a subset of rows stands whatever type the subset has."""
        if column in self.whole_columns:
            return {column: self.whole_columns[column]}
        kind = self.schema.types[self.schema.names.index(column)]
        if not (pa.types.is_decimal(kind) and kind.scale > 0):
            return {}
        self.whole_columns[column] = batches_are_whole(self.read([column], KEY_BATCH_ROWS))
        return {column: self.whole_columns[column]}


def _require_columns(columns: Sequence[str]) -> None:
    """One rule for every shape: a read names at least one column. The CSV parser cannot
    project to none, so the other shapes refuse it too instead of answering differently."""
    if not columns:
        raise ValueError("table read: columns names no column")


def from_table(name: str, table: pa.Table) -> TableBatches:
    def batches(columns: list[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        yield from table.select(columns).to_batches(max_chunksize=batch_rows)

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        # Not a generator itself, so the refusal fires at the call, not on the first next().
        _require_columns(columns)
        return batches(list(columns), batch_rows)

    return TableBatches(name, table.schema, table.num_rows, read, resident=table)


def from_lazy(
    name: str,
    source: LazySource,
    *,
    on_open: Callable[[Any], None] | None = None,
) -> TableBatches:
    """Each read opens the source once, calls `on_open` before the first batch (a place to
    compare the opened facts with a routing snapshot) and closes on every exit."""
    facts = source.footer_facts()

    def batches(columns: list[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        opened = source.open_batches(batch_rows, columns=columns)
        try:
            if on_open is not None:
                on_open(opened)
            yield from opened.batches
        finally:
            opened.close()

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        _require_columns(columns)
        return batches(list(columns), batch_rows)

    return TableBatches(name, facts.schema, facts.num_rows, read)


def from_staged(name: str, opener: Callable[[], int]) -> TableBatches:
    """A table staged by a sink: `opener` returns a new read-only descriptor of its Parquet file.
    Schema and row count come from the footer; a read walks the file one row group at a time."""
    with arrow_adapter.staged_parquet(opener()) as footer:
        schema, num_rows = footer.schema_arrow, footer.metadata.num_rows

    def batches(columns: list[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        with arrow_adapter.staged_parquet(opener()) as staged:
            yield from arrow_adapter.iter_staged_batches(
                staged, batch_size=batch_rows, columns=columns
            )

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        _require_columns(columns)
        return batches(list(columns), batch_rows)

    return TableBatches(name, schema, num_rows, read)


def with_cast(
    table: TableBatches,
    *,
    needs: Sequence[str],
    schema: pa.Schema,
    cast: Callable[[pa.Table, int], pa.Table],
    drops_rows: bool = False,
) -> TableBatches:
    """`table` as a declared cast reads it: each batch is cast (`cast` takes the batch and the
    absolute row of its first row, and may drop rows) before the named columns are taken. `needs`
    are the columns the cast reads, `schema` the cast table's schema. `drops_rows` is true only
    when a column quarantines: any other policy keeps every row, so the length check stays exact."""

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        _require_columns(columns)
        wanted = list(dict.fromkeys([*columns, *needs]))

        def batches() -> Iterator[pa.RecordBatch]:
            offset = 0
            for batch in table.read(wanted, batch_rows):
                typed = cast(pa.Table.from_batches([batch]), offset)
                offset += batch.num_rows
                yield from typed.select(list(columns)).to_batches()

        return batches()

    return TableBatches(
        table.name, schema, table.num_rows, read, table.bounded, drops_rows=drops_rows
    )


def missing_columns(table: TableBatches, columns: Sequence[str]) -> tuple[str, ...]:
    return tuple(c for c in columns if c not in table.schema.names)


def key_batches(table: TableBatches, columns: Sequence[str]) -> KeyBatches:
    """The `columns` of `table` labelled `k0..kn` in the order given. They must exist."""
    _require_columns(columns)
    cols = list(columns)
    typed = pa.schema(
        [(f"k{n}", table.schema.field(c).type) for n, c in enumerate(cols)],
    )

    def batches() -> Iterator[pa.RecordBatch]:
        for batch in table.read(cols, KEY_BATCH_ROWS):
            arrays = [batch.column(batch.schema.get_field_index(c)) for c in cols]
            yield pa.RecordBatch.from_arrays(arrays, schema=typed)

    return KeyBatches(typed, batches, table.bounded)


def limit_megabytes(limit: str) -> int:
    limit_mb = parse_megabytes(limit)
    if limit_mb is None:
        raise ValueError("run_post_mask_tables: memory_limit must look like '512MB'")
    if limit_mb == 0:
        raise ValueError("run_post_mask_tables: memory_limit must be above zero")
    return limit_mb
