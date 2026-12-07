"""Native deterministic date_shift, reusing `derive_index_batch`.

The oracle (`execution/_strategies/_date_shift.py`) shifts each parseable date
by a keyed per-value offset in `[min_days, max_days]`:
`min_days + (int.from_bytes(derive(mask_key, namespace, canon(value))[:8],
"big") % range_size)`. With no `group_by` the digest input is the source value
itself, so the offset is exactly `derive_index_batch(source, pool_size=
range_size) + min_days`: the compiled kernel computes that reduction
byte-for-byte (KAT-pinned, `_index_ext.py`; canonicalization shared via
`generation.pool._canonicalize._canonicalize_source`). This operator therefore
reuses the audited HKDF-SHA256 -> HMAC envelope (`decoy-engine-native/src/
derive.rs`) and adds NO new Rust or crypto.

Established methodology: per-value keyed date shifting is the standard
de-identification technique (HIPAA Safe Harbor date-shift guidance: a
consistent keyed offset preserves intervals for the same source value). Parse
and format are delegated to pandas, the oracle's own authority, following the
`_bucket_perturb_ext.py` template: Arrow's datetime parser/formatter differs
from pandas on permissive input and unsupported directives, so the post-step
calls the SAME `pd.to_datetime(errors="coerce")`, `+ pd.to_timedelta(unit="D")`
and `.dt.strftime` sequence the oracle runs.

Row errors: a NON-null value that fails to parse under the explicit format is a
`format_error`. The oracle leaves the original value in its frame and records a
`RowError`; this operator does the same and returns the BATCH-LOCAL positions.
Dropping them would let an unparseable raw value reach the main output with the
job succeeding, so every caller must route them. The two callers differ on what
the positions mean afterwards:

- the full-frame coordinator (`_shadow_coordinator`) passes the whole column as
  one batch and rebases the positions to table-global indices;
- the chunked native route (`_chunk_masking._mask_date_shift`) passes one chunk
  and keeps the positions chunk-local, because the oracle chunked leg reports
  `row_index` within its chunk and never adds the chunk's global offset.

v1 scope (text column): STRING source, EXPLICIT `date_format` (no `%z`/`%Z`), no `group_by`,
integer `min_days`/`max_days` inside the pandas Timedelta range, on the full-frame
route and, per chunk, on the chunked route. Every other shape declines to the
oracle at admission (`date_shift_config_rejection`).

A typed date (`partition.domain.kind == "date"`) takes the typed branch: the keys come from the
partition's day numbers (`canonicalize_date_days`) and the days move in `shift_typed_days`, with
no parse and no format. The sequential route and the unified slice admit a typed `date32` column;
the chunked route still declines it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.contracts.format_error_reasons import format_error_reason as _leaf_reason
from decoy_engine.execution._operator_registry import NATIVE_OPERATORS, OPERATORS
from decoy_engine.execution._row_errors import RowError
from decoy_engine.execution.native._bucket_perturb_ext import native_range_exceeded
from decoy_engine.generation.pool import GenerationError, canonicalize_date_days
from decoy_engine.internal.pandas_compat import arrow_to_series
from decoy_engine.transforms.date_preserve import DatePartition
from decoy_engine.transforms.date_shift import order_window, shift_typed_days

if TYPE_CHECKING:
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel
    from decoy_engine.transforms.date_preserve import DateDomain

# What a failed Arrow conversion raises. A caller reads none of their text, which quotes the cell.
CONVERSION_ERRORS = (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError)

BUCKET_PERTURB_OPERATOR_ID = OPERATORS["bucket_perturb"].operator_id
DATE_SHIFT_OPERATOR_ID = OPERATORS["date_shift"].operator_id


def partition_of_source(
    domain: DateDomain, source: pa.Array | pa.ChunkedArray, *, table: str, column: str
) -> DatePartition:
    """The batch's rows split by the column's domain: sentinels, rows to compute, or a refusal."""
    array = source.combine_chunks() if isinstance(source, pa.ChunkedArray) else source
    series = arrow_to_series(array, on_unrepresentable=source_column_unrepresentable())
    return domain.partition(series, table=table, column=column, arrow=array)


def format_error_reason(operator_id: str) -> str:
    """The `format_error` reason text of the operator `operator_id`, owned by the leaf."""
    for spec in NATIVE_OPERATORS.values():
        if spec.operator_id == operator_id:
            return _leaf_reason(spec.strategy)
    raise LookupError(f"no operator is registered under id {operator_id!r}")


def format_error_row_errors(
    column: str, positions: Iterable[int], operator_id: str
) -> list[RowError]:
    """The one builder of `format_error` RowErrors for the native routes (sequential, chunked).

    One RowError per unparseable cell position, the reason picked by `format_error_reason`. No
    cell value is part of a record."""
    reason = format_error_reason(operator_id)
    return [
        RowError(column=column, row_index=int(pos), trigger="format_error", reason=reason)
        for pos in positions
    ]


def resolve_shift_range(min_days: int, max_days: int) -> tuple[int, int]:
    """`(min_days, range_size)` for bounds `shift_window` resolved: the offset draw covers
    `range_size` values from `min_days`. A reversed pair is ordered, so a caller that hands the
    kernel raw bounds still gets the oracle's window."""
    low, high = order_window(min_days, max_days)
    return low, high - low + 1


def _derive_offsets(
    values: pa.Array,
    *,
    range_size: int,
    mask_key: bytes,
    namespace: str,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None,
) -> np.ndarray:
    """The keyed `[0, range_size)` draw per (non-null, parseable) row, with the
    same runtime invariants `native_bucket_perturb` applies to the kernel's own
    result, so a malformed compiled kernel fails here, coded and fail-closed."""
    try:
        idx = index_kernel.derive_index_batch(
            values,
            mask_key=mask_key,
            namespace=namespace,
            pool_size=range_size,
            native_threads=native_threads,
        )
        # Type check FIRST so a non-`pa.Array` result cannot leak an uncoded
        # AttributeError from the checks below.
        if not isinstance(idx, pa.Array) or idx.type != pa.uint64():
            got = idx.type if isinstance(idx, pa.Array) else type(idx).__name__
            raise GenerationError(
                code=reasons.runtime.INDEX_BATCH_TYPE_MISMATCH,
                message=f"derive_index_batch returned {got}, expected a uint64 Arrow array",
            )
        if len(idx) != len(values):
            raise GenerationError(
                code=reasons.runtime.INDEX_BATCH_LENGTH_MISMATCH,
                message=f"derive_index_batch returned {len(idx)} indices for {len(values)} rows",
            )
        if idx.null_count != 0:
            raise GenerationError(
                code=reasons.runtime.INDEX_BATCH_NULL_MASK_MISMATCH,
                message="derive_index_batch returned a null offset for a non-null source row",
            )
        idx_np = idx.to_numpy(zero_copy_only=False)
        if idx_np.size and int(idx_np.max()) >= range_size:
            raise GenerationError(
                code=reasons.runtime.INDEX_BATCH_OUT_OF_BOUNDS,
                message=f"derive_index_batch returned an offset >= range_size {range_size}",
            )
        return idx_np
    except BaseException:
        del mask_key
        raise


def native_date_shift(
    *,
    partition: DatePartition,
    mask_key: bytes | None,
    namespace: str,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None = None,
    derive_calls: list[int] | None = None,
) -> tuple[pa.Array, tuple[int, ...]]:
    """Shift a `pa.string()` date column on the native lane (full-frame or one chunk).

    The `partition` is the batch the column's `DateDomain` cleared: it names the shift window and
    the format, holds the parse, the sentinel rows and the Arrow cells (`partition.arrow`).
    Returns `(out, format_error_positions)`: `out` is pinned `pa.string()` (the whole-column
    null-shape reconciliation to the oracle's data-dependent type happens at final assembly,
    `_shadow_assembly.assemble_column`), and `format_error_positions` are the 0-based positions
    WITHIN the batch of the non-null values that failed to parse. Null and unparseable rows keep
    their original value, as in the oracle.

    `derive_calls`, when given, receives the number of compiled `derive_index_batch`
    calls this invocation made: one when any row parsed, zero for an empty, all-null or
    all-unparseable input. The chunked route reads it so its evidence only claims a
    compiled kernel when one ran.

    Sentinel rows (D1c) are left out before parsing, so they never reach the kernel, the date
    arithmetic or the whole-column strftime, are never format errors, and keep their source text.
    """
    try:
        if mask_key is None:  # pragma: no cover - require_mask_key never returns None
            raise AssertionError(
                "date_shift reached with mask_key=None; require_mask_key always "
                "resolves a concrete key before the native route dispatches."
            )
        if native_range_exceeded(partition):  # pragma: no cover - the partition refuses these
            raise AssertionError("a date within reach of the pandas range reached the kernel.")
        domain = partition.domain
        if domain.kind == "date":
            # The typed branch: keyed offsets from the day numbers, then the one arithmetic. A
            # null is not a live row and a sentinel row is not in `compute_rows`, so both keep
            # their source value. A non-null cell that is not a date (an object column can hold
            # one) is a format error, as in the oracle. The array holds null there, because a
            # `date32` array cannot carry the source cell: the caller puts it back.
            if domain.window is None:  # pragma: no cover - a date_shift domain carries its window
                raise AssertionError("a date_shift partition carries no shift window")
            typed_min, typed_range = resolve_shift_range(*domain.window)
            rows = partition.compute_rows
            live = partition.valid[rows]
            typed_offsets = np.zeros(len(rows), dtype=np.int64)
            if live.any():
                typed_offsets[live] = (
                    _derive_offsets(
                        canonicalize_date_days(partition.days[rows[live]]),
                        range_size=typed_range,
                        mask_key=mask_key,
                        namespace=namespace,
                        index_kernel=index_kernel,
                        native_threads=native_threads,
                    ).astype(np.int64)
                    + typed_min
                )
            if derive_calls is not None:
                derive_calls.append(int(live.any()))
            source_null = partition.source.isna().to_numpy()[rows]
            typed_errors = tuple(int(i) for i in rows[~live & ~source_null])
            return shift_typed_days(partition=partition, offsets=typed_offsets), typed_errors
        date_format = domain.date_format
        if (
            domain.window is None or date_format is None or partition.arrow is None
        ):  # pragma: no cover
            raise AssertionError("date_shift reached the kernel with an incomplete partition.")
        min_days, range_size = resolve_shift_range(*domain.window)
        col: pa.Array = partition.arrow
        rest = col if not partition.sentinel_count else col.filter(pa.array(~partition.sentinels))

        # The oracle's own series preparation, done once in the partition.
        series = partition.rest_source()
        parsed = partition.rest_parsed()
        unusable = parsed.isna().to_numpy()
        source_null = series.isna().to_numpy()

        # Unusable rows get a zero shift, exactly as the oracle's per-row loop does,
        # so the vectorized add below is the same operation over the same inputs.
        shifts = np.zeros(len(series), dtype=np.int64)
        usable = ~unusable
        if usable.any():
            offsets = _derive_offsets(
                rest.filter(pa.array(usable)),
                range_size=range_size,
                mask_key=mask_key,
                namespace=namespace,
                index_kernel=index_kernel,
                native_threads=native_threads,
            )
            shifts[usable] = offsets.astype(np.int64) + min_days
        if derive_calls is not None:
            derive_calls.append(int(usable.any()))

        shifted = parsed + pd.to_timedelta(shifts, unit="D")
        formatted = shifted.dt.strftime(date_format)

        out = np.array(series.astype(object).to_numpy(copy=True), dtype=object)
        if usable.any():
            out[usable] = np.asarray(formatted.to_numpy()[usable], dtype=object)

        format_errors = tuple(
            int(i) for i in partition.compute_rows[np.flatnonzero(unusable & ~source_null)]
        )
        computed = pa.array(out, type=pa.string())
        if not partition.sentinel_count:
            return computed, format_errors
        return (
            pc.replace_with_mask(  # type: ignore[attr-defined, unused-ignore]
                col.cast(pa.string()), pa.array(~partition.sentinels), computed
            ),
            format_errors,
        )
    except BaseException:
        del mask_key
        raise


def date_shift_input(
    series: pd.Series[Any],
    decision: Any,
    domain: DateDomain,
    pin: Callable[[pd.Series[Any], Any], pa.Array],
) -> pa.Array | None:
    """The Arrow input of a date_shift column, or None when the partition reads the cells itself.

    A text domain takes the pinned conversion unchanged. A typed domain converts only a column
    that is already date-typed: PyArrow reads the integer 10957 as 2000-01-01, so converting an
    object column would shift a cell that is not a date. With no array the partition checks every
    cell with its per-cell date test, so a non-date cell stays a row error. The conversion error is
    dropped unread because its text quotes the offending cell."""
    if domain.kind != "date":
        return pin(series, decision)
    dtype = series.dtype
    if not (
        pd.api.types.is_datetime64_any_dtype(dtype)
        or (isinstance(dtype, pd.ArrowDtype) and pa.types.is_date(dtype.pyarrow_dtype))
    ):
        return None
    try:
        return pa.array(series, type=pa.date32(), from_pandas=True)
    except CONVERSION_ERRORS:
        return None


def restore_source_cells(
    out: pa.Array, series: pd.Series[Any], positions: Iterable[int], partition: Any = None
) -> list[Any]:
    """The output cells, with every cell the kernel did not shift keeping its source value.

    A `date32` array cannot hold a cell that is not a date, a null as `pd.NA`, or the time of
    day on a sentinel `datetime`. A typed partition therefore starts from the source cells and
    replaces only the valid, non-sentinel positions with the shifted dates, so the types match
    the Python handler. A text partition holds the source text in `out`, so only the format-error
    positions are put back."""
    if partition is not None and partition.domain.kind == "date":
        cells = series.astype(object).tolist()
        rows = partition.compute_rows
        moved = rows[partition.valid[rows]]
        shifted = out.take(pa.array(moved, type=pa.int64())).to_pylist()
        for pos, value in zip(moved.tolist(), shifted, strict=True):
            cells[pos] = value
        return cells
    cells = out.to_pylist()
    for pos in positions:
        cells[pos] = series.iloc[pos]
    return cells


__all__ = [
    "BUCKET_PERTURB_OPERATOR_ID",
    "CONVERSION_ERRORS",
    "DATE_SHIFT_OPERATOR_ID",
    "date_shift_input",
    "format_error_reason",
    "format_error_row_errors",
    "native_date_shift",
    "partition_of_source",
    "resolve_shift_range",
    "restore_source_cells",
]
