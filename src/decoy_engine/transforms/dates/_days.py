"""Day-number readers for the date range check: calendar days of typed, parsed and far text cells.

Nothing here knows a strategy or a range. It turns a cell into a whole day number, says whether
the cell holds one, and parses text without raising at the pandas bounds. The range owner is
``transforms.date_preserve``.
"""

from __future__ import annotations

import datetime
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
from pandas.errors import OutOfBoundsDatetime
from pytz.exceptions import InvalidTimeError  # type: ignore[import-untyped]

from decoy_engine.contracts.calendar_dates import parse_source_dates

# The day of a far cell whose calendar date strptime cannot read. No sentinel matches it, and it is
# outside every range, so the cell is refused.
FAR_UNKNOWN_DAY = int(np.iinfo(np.int64).max)
_EPOCH = datetime.date(1970, 1, 1)

# What pandas raises for a cell it cannot hold, bar OutOfBoundsDatetime. pytz's DST errors
# (a spring-gap or autumn-fold wall time under a named zone) are not ValueError subclasses.
_MALFORMED = (ValueError, InvalidTimeError)


def _is_typed_date(value: Any) -> bool:
    """A date-like object (not a string). ``pd.NaT`` subclasses ``datetime`` but is missing."""
    return isinstance(value, datetime.date) and value is not pd.NaT


def _calendar_date(value: datetime.date) -> datetime.date:
    return value.date() if isinstance(value, datetime.datetime) else value


def _day_number(value: datetime.date) -> int:
    """Whole days since 1970-01-01. ``datetime.date`` holds years 1 to 9999, so no ns bound."""
    return (value - _EPOCH).days


def _local_days(parsed: pd.Series) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
    """The local calendar day number of each parsed cell, and which cells hold one (not NaT).

    A zoned cell counts by its local wall-clock date, the same date the strategy shifts.
    """
    n = len(parsed)
    days = np.zeros(n, dtype=np.int64)
    if pd.api.types.is_datetime64_any_dtype(parsed.dtype):
        naive = (
            parsed.dt.tz_localize(None) if isinstance(parsed.dtype, pd.DatetimeTZDtype) else parsed
        )
        values = naive.to_numpy()
        valid = ~np.isnat(values)
        # Floor-divide the integer ticks: numpy's cast to days wraps near the ns minimum.
        per_day = _TICKS_PER_DAY[np.datetime_data(values.dtype)[0]]
        days[valid] = values[valid].astype(np.int64) // per_day
        return days, valid
    valid = np.zeros(n, dtype=bool)  # mixed UTC offsets leave an object column of datetimes
    for i, cell in enumerate(parsed.to_numpy(dtype=object)):
        if cell is pd.NaT or cell is None or pd.isna(cell):
            continue
        days[i] = _day_number(_calendar_date(cell))
        valid[i] = True
    return days, valid


def _typed_days(values: pd.Series) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
    """The calendar day number of each ``datetime.date`` cell, and which cells hold a date."""
    n = len(values)
    days = np.zeros(n, dtype=np.int64)
    valid = np.zeros(n, dtype=bool)
    for i, cell in enumerate(values.to_numpy(dtype=object)):
        if _is_typed_date(cell):
            days[i] = _day_number(_calendar_date(cell))
            valid[i] = True
    return days, valid


_TICKS_PER_DAY = {
    "D": 1,
    "s": 86_400,
    "ms": 86_400_000,
    "us": 86_400_000_000,
    "ns": 86_400_000_000_000,
}


# The two literals pandas reads as the current clock time even under an explicit format.
_CLOCK_TOKENS = frozenset({"now", "today"})


def _parse_text(source: pd.Series, date_format: str | None) -> pd.Series:
    """``pd.to_datetime(errors="coerce")``, kept total at the pandas bounds.

    A zoned cell next to a bound can raise ``ValueError`` instead of coercing. Then each cell is
    parsed alone and a failing cell becomes NaT, so the far-date reader and the range check see
    it exactly as they see any other cell pandas cannot hold. The literals ``now`` and ``today``
    are not dates: pandas reads them as the clock, so they are masked to missing first. A batch
    that parses to an object column (mixed UTC offsets) is parsed again cell by cell, because
    pandas 1.5 reparses such a batch without the declared format.
    """
    clock = source.isin(_CLOCK_TOKENS)
    if bool(clock.any()):
        source = source.mask(clock)
    try:
        parsed = parse_source_dates(source, format=date_format)
    except _MALFORMED:
        return _parse_each(source, date_format)
    if parsed.dtype == object:
        return _parse_each(source, date_format)
    return parsed


def _parse_each(source: pd.Series, date_format: str | None) -> pd.Series:
    cells = []
    for cell in source.to_numpy(dtype=object):
        try:
            cells.append(parse_source_dates(pd.Series([cell]), format=date_format).iloc[0])
        except _MALFORMED:
            cells.append(pd.NaT)
    # Let pandas infer the dtype: one zone with NaT stays a zoned column the strategies read,
    # and mixed offsets still come back as an object column.
    return pd.Series(cells, index=source.index)


def offset_groups(parsed: pd.Series) -> list[tuple[np.ndarray[Any, Any], pd.Series]]:
    """Split a parsed text column by the UTC offset each cell was written with.

    A naive column, or a zoned one at a fixed offset, is one group of every row (the same Series).
    Otherwise each non-missing datetime cell is keyed by its own ``utcoffset()`` and each group
    comes back in that fixed offset, in first-seen order, with the positions it came from.
    """
    dtype = parsed.dtype
    if pd.api.types.is_datetime64_dtype(dtype) or (
        isinstance(dtype, pd.DatetimeTZDtype) and isinstance(dtype.tz, datetime.timezone)
    ):
        return [(np.arange(len(parsed)), parsed)]
    keys: dict[datetime.timedelta | None, list[int]] = {}
    cells = parsed.to_numpy(dtype=object)
    for i, cell in enumerate(cells):
        if not isinstance(cell, datetime.datetime) or cell is pd.NaT:
            continue
        keys.setdefault(cell.utcoffset(), []).append(i)
    groups: list[tuple[np.ndarray[Any, Any], pd.Series]] = []
    for offset, rows in keys.items():
        part = [cells[i] for i in rows]
        if offset is None:
            series = pd.Series(part, index=parsed.index[rows])
        else:
            zone = datetime.timezone(offset)
            series = pd.Series(
                [pd.Timestamp(c).tz_convert(zone) for c in part], index=parsed.index[rows]
            )
        groups.append((np.array(rows, dtype=np.intp), series))
    return groups


def _calendar_parse(text: str, date_format: str) -> datetime.date | None:
    """The calendar date of ``text`` under ``date_format`` with Python's year range, or None.

    Only a far cell reaches here, to give a declared sentinel its day. It is one ``strptime``
    attempt; a token it cannot read has an unknown day, never a different class.
    """
    try:
        return datetime.datetime.strptime(text, date_format).date()
    except ValueError:
        return None


def _out_of_bounds(text: str, date_format: str) -> bool:
    """Whether pandas rejects ``text`` because the date is outside its range, not because it is bad.

    pandas is the only judge: ``OutOfBoundsDatetime`` is the one out-of-range signal. Any other
    failure is a malformed cell, including pytz's DST errors. A zoned cell at the ns bound raises
    a plain ``ValueError`` even under ``errors="coerce"``, and that also counts as out of range.
    The pandas exception is never chained or logged, because its message holds the cell text.
    """
    try:
        parse_source_dates(text, format=date_format, errors="raise")
    except OutOfBoundsDatetime:
        return True
    except _MALFORMED:
        try:
            parse_source_dates(pd.Series([text]), format=date_format)
        except ValueError:
            return True
        except InvalidTimeError:
            return False
        return False
    return False


def _far_day(text: str, date_format: str) -> int | None:
    """The day number of an out-of-range cell, ``FAR_UNKNOWN_DAY`` if unreadable, None if in range."""
    if not _out_of_bounds(text, date_format):
        return None
    calendar = _calendar_parse(text, date_format)
    return FAR_UNKNOWN_DAY if calendar is None else _day_number(calendar)


def _date32_days(arrow: Any) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]] | None:
    """The day number and the not-null mask of a ``date32`` array, or None for any other input.

    The same pair ``_typed_days`` gives for the same cells, read without a per-cell loop."""
    if not isinstance(arrow, pa.Array) or not pa.types.is_date32(arrow.type):
        return None
    days = arrow.cast(pa.int32()).fill_null(0).to_numpy(zero_copy_only=False)
    valid = arrow.is_valid().to_numpy(zero_copy_only=False)
    return np.array(days, dtype=np.int64), np.array(valid, dtype=bool)


def shift_date_text(dt: datetime.datetime, days: int, fmt: str) -> str | None:
    """`dt` plus `days` printed with `fmt`, or None when the sum leaves years 1 to 9999.

    The None is returned after the handler closes, so no OverflowError context is kept.
    glibc strftime drops the zero padding of ``%Y`` below year 1000, so the year is padded here.
    """
    try:
        shifted = dt + datetime.timedelta(days=days)
    except OverflowError:
        shifted = None
    if shifted is None:
        return None
    return shifted.strftime(fmt.replace("%Y", f"{shifted.year:04d}"))
