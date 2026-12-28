"""bucket_perturb datetime strategy (SP-08b / P5.B.datetime): coarse time-bucket generalization.

Generalises a date column by moving each value to another day of its time bucket (ISO
week, calendar month, or calendar quarter). The bucket boundary is determined by the
input date; the day within the bucket is derived deterministically from
``derive(job_seed, namespace, value)`` so the same input value always maps to the same
output day. The source's own day is never drawn, and every other day of the bucket has the
same chance (``draw_size`` and ``offset_from_index`` of ``transforms.date_shift``).

Intended use: break sub-bucket temporal precision while preserving coarse ordering
and temporal density (values in Q3 stay in Q3; values in the same month stay in
that month). Complementary to ``date_shift`` which preserves exact cross-record
ordering but shifts all dates by a bounded amount.

Bucket sizes:
  week    -- ISO 8601 week (Monday=day 0, Sunday=day 6). Output day in [0, 6].
  month   -- Calendar month. Output day in [1, days_in_month].
  quarter -- Calendar quarter (Q1=Jan-Mar, Q2=Apr-Jun, Q3=Jul-Sep, Q4=Oct-Dec).
             Output day in [1, days_in_quarter].

Determinism: uses ``decoy_engine.determinism.derive`` (S3 / HKDF-SHA256)
  which follows the same keying contract as date_shift and hash strategies.
  Same (job_seed, namespace, value) -> same bucket offset across all runs.

Null values stay null. A non-null value that does not parse under the format is a row
error (same contract as date_shift): the caller passes a ``format_errors`` list and the
transform appends the position; the cell is left as it was in the frame and the run's
row-error policy decides fail or quarantine. With no format at all the transform refuses.

Pattern: ISO 8601 calendar period partitioning (ISO 8601, https://www.iso.org/iso-8601-date-and-time-format.html).
  The output shows the bucket of the source date, and the source day is another day of it.
"""

from __future__ import annotations

import calendar
import datetime
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.determinism import derive
from decoy_engine.generation.pool._canonicalize import _canonicalize_source
from decoy_engine.transforms.date_preserve import DatePartition, preserve_config_problem
from decoy_engine.transforms.date_shift import draw_size, offset_from_index
from decoy_engine.transforms.dates._format_rule import date_format_problem

# Supported bucket names and their corresponding date-truncation strategies.
# As text for a message, in order of size; the option lists read them too.
BUCKET_NAMES = (SafeText.const("week"), SafeText.const("month"), SafeText.const("quarter"))
DEFAULT_BUCKET = "month"
_VALID_BUCKETS = frozenset(map(str, BUCKET_NAMES))
VALID_BUCKETS = _VALID_BUCKETS  # public alias for the strategy catalog
# The refusal text for a config `validate_bucket_perturb_config` rejects. Fixed, so a re-raise
# never copies the validator's message (which can quote a configured value).
BUCKET_PERTURB_INVALID_CONFIG_TEXT = (
    f"bucket_perturb: provider_config is invalid. bucket must be one of {sorted(_VALID_BUCKETS)}; "
    "check date_format and preserve_values."
)

# Quarter start month by quarter index (0-based: 0=Q1, 1=Q2, 2=Q3, 3=Q4).
_QUARTER_START_MONTH = [1, 4, 7, 10]


def _bucket_start_and_size(date: datetime.date, bucket: str) -> tuple[datetime.date, int]:
    """Return the bucket start date and the number of days in the bucket.

    Args:
        date: The input date.
        bucket: One of ``"week"``, ``"month"``, or ``"quarter"``.

    Returns:
        ``(bucket_start, bucket_size_days)`` where ``bucket_start`` is the first
        day of the bucket and ``bucket_size_days`` is the number of days in it.
    """
    if bucket == "week":
        # ISO week starts on Monday (weekday() == 0).
        start = date - datetime.timedelta(days=date.weekday())
        return start, 7

    if bucket == "month":
        start = datetime.date(date.year, date.month, 1)
        _, days_in_month = calendar.monthrange(date.year, date.month)
        return start, days_in_month

    if bucket == "quarter":
        q_idx = (date.month - 1) // 3  # 0=Q1, 1=Q2, 2=Q3, 3=Q4
        q_start_month = _QUARTER_START_MONTH[q_idx]
        start = datetime.date(date.year, q_start_month, 1)
        # Compute quarter size: count days from start of quarter to end of last month.
        end_month = q_start_month + 2
        _, days_in_end_month = calendar.monthrange(date.year, end_month)
        end = datetime.date(date.year, end_month, days_in_end_month)
        size = (end - start).days + 1
        return start, size

    # Defense-in-depth: an unrecognized bucket must never silently coarsen.
    # validate_bucket_perturb_config should catch this before apply_bucket_perturb
    # is called; this raise is the second line of defense.
    raise ValueError(
        f"bucket_perturb: unrecognized bucket {bucket!r}. "
        f"Supported values: {sorted(_VALID_BUCKETS)}."
    )


def _perturb_date(
    date: datetime.date,
    bucket: str,
    job_seed: bytes,
    namespace: str,
    value_str: str,
) -> datetime.date:
    """Derive a deterministic other day of the date's bucket.

    The bucket is a shift window around the date: from its first day (0 or fewer days away) to
    its last. ``derive(job_seed, namespace, value_str)`` picks one shift of that window other
    than 0. Same inputs -> same output (full determinism across runs and instances).

    Args:
        date: The input date.
        bucket: One of ``"week"``, ``"month"``, ``"quarter"``.
        job_seed: 32-byte entropy from the job seed envelope.
        namespace: Column namespace (required; ensures cross-column isolation).
        value_str: Canonical string representation of the source value.

    Returns:
        A date within the same bucket as ``date``, and not ``date``.
    """
    try:
        bucket_start, bucket_size = _bucket_start_and_size(date, bucket)
        low = (bucket_start - date).days
        high = low + bucket_size - 1
        digest = derive(job_seed, namespace, _canonicalize_source(value_str))
        index = int.from_bytes(digest[:8], "big") % draw_size(low, high)
        return date + datetime.timedelta(days=offset_from_index(index, low, high))
    except BaseException:
        del job_seed
        raise


def require_date_format(date_format: Any) -> str:
    """The text format, or a refusal: the strategy never detects a format from the cells.

    Every caller that parses text dates goes through here, so a missing, blank or non-text
    format is refused the same way on every route. The message holds no value.
    """
    if isinstance(date_format, str) and date_format.strip():
        return date_format
    raise ExecutionError(
        code=reasons.runtime.BUCKET_PERTURB_REQUIRES_DATE_FORMAT,
        message=(
            "bucket_perturb needs provider_config.date_format, the strftime format of its dates."
        ),
    )


def _report_failed(
    failed: list[int],
    format_errors: list[int] | None,
    *,
    typed: bool = False,
) -> None:
    """Record failed positions, or refuse when the caller has nowhere to report them.

    ``typed`` picks which fixed phrase finishes the count in the refusal text.
    """
    cause = "are not dates" if typed else "do not parse under date_format"
    if not failed:
        return
    if format_errors is None:
        raise ExecutionError(
            code=reasons.runtime.BUCKET_PERTURB_UNPARSEABLE_NO_ROW_CHANNEL,
            message=(
                f"bucket_perturb: {len(failed)} non-null value(s) {cause} "
                "and this route has no row error channel."
            ),
        )
    format_errors.extend(failed)


def _scatter(partition: DatePartition, computed: pd.Series) -> pd.Series:
    """``computed`` (one value per row to compute) on the whole batch, sentinel rows rendered."""
    if not partition.sentinel_count:
        return computed
    result = partition.source.astype(object).copy()
    result.iloc[partition.compute_rows] = computed.to_numpy(dtype=object)
    result.iloc[np.flatnonzero(partition.sentinels)] = partition.render_sentinels()
    return result


def apply_bucket_perturb(
    *,
    partition: DatePartition,
    job_seed: bytes,
    namespace: str,
    format_errors: list[int] | None = None,
) -> pd.Series:
    """Apply bucket_perturb to the text dates a ``DatePartition`` cleared.

    Each value moves to a deterministic other day of its time bucket and is reformatted.
    Nulls stay null and sentinel rows come back as their rendered source. A non-null value that
    does not parse has its position (within the partitioned batch) appended to ``format_errors``;
    it is never perturbed and never silently kept. The bucket, the format and the parse come from
    the partition, so no caller can compute a date the domain refused.

    Args:
        partition: The batch, split by ``DateDomain.partition``.
        job_seed: 32-byte job seed bytes (from the plan's SeedEnvelope).
        namespace: Column namespace for derive() isolation. Required.
        format_errors: Receives the 0-based positions of non-null values that did not
            parse. When None and any value fails to parse, the call raises, so a route
            with no row-error channel cannot lose them.

    Returns:
        A new pandas Series, one value per row of the batch (same format as input).

    Raises:
        ExecutionError: the format is not a non-blank string
            (``bucket_perturb_requires_date_format``), or a value failed to parse with nowhere
            to report it (``bucket_perturb_unparseable_no_row_channel``). Neither message
            holds a value.
    """
    try:
        domain = partition.domain
        fmt = require_date_format(domain.date_format)
        bucket = _bucket_of(partition)
        series = partition.rest_source()
        parsed = partition.rest_parsed()
        null_mask = series.isna()
        parse_failed = parsed.isna() & ~null_mask

        str_values = series.astype(str)
        result = series.astype(object).copy()

        failed = [int(partition.compute_rows[i]) for i in parse_failed.to_numpy().nonzero()[0]]
        _report_failed(failed, format_errors)

        for i in range(len(series)):
            if null_mask.iloc[i] or parse_failed.iloc[i]:
                continue  # null stays null; a failed parse is reported above, never perturbed
            orig_date = parsed.iloc[i].date()
            value_str = str_values.iloc[i]
            perturbed = _perturb_date(orig_date, bucket, job_seed, namespace, value_str)
            result.iloc[i] = perturbed.strftime(fmt)

        return _scatter(partition, result)
    except BaseException:
        del job_seed
        raise


def _bucket_of(partition: DatePartition) -> str:
    bucket = partition.domain.bucket
    if bucket is None:  # pragma: no cover - a bucket_perturb domain always carries its bucket
        raise AssertionError("a bucket_perturb partition carries no bucket")
    return bucket


def apply_bucket_perturb_dates(
    *,
    partition: DatePartition,
    job_seed: bytes,
    namespace: str,
    format_errors: list[int] | None = None,
) -> pd.Series:
    """Apply bucket_perturb to a column the plan proves is already a date.

    The cells are ``datetime.date`` values, so nothing is parsed and no format is read. A
    perturbed date is a ``datetime.date`` again, so the column keeps its type. The digest input
    is the date's ISO text, the same bytes a text column holding that ISO date gives. Nulls stay
    null and sentinel rows come back as their rendered source. A non-null cell that is not a date
    has its position appended to ``format_errors`` and keeps its source value. The partition
    proved every date lies a bucket inside years 1 to 9999, so the arithmetic cannot leave them.

    Raises:
        ExecutionError: a cell failed with nowhere to report it
            (``bucket_perturb_unparseable_no_row_channel``).
    """
    try:
        bucket = _bucket_of(partition)
        series = partition.rest_source()
        cells = list(series.astype(object))
        null_mask = series.isna().to_numpy()
        failed: list[int] = []
        for i, cell in enumerate(cells):
            if null_mask[i]:
                continue
            if isinstance(cell, datetime.datetime):
                cell = cell.date()  # a naive timestamp has no ISO date text; its calendar date does
            if not isinstance(cell, datetime.date):
                failed.append(int(partition.compute_rows[i]))
                continue
            cells[i] = _perturb_date(cell, bucket, job_seed, namespace, cell.isoformat())
        _report_failed(failed, format_errors, typed=True)
        return _scatter(partition, pd.Series(cells, index=series.index, dtype=object))
    except BaseException:
        del job_seed
        raise


def validate_bucket_perturb_config(cfg: dict[str, Any], shape: ColumnShape | None = None) -> None:
    """Validate bucket_perturb config dict; raise ValueError on any invalid field.

    Args:
        cfg: Raw config dict with keys ``bucket`` and optionally ``date_format``.
        shape: The column's plan-proven shape, when the caller has it. A date column needs no
            ``date_format`` for its ``preserve_values``.

    Raises:
        ValueError: ``bucket`` is missing or not a supported value,
            ``date_format`` cannot write a date back or is too coarse for the bucket, or
            ``preserve_values`` is invalid.
    """
    bucket = cfg.get("bucket")
    if not bucket:
        raise ValueError(
            f"bucket_perturb: 'bucket' is required. Supported values: {sorted(_VALID_BUCKETS)}."
        )
    if bucket not in _VALID_BUCKETS:
        raise ValueError(
            f"bucket_perturb: unsupported bucket {bucket!r}. "
            f"Supported values: {sorted(_VALID_BUCKETS)}."
        )
    if "date_format" in cfg:
        problem = date_format_problem(cfg["date_format"], bucket=bucket)
        if problem is not None:
            raise ValueError(f"bucket_perturb: {problem}")
    problem = preserve_config_problem(cfg, shape)
    if problem is not None:
        raise ValueError(f"bucket_perturb: {problem}")
