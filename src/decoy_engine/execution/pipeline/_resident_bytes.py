"""Byte pricing for the resident-fit decision: `TableBytesSpec` facts and the strict lower bound.

`lower_bound_bytes` and `fit_bound_bytes` are the two formulas over the table facts a caller
supplies (an in-memory table, or a row count and a schema from a Parquet footer). Both are pure:
no file is opened, no lazy source read, no host memory detected and no probe run.

`fit_bound_bytes` is the bound `origin/main` computed, unchanged: every input byte (a caller-held
table's buffers and a lazy table the refusal floor skips included) plus the whole pandas-copy term
(`fit_pandas_bytes`). Every FIT, probe-FIT and UNKNOWN-cap decision reads it, so this slice cannot
grant a fit that main would not. `lower_bound_bytes` is the tighter refusal floor: it leaves out
an input that is not proven resident and charges only the exact-int reread, so the real peak
cannot undercut it (it can refuse).

The floor counts only allocations the converter is proven to make: the exact-int reread.
Everything else is unverified and gets the notice. pandas can hand back a zero-copy view of an
Arrow buffer for strings, dictionaries, extension dtypes and a stored index, so none of those is
charged; their buffers stay in the input union. The exact-int reread always builds a new masked
array (values plus a one-byte mask), so it is the one pandas term.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass

import pyarrow as pa

from decoy_engine.internal.arrow_widening import exact_int_targets

_EXACT_INT_MASK_BYTES = 1  # a selected integer becomes a nullable one: values plus a byte mask
_OBJECT_POINTER_BYTES = 8
_DICTIONARY_CODE_BYTES = 1  # pandas narrows categorical codes; one byte is the floor
_WIDENED_OFFSET_BYTES = 8  # the frame's 64-bit offsets: one per row plus one terminal per chunk


@dataclass(frozen=True)
class TableBytesSpec:
    """One table's size facts.

    `resident_input_bytes` is set for a table already in memory and is `None` for a lazy table,
    which is priced from rows and schema alone. `buffer_ranges` holds the `(address, size)` of
    every physical buffer of a resident table, so `input_bytes` counts the union of the byte
    ranges: a buffer shared by several tables, or two slices of one allocation that overlap, is
    counted once. `charge_pandas` is false for a table the run holds but never converts to pandas
    (a generated table in a mixed job). `exact_ints` are the integer columns the conversion
    rereads as exact nullable integers (values plus a one-byte mask): the only pandas allocation
    the floor charges. `input_proven` is false for a caller-held table: its buffers can be a
    memory map or a small slice of a large allocation, so their size is a ceiling on what is
    resident, never a floor. `lower_bound_bytes` skips an unproven table's input; `fit_bound_bytes`
    counts it. `pandas_shared`, `pandas_widened` and `widened_chunks` are main's pandas-copy facts
    for `fit_pandas_bytes`: the columns whose pandas form is the Arrow column itself, the shared
    32-bit-offset string columns whose frame still allocates 64-bit offsets, and their total chunk
    count (one terminal offset each).
    """

    rows: int
    schema: pa.Schema
    resident_input_bytes: int | None = None
    charge_pandas: bool = True
    buffer_ranges: tuple[tuple[int, int], ...] = dataclasses.field(default=(), compare=False)
    exact_ints: frozenset[str] = frozenset()
    input_proven: bool = True
    pandas_shared: frozenset[str] = frozenset()
    pandas_widened: frozenset[str] = frozenset()
    widened_chunks: int = 0


def resident_spec(
    table: pa.Table, *, charge_pandas: bool = True, exact_ints: Collection[str] = ()
) -> TableBytesSpec:
    """`exact_ints` names the columns the conversion being priced turns into exact nullable
    integers, picked by `exact_int_targets` like the converter. An unknown conversion shape
    passes nothing and is charged zero, which keeps the floor one-way."""
    selected = frozenset(exact_int_targets(table.schema, exact_ints))
    ranges = _buffer_ranges(table)
    shared = _arrow_backed_columns(table)
    widened = frozenset(n for n in shared if _widens_offsets(table.schema.field(n).type))
    return TableBytesSpec(
        rows=table.num_rows,
        schema=table.schema,
        resident_input_bytes=union_bytes(ranges),
        charge_pandas=charge_pandas,
        buffer_ranges=ranges,
        exact_ints=selected,
        pandas_shared=shared,
        pandas_widened=widened,
        widened_chunks=sum(table.column(n).num_chunks for n in widened),
    )


def caller_table_spec(
    table: pa.Table, *, charge_pandas: bool = True, exact_ints: Collection[str] = ()
) -> TableBytesSpec:
    """A caller-held table: the same facts as `resident_spec`, with `input_proven=False`.

    The refusal floor (`lower_bound_bytes`) leaves its input out, since a memory map or a small
    slice of a large allocation says nothing about what is resident. The FIT bound
    (`fit_bound_bytes`) counts it, since an upper figure is safe for a gate that grants a fit.
    """
    return dataclasses.replace(
        resident_spec(table, charge_pandas=charge_pandas, exact_ints=exact_ints),
        input_proven=False,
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


def _arrow_backed_columns(table: pa.Table) -> frozenset[str]:
    """Columns `to_transform_frame` hands to pandas as the Arrow column itself.

    A column whose pandas metadata names an Arrow-backed dtype (`int64[pyarrow]`) comes back as
    `ArrowDtype` over the same chunks, so it adds no bytes. An integer column with nulls is the
    exception: the transform frame maps it to a nullable numpy-backed dtype, which copies.
    """
    from decoy_engine._pandas_meta import effective_meta
    from decoy_engine.execution._transforms_table import null_bearing_int_columns

    meta = effective_meta(table.schema)
    if meta.blob is None:
        return frozenset()
    null_copied = set(null_bearing_int_columns(table))
    names: set[str] = set()
    for entry in meta.columns:
        name = entry.get("field_name")
        if not str(entry.get("numpy_type", "")).endswith("[pyarrow]"):
            continue
        if not isinstance(name, str) or name not in table.column_names:
            continue
        if name in null_copied:
            continue
        names.add(name)
    return frozenset(names)


def _widens_offsets(arrow_type: pa.DataType) -> bool:
    """A 32-bit-offset string column: the frame shares the payload, not the offsets."""
    return pa.types.is_string(arrow_type)


def lazy_spec(
    rows: int,
    schema: pa.Schema,
    *,
    charge_pandas: bool = True,
) -> TableBytesSpec:
    """A table known by its rows and schema. It never charges a reread: the selector needs the
    real table, so a lazy table's figure stays a floor."""
    return TableBytesSpec(rows=rows, schema=schema, charge_pandas=charge_pandas)


def input_bytes(specs: Iterable[TableBytesSpec], *, count_unproven: bool = True) -> int:
    """Lazy tables from rows and schema; resident tables by the union of their buffer ranges.

    Tables read from one source or sliced from one allocation share bytes, so summing each table
    alone would count them twice and break the lower bound. A table with `input_proven=False`
    adds nothing unless `count_unproven`.
    """
    total = 0
    ranges: list[tuple[int, int]] = []
    for s in specs:
        if not (s.input_proven or count_unproven):
            continue
        if s.resident_input_bytes is None:
            total += _lazy_input_bytes(s.rows, s.schema)
        elif s.buffer_ranges:
            ranges.extend(s.buffer_ranges)
        else:
            total += s.resident_input_bytes
    return total + union_bytes(ranges)


def pandas_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """Each charged table's exact-int rereads: width plus a mask byte per row, nothing else."""
    return sum(
        s.rows
        * sum(
            f.type.bit_width // 8 + _EXACT_INT_MASK_BYTES
            for f in s.schema
            if f.name in s.exact_ints
        )
        for s in specs
        if s.charge_pandas
    )


def fit_pandas_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """Each charged table's pandas copy, less the columns that share the Arrow buffers.

    This is `origin/main`'s pandas term, kept for the FIT bound. It is an estimate of the whole
    copy, not a floor, so the refusal floor does not use it.
    """
    return sum(
        s.widened_chunks * _WIDENED_OFFSET_BYTES
        + s.rows
        * sum(
            _WIDENED_OFFSET_BYTES if f.name in s.pandas_widened else _pandas_cell_bytes(f.type)
            for f in s.schema
            if f.name in s.pandas_widened or f.name not in s.pandas_shared
        )
        for s in specs
        if s.charge_pandas
    )


def lower_bound_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """The refusal floor: only bytes proven resident, and only the exact-int reread. The figure
    can only be too low. Gates that refuse use this formula."""
    materialized = tuple(specs)
    return input_bytes(materialized, count_unproven=False) + pandas_bytes(materialized)


def fit_bound_bytes(specs: Iterable[TableBytesSpec]) -> int:
    """The FIT bound: `origin/main`'s lower bound, unchanged. Every input counts (a caller table's
    buffers included) and the whole pandas-copy term. Gates that grant a fit use this formula."""
    materialized = tuple(specs)
    return input_bytes(materialized) + fit_pandas_bytes(materialized)


def serial_floor(
    resident: Mapping[str, TableBytesSpec],
    targets: Mapping[str, TableBytesSpec | None],
    bound: Callable[[Iterable[TableBytesSpec]], int] = lower_bound_bytes,
) -> int:
    """The peak of a serial loop that holds every resident input and one table's pandas copy.

    `resident` are the tables held for the whole run, priced as input only. Each target is
    converted in turn: a resident target is charged its own pandas copy, a target absent from
    `resident` (a lazy table) adds its given spec. The floor is the largest of those peaks, or
    the resident input alone when there is no target. `bound` is the formula that prices each
    peak: `lower_bound_bytes` to refuse, `fit_bound_bytes` to grant a fit.
    """
    held = tuple(dataclasses.replace(s, charge_pandas=False) for s in resident.values())
    peaks = [
        bound(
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
    return max(peaks, default=bound(held))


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


def _pandas_cell_bytes(arrow_type: pa.DataType) -> int:
    t = arrow_type
    if pa.types.is_dictionary(t):
        return _DICTIONARY_CODE_BYTES
    if pa.types.is_boolean(t):
        return 1
    if (
        pa.types.is_integer(t)
        or pa.types.is_floating(t)
        or pa.types.is_timestamp(t)
        or pa.types.is_duration(t)
    ):
        # An int with nulls widens to float64 (8); the int's own width is the floor.
        return t.bit_width // 8
    return _OBJECT_POINTER_BYTES
