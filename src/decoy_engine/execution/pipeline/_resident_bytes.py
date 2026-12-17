"""Byte pricing for the resident-fit decision: `TableBytesSpec` facts and the strict lower bound.

`lower_bound_bytes` is the one formula: `input_bytes + pandas_bytes` over the table facts a caller
supplies (an in-memory table, or a row count and a schema from a Parquet footer). It is pure: no
file is opened, no lazy source read, no host memory detected and no probe run. Every width is a
floor, so the sum is a bound the real peak cannot undercut.

Method follows the Arrow columnar layout (fixed-width values, 4 or 8 offset bytes per
variable-width row) and the pandas block layout (numpy width per cell, one object pointer per
string-like cell).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

import pyarrow as pa


@dataclass(frozen=True)
class TableBytesSpec:
    """One table's size facts.

    `resident_input_bytes` is set for a table already in memory and is `None` for a lazy table,
    which is priced from rows and schema alone. `buffer_ranges` holds the `(address, size)` of
    every physical buffer of a resident table, so `input_bytes` counts the union of the byte
    ranges: a buffer shared by several tables, or two slices of one allocation that overlap, is
    counted once. `charge_pandas` is false for a table the run holds but never converts to pandas
    (a generated table in a mixed job). `pandas_row_bytes` is what the converter allocates per
    row for the whole table, from `pandas_charges`: a full copy of every column except the few
    types proven zero-copy. `pandas_widened` are the shared 32-bit-offset string columns, whose
    frame still allocates 64-bit offsets (already in `pandas_row_bytes`); `widened_chunks` is
    their total chunk count, one terminal offset each. `pandas_object_bytes` is the Python
    objects (`bytes`, `Decimal`, dates, times) the converted object columns hold beyond their
    row pointers.
    """

    rows: int
    schema: pa.Schema
    resident_input_bytes: int | None = None
    charge_pandas: bool = True
    buffer_ranges: tuple[tuple[int, int], ...] = dataclasses.field(default=(), compare=False)
    pandas_row_bytes: int = 0
    pandas_widened: frozenset[str] = frozenset()
    widened_chunks: int = 0
    pandas_object_bytes: int = 0


def resident_spec(
    table: pa.Table, *, charge_pandas: bool = True, exact_ints: Collection[str] | None = None
) -> TableBytesSpec:
    """`exact_ints` names the columns the conversion being priced turns into exact nullable
    integers (a copy). `None` is the transform frame, which does so for every null-bearing
    integer column; the sequential route passes its own `LosslessInts` selection."""
    from decoy_engine.execution._transforms_table import null_bearing_int_columns
    from decoy_engine.execution.pipeline._pandas_charges import (
        pandas_charges,
        resident_object_bytes,
    )

    ranges = _buffer_ranges(table)
    selected = null_bearing_int_columns(table) if exact_ints is None else exact_ints
    nulls = [n for n in table.column_names if table.column(n).null_count > 0]
    charges = pandas_charges(table.schema, selected, nulls)
    return TableBytesSpec(
        rows=table.num_rows,
        schema=table.schema,
        resident_input_bytes=union_bytes(ranges),
        charge_pandas=charge_pandas,
        buffer_ranges=ranges,
        pandas_row_bytes=sum(charges.row_bytes.values()),
        pandas_widened=charges.widened,
        widened_chunks=sum(table.column(n).num_chunks for n in charges.widened),
        pandas_object_bytes=resident_object_bytes(table, charges),
    )


def union_bytes(ranges: Iterable[tuple[int, int]]) -> int:
    """Bytes covered by the union of `(address, size)` ranges; overlapping or touching merge."""
    total = 0
    end = -1
    for start, size in sorted(ranges):
        stop = start + size
        if start > end:
            total += size
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total


def _buffer_ranges(table: pa.Table) -> tuple[tuple[int, int], ...]:
    """The `(address, size)` of each physical buffer under `table`, at any depth."""
    ranges: list[tuple[int, int]] = []
    for column in table.columns:
        for chunk in column.chunks:
            _collect_buffers(chunk, ranges)
    return tuple(ranges)


def _collect_buffers(array: pa.Array, ranges: list[tuple[int, int]]) -> None:
    ranges.extend((b.address, b.size) for b in array.buffers() if b is not None and b.size)
    t = array.type
    if pa.types.is_dictionary(t):
        _collect_buffers(array.dictionary, ranges)
    elif pa.types.is_struct(t):
        for i in range(t.num_fields):
            _collect_buffers(array.field(i), ranges)
    elif pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_map(t):
        _collect_buffers(array.values, ranges)


def lazy_spec(
    rows: int,
    schema: pa.Schema,
    *,
    charge_pandas: bool = True,
    exact_ints: Collection[str] = (),
    null_counts: Mapping[str, int | None] | None = None,
) -> TableBytesSpec:
    """A table known by its rows and schema. `exact_ints` is the selected key set the converter
    re-reads as exact integers. `null_counts` are the footer's exact counts: a column with a
    count above zero is priced as null-bearing, and a column with no count (`None` or absent) is
    priced as null-free, so the figure stays a floor."""
    from decoy_engine.execution.pipeline._pandas_charges import (
        known_object_bytes,
        pandas_charges,
    )

    counts = null_counts or {}
    charges = pandas_charges(schema, exact_ints, [n for n, c in counts.items() if c])
    return TableBytesSpec(
        rows=rows,
        schema=schema,
        charge_pandas=charge_pandas,
        pandas_row_bytes=sum(charges.row_bytes.values()),
        pandas_widened=charges.widened,
        widened_chunks=len(charges.widened),  # a floor: one chunk each at least
        pandas_object_bytes=known_object_bytes(rows, counts, charges),
    )


def input_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """Lazy tables from rows and schema; resident tables by the union of their buffer ranges.

    Tables read from one source or sliced from one allocation share bytes, so summing each table
    alone would count them twice and break the lower bound.
    """
    total = 0
    ranges: list[tuple[int, int]] = []
    for s in specs:
        if s.resident_input_bytes is None:
            total += _lazy_input_bytes(s.rows, s.schema)
        elif s.buffer_ranges:
            ranges.extend(s.buffer_ranges)
        else:
            total += s.resident_input_bytes
    return total + union_bytes(ranges)


_WIDENED_OFFSET_BYTES = 8  # the frame's 64-bit offsets: one per row plus one terminal per chunk


def pandas_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """Each charged table's pandas copy, less the columns proven to share the Arrow buffers."""
    return sum(
        s.widened_chunks * _WIDENED_OFFSET_BYTES
        + s.rows * s.pandas_row_bytes
        + s.pandas_object_bytes
        for s in specs
        if s.charge_pandas
    )


def lower_bound_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """`input_bytes + pandas_bytes` over `specs`. The one formula; callers do not re-derive it."""
    materialized = tuple(specs)
    return input_bytes(materialized) + pandas_bytes(materialized)


def serial_floor(
    resident: Mapping[str, TableBytesSpec], targets: Mapping[str, TableBytesSpec | None]
) -> int:
    """The peak of a serial loop that holds every resident input and one table's pandas copy.

    `resident` are the tables held for the whole run, priced as input only. Each target is
    converted in turn: a resident target is charged its own pandas copy, a target absent from
    `resident` (a lazy table) adds its given spec. The floor is the largest of those peaks, or
    the resident input alone when there is no target.
    """
    held = tuple(dataclasses.replace(s, charge_pandas=False) for s in resident.values())
    peaks = [
        lower_bound_bytes(
            (
                *(
                    dataclasses.replace(spec, charge_pandas=True) if name == target else spec
                    for name, spec in zip(resident, held, strict=True)
                ),
                *(() if target in resident or lazy is None else (lazy,)),
            )
        )
        for target, lazy in targets.items()
    ]
    return max(peaks, default=lower_bound_bytes(held))


def _lazy_input_bytes(rows: int, schema: pa.Schema) -> int:
    return sum(_lazy_column_bytes(rows, f.type) for f in schema)


def _lazy_column_bytes(rows: int, arrow_type: pa.DataType) -> int:
    """Fixed-width part only, plus the offsets of variable-width types; no validity bitmap."""
    t = arrow_type
    if pa.types.is_null(t):
        return 0
    if pa.types.is_boolean(t):
        return -(-rows // 8)
    if pa.types.is_dictionary(t):
        return rows * t.index_type.bit_width // 8
    if pa.types.is_struct(t):
        return sum(_lazy_column_bytes(rows, t.field(i).type) for i in range(t.num_fields))
    if pa.types.is_fixed_size_list(t):
        return 0  # the child length is not in the schema; zero keeps the bound a floor
    if pa.types.is_large_string(t) or pa.types.is_large_binary(t) or pa.types.is_large_list(t):
        return rows * 8
    if pa.types.is_string(t) or pa.types.is_binary(t) or pa.types.is_list(t) or pa.types.is_map(t):
        return rows * 4
    if pa.types.is_fixed_size_binary(t):
        return rows * t.byte_width
    return rows * t.bit_width // 8 if _has_bit_width(t) else 0


def _has_bit_width(t: pa.DataType) -> bool:
    try:
        return t.bit_width > 0
    except ValueError:
        return False
