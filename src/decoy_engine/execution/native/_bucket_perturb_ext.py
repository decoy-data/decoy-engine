"""Native deterministic bucket_perturb, reusing `derive_index_batch`.

Phase 5 S-slate operator #1. The oracle (`transforms/bucket_perturb.py`)
moves each parseable date to a deterministic other day of its time bucket
(ISO week / calendar month / calendar quarter): parse the string, find the
bucket start and size, draw a keyed shift inside the bucket that is never 0,
add it, and strftime back; null rows stay null and a non-null row that does not parse is a
`format_error` row error (its text stays in the frame). The keyed
index is `int.from_bytes(derive(job_seed, namespace, canon(value))[:8],
"big") % (bucket_size - 1)`, which is exactly what the compiled `derive_index_batch`
kernel computes byte-for-byte (KAT-pinned, `_index_ext.py`; canonicalization
shared via `generation.pool._canonicalize._canonicalize_source`), so this
operator reuses that kernel and adds NO new Rust.

Two parity facts drive the design (both proven by the acceptance differential):

- PANDAS is the parse/format authority, not Arrow. Arrow's datetime parser and
  formatter differ from pandas on permissive input, unsupported directives, and
  error-to-null, so an Arrow round-trip could turn an oracle-valid date into a
  native parse-fail (or vice versa). Parse with the SAME
  `pd.to_datetime(values, format=date_format, errors="coerce")` and format with
  the SAME `strftime` the oracle uses.

- The bucket size VARIES per row (leap years): week is always 7; month is
  28/29/30/31; quarter is 90/91/92 (leap Q1). `derive_index_batch` takes a
  scalar `pool_size`, so the parseable rows are GROUPED by their distinct
  draw size (`bucket_size - 1`) and one batch call is made per size, then the
  indexes are scattered back order-preservingly and mapped to a shift by
  `offset_from_index`, the oracle's own rule.

Scope (docs/plans/2026-09-21-native-bucket-perturb.md, widened to the chunked
route by docs/plans/2026-10-04-c2-chunked-bucket-perturb.md): STRING source,
EXPLICIT date_format, full-frame AND chunked routes; every other shape declines
to the oracle at admission. The kernel takes a `DatePartition`, so it only ever sees rows the
column's `DateDomain` cleared; a date near a pandas bound is refused before it gets here. The runtime invariants below mirror `native_categorical`
so a malformed compiled kernel fails HERE, coded and fail-closed.
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine.generation.pool import GenerationError
from decoy_engine.transforms.date_preserve import DatePartition
from decoy_engine.transforms.date_shift import draw_size, offset_from_index

if TYPE_CHECKING:
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel

_EPOCH = datetime.date(1970, 1, 1)

# Bucket names accepted on the native route (admission enforces membership).
_WEEK = "week"
_MONTH = "month"
_QUARTER = "quarter"

# Days in each quarter by 0-based quarter index, NON-leap. Q1 gains a day in a
# leap year (Feb 29); every other quarter is leap-invariant. This reproduces
# `_bucket_start_and_size`'s quarter day-count without a per-row date subtraction
# (Q1=Jan-Mar=90/91, Q2=Apr-Jun=91, Q3=Jul-Sep=92, Q4=Oct-Dec=92).
_QUARTER_SIZE_BASE = np.array([90, 91, 92, 92], dtype=np.int64)


def has_timezone_directive(date_format: str) -> bool:
    """Whether `date_format` carries a real `%z`/`%Z` directive (skips `%%z`).

    A tz directive is declined to the oracle at admission: the oracle reduces
    every value to a naive `datetime.date` before strftime (dropping time AND
    tz), which this tz-preserving kernel cannot reproduce byte-for-byte.
    """
    i = 0
    while i < len(date_format) - 1:
        if date_format[i] == "%":
            if date_format[i + 1] in ("z", "Z"):
                return True
            i += 2  # consume the directive, incl. the escaped `%%`
            continue
        i += 1
    return False


def native_range_exceeded(partition: DatePartition) -> bool:
    """Whether any row to compute lies within the strategy's reach of a pandas Timestamp bound.

    The kernels do their date arithmetic on pandas Timestamps (1677-09-21 to 2262-04-11); near
    either bound that arithmetic wraps to a wrong date with no exception. The partition already
    refused such rows, so this is the second line: an internal invariant that never fires on a
    correct partition. A typed `date` does no Timestamp arithmetic and is not checked here; the
    date_shift kernel checks its own result (`shift_typed_days`)."""
    if partition.domain.kind == "date":
        return False
    rows = partition.compute_rows
    live = partition.valid[rows]
    if not live.any():
        return False
    days = partition.days[rows][live]
    down, up = partition.domain.reach
    return bool(days.min() < _PANDAS_MIN_DAY + down or days.max() > _PANDAS_MAX_DAY - up)


# The whole days holding the pandas Timestamp bounds (1677-09-21 00:12 and 2262-04-11 23:47).
_PANDAS_MIN_DAY = (pd.Timestamp.min.date() - _EPOCH).days
_PANDAS_MAX_DAY = (pd.Timestamp.max.date() - _EPOCH).days


def _bucket_start_and_size(
    parsed_valid: pd.DatetimeIndex, bucket: str
) -> tuple[pd.DatetimeIndex, np.ndarray]:
    """Vectorized `(bucket_start, bucket_size)` for the parseable rows,
    reproducing the oracle's per-row `_bucket_start_and_size` exactly.

    `parsed_valid` is normalized to midnight first so the arithmetic is on the
    calendar date alone (the oracle takes `parsed.iloc[i].date()`); the bucket
    math never reads a time component, and the perturbed result is a pure date.
    """
    d = parsed_valid.normalize()
    if bucket == _WEEK:
        # ISO week starts Monday (weekday() == 0), size 7.
        start = d - pd.to_timedelta(d.dayofweek, unit="D")
        return start, np.full(len(d), 7, dtype=np.int64)
    if bucket == _MONTH:
        # First of the month; size = calendar.monthrange(...)[1] == days_in_month.
        start = d - pd.to_timedelta(d.day - 1, unit="D")
        return start, d.days_in_month.to_numpy().astype(np.int64)
    if bucket == _QUARTER:
        month = d.month.to_numpy()
        year = d.year.to_numpy()
        q_idx = (month - 1) // 3  # 0=Q1 .. 3=Q4
        q_start_month = q_idx * 3 + 1
        start = pd.DatetimeIndex(
            pd.to_datetime(
                {"year": year, "month": q_start_month, "day": np.ones(len(d), dtype=np.int64)}
            )
        )
        leap = (year % 4 == 0) & ((year % 100 != 0) | (year % 400 == 0))
        size = _QUARTER_SIZE_BASE[q_idx] + ((q_idx == 0) & leap).astype(np.int64)
        return start, size
    # Admission guarantees membership; this is the fail-closed second line.
    raise GenerationError(
        code=reasons.runtime.BUCKET_PERTURB_UNRECOGNIZED_BUCKET,
        message=f"bucket_perturb reached the native kernel with unrecognized bucket {bucket!r}",
    )


def _grouped_offsets(
    valid_values: pa.Array,
    low: np.ndarray,
    high: np.ndarray,
    *,
    mask_key: bytes,
    namespace: str,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None,
) -> np.ndarray:
    """The keyed shift in days per parseable row, never 0.

    `low` and `high` are the days from each row's date to the first and the last day of its
    bucket. Groups rows by their distinct draw size and calls `derive_index_batch` once per
    size, scattering each group's uint64 indexes back to their original positions.
    Byte-identical to the oracle's per-row draw.
    """
    try:
        size = draw_size(low, high)
        indexes = np.empty(len(size), dtype=np.int64)
        for s in np.unique(size):
            group_mask = size == s
            subset = valid_values.filter(pa.array(group_mask))
            idx = index_kernel.derive_index_batch(
                subset,
                mask_key=mask_key,
                namespace=namespace,
                pool_size=int(s),
                native_threads=native_threads,
            )
            # Runtime invariants on the kernel's own result (mirroring
            # `native_categorical`): the type check is FIRST so a non-`pa.Array`
            # result cannot leak an uncoded AttributeError.
            if not isinstance(idx, pa.Array) or idx.type != pa.uint64():
                got = idx.type if isinstance(idx, pa.Array) else type(idx).__name__
                raise GenerationError(
                    code=reasons.runtime.INDEX_BATCH_TYPE_MISMATCH,
                    message=f"derive_index_batch returned {got}, expected a uint64 Arrow array",
                )
            if len(idx) != len(subset):
                raise GenerationError(
                    code=reasons.runtime.INDEX_BATCH_LENGTH_MISMATCH,
                    message=f"derive_index_batch returned {len(idx)} indices for {len(subset)} rows",
                )
            if idx.null_count != 0:
                # The subset is the non-null valid rows, so the kernel must return a
                # fully-valid offset column; a null here means a null-mask drift.
                raise GenerationError(
                    code=reasons.runtime.INDEX_BATCH_NULL_MASK_MISMATCH,
                    message="derive_index_batch returned a null offset for a non-null source row",
                )
            idx_np = idx.to_numpy(zero_copy_only=False)
            if idx_np.size and int(idx_np.max()) >= int(s):
                raise GenerationError(
                    code=reasons.runtime.INDEX_BATCH_OUT_OF_BOUNDS,
                    message=f"derive_index_batch returned an index >= draw size {int(s)}",
                )
            indexes[group_mask] = idx_np
        offsets: np.ndarray = offset_from_index(indexes, low, high)
        return offsets
    except BaseException:
        del mask_key
        raise


def native_bucket_perturb(
    *,
    partition: DatePartition,
    mask_key: bytes | None,
    namespace: str,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None = None,
    derive_calls: list[int] | None = None,
) -> tuple[pa.Array, tuple[int, ...]]:
    """Perturb a `pa.string()` date column onto the native lane (full-frame or one chunk).

    The `partition` is the batch the column's `DateDomain` cleared: it names the bucket and the
    format, holds the parse, the sentinel rows and the Arrow cells (`partition.arrow`). Sentinel
    rows are left out before anything is derived, so they never reach the kernel or the bucket
    arithmetic, and their source text is put back untouched. An all-sentinel batch makes no
    kernel call. Parses with pandas (the parse authority) in the partition, moves parseable rows
    to a keyed other day of their bucket via the compiled index kernel, and strftimes back with
    pandas (the format authority). Null rows keep their null; an unparseable non-null row keeps
    its original string (never re-formatted) and its position is returned, so the caller must
    route it as a row error. Output is pinned `pa.string()` per batch; the null-shape
    reconciliation to the oracle's data-dependent type happens afterwards: at full-frame final
    assembly (`_shadow_assembly.assemble_column`) and, per chunk, in the chunked masker
    (`_chunk_masking._mask_bucket_perturb`).

    `derive_calls`, when given, receives the number of compiled `derive_index_batch`
    calls this invocation made (zero for an empty, all-null or all-unparseable
    input). The chunked route reads it so its evidence only claims a compiled
    kernel when one ran.
    """
    try:
        if mask_key is None:  # pragma: no cover - require_mask_key never returns None
            raise AssertionError(
                "bucket_perturb reached with mask_key=None; require_mask_key always "
                "resolves a concrete key before the native route dispatches."
            )
        if native_range_exceeded(partition):  # pragma: no cover - the partition refuses these
            raise AssertionError("a date within reach of the pandas range reached the kernel.")
        domain = partition.domain
        bucket, date_format = domain.bucket, domain.date_format
        if bucket is None or date_format is None or partition.arrow is None:  # pragma: no cover
            raise AssertionError("bucket_perturb reached the kernel with an incomplete partition.")
        col: pa.Array = partition.arrow
        rest = col if not partition.sentinel_count else col.filter(pa.array(~partition.sentinels))

        # The partition holds the oracle's own series preparation: an extension-dtype column is
        # coerced to object, then parsed with the SAME pd.to_datetime call.
        series = partition.rest_source()
        parsed = partition.rest_parsed()

        null_mask = series.isna().to_numpy()
        # A parse-fail is a coerced NaT that was NOT already source-null. Neither is
        # perturbed; the parse-fails are returned as row error positions below.
        parse_failed = parsed.isna().to_numpy() & ~null_mask
        valid = ~(null_mask | parse_failed)

        # Start from the ORIGINAL values so null + parse-fail rows keep their text in the
        # frame; only the parseable rows are overwritten below.
        out = np.array(series.astype(object).to_numpy(copy=True), dtype=object)

        if valid.any():
            parsed_valid = pd.DatetimeIndex(parsed[valid].to_numpy())
            start, size = _bucket_start_and_size(parsed_valid, bucket)
            day = parsed_valid.normalize()
            low = (start - day).days.to_numpy().astype(np.int64)
            offsets = _grouped_offsets(
                rest.filter(pa.array(valid)),
                low,
                low + size - 1,
                mask_key=mask_key,
                namespace=namespace,
                index_kernel=index_kernel,
                native_threads=native_threads,
            )
            perturbed = day + pd.to_timedelta(offsets, unit="D")
            # pandas strftime (the format authority) over the perturbed dates, same
            # directive semantics as the oracle's per-row `perturbed.strftime(fmt)`.
            formatted = pd.DatetimeIndex(perturbed).strftime(date_format)
            out[valid] = np.asarray(formatted, dtype=object)
            if derive_calls is not None:
                derive_calls.append(int(np.unique(size).size))
        elif derive_calls is not None:
            derive_calls.append(0)

        format_errors = tuple(int(i) for i in partition.compute_rows[np.flatnonzero(parse_failed)])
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


__all__ = [
    "has_timezone_directive",
    "native_bucket_perturb",
    "native_range_exceeded",
]
