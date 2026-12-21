"""The per-row error channel (Sprint 2 honesty pack, S5 / D7).

Established methodology (CLAUDE.md core rule): the side-channel bad-row
pattern of Spark's `badRecordsPath` / PERMISSIVE-mode corrupt-record column
and pandas `read_csv(on_bad_lines=...)`: a malformed row is routed to a named
side channel, never silently passed through, and the default remains
fail-loud. This module is that side channel for the engine's strategy
handlers.

`RowError` is what a strategy handler appends to `StrategyContext.row_errors`
(the frozen dataclass's one mutable-sink field; append, never reassign --
trap T6). `RowErrorRecord` is what the execution adapter produces after
attributing the handler's error to its table: the adapter is the only layer
that knows which table a node belongs to, so table-attribution happens at
the drain point, not inside the handler.

`reason` NEVER embeds the cell value (trap T3): "value at row 4130 is not
numeric", never "value 'SSN 543-...' is not numeric". The quarantine JSONL
is the one designed home for raw row content; error reasons travel into
manifests and logs.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.internal.pandas_missing import is_null_cell

if TYPE_CHECKING:
    from decoy_engine.execution.work_order.exact_outputs import ExactOutputs


@dataclass(frozen=True)
class RowError:
    """One per-row failure recorded by a strategy handler.

    Args:
        column: Column name the handler was masking.
        row_index: 0-based position in the table's frame.
        trigger: ``"format_error"`` (a cell could not be coerced/parsed under
            the declared strategy) or ``"mask_error"`` (a per-value masking
            operation raised).
        reason: Human-readable explanation. Never embeds the cell value.
    """

    column: str
    row_index: int
    trigger: str
    reason: str


@dataclass(frozen=True)
class RowErrorRecord:
    """A table-attributed `RowError`, as carried on `ExecutionResult.row_errors`.

    Produced by the execution adapter's drain point (`drain_row_errors`),
    which is the only layer that knows a node's table.
    """

    table: str
    column: str
    row_index: int
    trigger: str
    reason: str


_MASKED = (pd.arrays.IntegerArray, pd.arrays.FloatingArray, pd.arrays.BooleanArray)
_ARROW_FAILURES = (pa.ArrowException, TypeError, ValueError, OverflowError)


def row_error_records(errors: Iterable[RowError], table: str) -> tuple[RowErrorRecord, ...]:
    """The table-attributed records of `errors`, in order. Touches nothing else."""
    return tuple(
        RowErrorRecord(
            table=table, column=e.column, row_index=e.row_index, trigger=e.trigger, reason=e.reason
        )
        for e in errors
    )


def drain_row_errors(
    sink: list[RowError], *, table: str, frame: pd.DataFrame, store: ExactOutputs
) -> tuple[RowErrorRecord, ...]:
    """Attribute every `RowError` in `sink` to `table`, set its failed cells aside, clear `sink`.

    The one choke point of the pandas routes: the adapters call it after EACH node dispatch, so no
    row error is dropped and no failed cell stays in the live frame for a later node, the
    assembler or a public return to read as a good masked value. A handler that cannot mask a
    cell keeps the original in its output (trap T4); here that cell is captured into `store` and
    the frame cell goes missing (`set_aside_failed`). `sink` is `ctx.row_errors`, cleared in place
    (trap T6: handlers hold a reference to it).

    Args:
        sink: The list to drain (typically `ctx.row_errors`).
        table: Table name to attribute every drained error to.
        frame: The table's live frame; its failed cells are vacated in place.
        store: The run's exact-output store, which keeps the captured cells.

    Returns:
        Tuple of RowErrorRecord, one per drained RowError, in order.
    """
    if not sink:
        return ()
    set_aside_failed(frame, sink, table=table, store=store)
    records = row_error_records(sink, table)
    sink.clear()
    return records


def translate_row_errors(
    errors: Sequence[RowError],
    positions: Sequence[int] | np.ndarray[Any, Any],
    refuse: Callable[[RowError], Exception],
) -> list[RowError]:
    """`errors` with each `row_index` moved from a position of a compact copy to the row it came
    from: `positions[row_index]`.

    The one checked translation of the three places a handler runs on a copy of some rows (the
    `when:` gate's subset, a nested rule's collected leaves, REMAP's orphan keys). An index outside
    `positions`, a negative one included, raises `refuse(error)`: a caller that guessed a row could
    quarantine the wrong one and ship the raw value of the real one. Each caller builds its own
    refusal, so each keeps its own code. The raise is outside any `except`."""
    out: list[RowError] = []
    for error in errors:
        if not 0 <= error.row_index < len(positions):
            raise refuse(error)
        out.append(replace(error, row_index=int(positions[error.row_index])))
    return out


def _python_cell(value: Any) -> Any:
    """`value` as a Python scalar when it is a NumPy integer, float or bool; anything else as is."""
    if isinstance(value, np.integer | np.floating | np.bool_ | np.complexfloating):
        return value.item()
    return value


def _nullable_dtype(dtype: np.dtype[Any]) -> Any:
    """The pandas nullable dtype of the same width as the NumPy integer or bool `dtype`."""
    if dtype.kind == "b":
        return pd.BooleanDtype()
    prefix = "UInt" if dtype.kind == "u" else "Int"
    return pd.api.types.pandas_dtype(f"{prefix}{dtype.itemsize * 8}")


def _with_cells_missing(series: pd.Series, bad: list[int]) -> Any:
    """The array of `series` with the cells at `bad` missing and no byte of them left behind.

    A new array: the input is never written. Each storage has its own vacated form, and the
    result never shares memory with the input."""
    array = series.array
    dtype = series.dtype
    at = np.asarray(bad, dtype=np.intp)
    if isinstance(array, _MASKED):  # nullable integer, floating, boolean
        numpy_dtype = dtype.numpy_dtype
        mask = np.array(array.isna(), dtype=bool)
        data = np.array(array.to_numpy(dtype=numpy_dtype, na_value=numpy_dtype.type(0)))
        data[at] = numpy_dtype.type(0)
        mask[at] = True
        return type(array)(data, mask)
    if isinstance(dtype, np.dtype) and dtype.kind in "iub":
        data = series.to_numpy(copy=True)
        mask = np.zeros(len(data), dtype=bool)
        data[at] = dtype.type(0)
        mask[at] = True
        return _nullable_dtype(dtype).construct_array_type()(data, mask)
    if isinstance(dtype, np.dtype) and dtype.kind in "fcmM":
        values = series.to_numpy(copy=True)
        if dtype.kind in "mM":
            values[at] = np.array("NaT", dtype=dtype)
        else:
            values[at] = np.nan
        return values
    if isinstance(dtype, pd.DatetimeTZDtype):
        values = array.copy()
        values[at] = pd.NaT
        return values
    if isinstance(dtype, pd.StringDtype) and dtype.storage == "python":
        values = array.copy()
        values[at] = pd.NA
        return values
    if isinstance(dtype, pd.ArrowDtype):
        blanked = _blank_arrow_extension(series, bad)
        if blanked is not None:
            return blanked
    objects = series.astype(object).to_numpy(copy=True)
    objects[np.array(pd.isna(series), dtype=bool)] = None
    objects[at] = None
    return objects


def _blank_arrow_extension(series: pd.Series, bad: list[int]) -> Any:
    """An ArrowDtype `series` with the cells at `bad` zeroed then null, or None for a type
    `blank_cells` cannot reset."""
    column = pa.chunked_array([pa.array(series.array, type=series.dtype.pyarrow_dtype)])
    failed = np.zeros(len(series), dtype=bool)
    failed[bad] = True
    blanked = blank_cells(column, pa.array(failed))
    if blanked is None:
        return None
    return pd.ArrowDtype(blanked.type).construct_array_type()(blanked)


def set_aside_failed(
    frame: pd.DataFrame,
    errors: Sequence[RowError],
    *,
    table: str,
    store: ExactOutputs | None,
    rows: Sequence[int] | np.ndarray[Any, Any] | None = None,
) -> None:
    """Capture each failed cell of `errors` into `store` and make it missing in `frame`.

    Per errored column, once: the store drops any value-bearing proof of the column (a proof
    outlives a missing frame cell, so this does not depend on capture), then each valid position
    is processed. A non-missing cell is captured at its full-table row (`rows[p]` for a gate
    subset, else `p`); a missing one is never captured, so an earlier capture is never replaced
    by null. The column is rebuilt with the failed slots missing and the backing bytes of every
    masked slot zero (`_with_cells_missing`), keeping index, name, survivors and width. A
    position outside the frame and a column it lacks are skipped. `store` may be None for a
    hand-built gate context: the subset is still vacated.
    """
    by_column: dict[str, set[int]] = {}
    for error in errors:
        by_column.setdefault(error.column, set()).add(error.row_index)
    for column, positions in by_column.items():
        if store is not None:
            store.drop_proof(table, column)
        for index in np.flatnonzero(np.asarray(frame.columns == column)):
            series = frame.iloc[:, int(index)]
            bad = sorted(p for p in positions if 0 <= p < len(series))
            cells = series.array
            # Storage with its own validity (masked or Arrow) tells a valid NaN from a missing
            # slot; any other storage has only the scalar missing rule.
            validity = (
                np.asarray(cells.isna(), dtype=bool)
                if isinstance(cells, _MASKED) or isinstance(series.dtype, pd.ArrowDtype)
                else None
            )
            for p in bad:
                value = _python_cell(cells[p])
                missing = bool(validity[p]) if validity is not None else is_null_cell(value)
                if store is not None and not missing:
                    store.set_aside(table, int(rows[p]) if rows is not None else p, column, value)
            frame.isetitem(int(index), _with_cells_missing(series, bad))
            if store is not None:
                store.mark_vacated(table, column)


def blank_cells(column: pa.ChunkedArray, failed: pa.Array) -> pa.ChunkedArray | None:
    """`column` with the `failed` cells zeroed then null, or None for a type with no flat zero.

    A null slot keeps its old bytes in the value buffer, and a pickle or IPC copy carries them,
    so a typed zero is written first. A null-typed column has no bytes and comes back unchanged."""
    kind = column.type
    if pa.types.is_null(kind):
        return column
    if pa.types.is_decimal(kind):
        return _blank_decimal(column, failed)
    caught: Exception | None = None
    zero: pa.Scalar[Any] | None = None
    try:
        zero = _zero(kind)
    except _ARROW_FAILURES as exc:
        caught = exc
    if caught is not None:
        from decoy_engine.internal.pandas_compat import raise_if_resource  # late: heavy import

        raise_if_resource(caught)  # an allocation failure stays a memory failure, value-free
    if zero is None:
        return None
    zeroed = pc.if_else(failed, zero, column)  # type: ignore[attr-defined, unused-ignore]
    blanked = pc.if_else(failed, pa.scalar(None, kind), zeroed)  # type: ignore[attr-defined, unused-ignore]
    # Arrow widens a decimal's precision through `if_else`; the column keeps its own type.
    return blanked if blanked.type == kind else blanked.cast(kind)


def _blank_decimal(column: pa.ChunkedArray, failed: pa.Array) -> pa.ChunkedArray:
    """`column` with the `failed` decimal cells zeroed then null, at the column's own type.

    Arrow's decimal `if_else` promotes the scale to at least zero and refuses a type whose
    precision then passes its limit (`decimal256(76, -1)`), so the value bytes are blanked as
    fixed-width binary of the same width and handed back as the decimal type. No decimal
    arithmetic runs; validity, offsets and neighbours are untouched."""
    kind = column.type
    raw_type = pa.binary(kind.byte_width)
    zero = pa.scalar(b"\0" * kind.byte_width, raw_type)
    chunks: list[pa.Array] = []
    start = 0
    for chunk in column.chunks:
        n = len(chunk)
        hit = failed.slice(start, n)
        start += n
        raw = pa.Array.from_buffers(raw_type, n, chunk.buffers()[:2], offset=chunk.offset)
        zeroed = pc.if_else(hit, zero, raw)  # type: ignore[attr-defined, unused-ignore]
        blanked = pc.if_else(hit, pa.scalar(None, raw_type), zeroed)  # type: ignore[attr-defined, unused-ignore]
        chunks.append(pa.Array.from_buffers(kind, n, blanked.buffers()[:2], offset=blanked.offset))
    return pa.chunked_array(chunks, type=kind)


def _zero(kind: pa.DataType) -> pa.Scalar[Any] | None:
    """A typed zero for `kind`, or None for a type whose value bytes have no flat zero."""
    if pa.types.is_boolean(kind):
        return pa.scalar(False, kind)
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return pa.scalar("", kind)
    if pa.types.is_binary(kind) or pa.types.is_large_binary(kind):
        return pa.scalar(b"", kind)
    if pa.types.is_fixed_size_binary(kind):
        return pa.scalar(b"\0" * kind.byte_width, kind)
    if pa.types.is_float16(kind):
        return pa.scalar(np.float16(0), kind)
    if pa.types.is_integer(kind) or pa.types.is_floating(kind):
        return pa.scalar(0, kind)
    if pa.types.is_date32(kind) or pa.types.is_time32(kind):
        return pa.scalar(0, pa.int32()).cast(kind)
    if (
        pa.types.is_date64(kind)
        or pa.types.is_time64(kind)
        or pa.types.is_timestamp(kind)
        or pa.types.is_duration(kind)
    ):
        return pa.scalar(0, pa.int64()).cast(kind)
    return None


def _at_field_type(value: Any, kind: pa.DataType) -> Any:
    """`value` as the assembler would have written it into a `kind` column, else `value` itself.

    A value Arrow cannot build at `kind` (an integer in a string field), a null-typed field and an
    integer a floating or decimal field cannot hold exactly all keep the captured value."""
    if pa.types.is_null(kind):
        return value
    caught: Exception | None = None
    built: Any = None
    try:
        built = pa.array([value], type=kind)[0].as_py()
    except _ARROW_FAILURES as exc:
        caught = exc
    if caught is not None:
        from decoy_engine.internal.pandas_compat import raise_if_resource  # late: heavy import

        raise_if_resource(caught)
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        try:
            if built is None or built != value:
                return value
        except _ARROW_FAILURES:
            return value
    return built


StrategyOf = tuple[str | None, Sequence[tuple[str, Any]]]


def repair_all_missing_types(
    table: pa.Table, strategies: Mapping[str, StrategyOf], source: pa.Schema
) -> tuple[pa.Table, frozenset[str]]:
    """`table` with each column of `strategies` that holds no cell given its strategy's declared
    output type, and the names it changed.

    A column whose every cell failed to mask is all missing, so its Arrow type no longer says what
    a populated column of the same strategy holds (text for a text strategy over any source). The
    one rule both routes apply: the pandas assembler and the native sink pass their own column
    selection, each with the source type `source` holds. A column the source lacks, or whose
    handler declares nothing (`_strategies.output_arrow_type`), stays as it is."""
    from decoy_engine.execution._strategies import output_arrow_type  # late: handlers import here

    repaired: set[str] = set()
    for name, (strategy, config) in strategies.items():
        if name not in table.column_names or name not in source.names:
            continue
        held = table.column(name)
        declared = output_arrow_type(strategy, config, source.field(name).type)
        if declared is not None and held.type != declared and held.null_count == len(held):
            table = table.set_column(table.schema.get_field_index(name), name, held.cast(declared))
            repaired.add(name)
    return table, frozenset(repaired)


class FailedCells:
    """Exact failed cells of one run: `{table: {row: {column: value}}}`, plus the columns the drain
    vacated per table and those of them whose type came from a declaration (`repaired`). Never part
    of a public result, record or error (the default object repr prints no value).

    A cell is kept from the point it is set aside to the quarantine entry that finally carries it,
    at its row of the live table; the rows follow the table when declared rendering drops some."""

    def __init__(self) -> None:
        self._cells: dict[str, dict[int, dict[str, Any]]] = {}
        self.vacated: defaultdict[str, set[str]] = defaultdict(set)
        self.repaired: defaultdict[str, set[str]] = defaultdict(set)

    def keep(self, table: str, row: int, column: str, value: Any) -> None:
        self._cells.setdefault(table, {}).setdefault(row, {})[column] = value

    def remap(self, table: str, new_of_old: Mapping[int, int]) -> None:
        """Re-key the kept cells of `table` by `new_of_old`; a row it lacks was removed."""
        rows = self._cells.get(table)
        if rows is not None:
            self._cells[table] = {new_of_old[r]: c for r, c in rows.items() if r in new_of_old}

    def release(self, table: str) -> None:
        self._cells.pop(table, None)
        self.vacated.pop(table, None)
        self.repaired.pop(table, None)

    def overlay(self, table: str, row: int, schema: pa.Schema) -> dict[str, Any]:
        """The kept cells of (`table`, `row`) for the columns of `schema` only, each as the output
        field's type would write it (`_at_field_type`).

        A `repaired` column's type was never written by a cell (every cell failed), so each value
        keeps the form it was captured in: a failed bytes cell stays bytes in a text field."""
        cells = self._cells.get(table, {}).get(row)
        if not cells:
            return {}
        declared = self.repaired.get(table, ())
        out: dict[str, Any] = {}
        for column, value in cells.items():
            position = schema.get_field_index(column)
            if position >= 0:
                kind = schema.field(position).type
                out[column] = value if column in declared else _at_field_type(value, kind)
        return out


_PENDING: ContextVar[FailedCells | None] = ContextVar("decoy_pending_failed_cells", default=None)


@contextmanager
def resident_failed_cells(store: FailedCells) -> Iterator[None]:
    """Hand `store` to the one `ExactOutputs` the next resident run builds (`take_failed_cells`)."""
    token = _PENDING.set(store)
    try:
        yield
    finally:
        _PENDING.reset(token)


def take_failed_cells() -> FailedCells:
    """The store a pipeline run handed over, once, else a fresh one.

    One-shot, so a run nested inside the handed-over one never shares its cells."""
    store = _PENDING.get()
    if store is None:
        return FailedCells()
    _PENDING.set(None)
    return store
