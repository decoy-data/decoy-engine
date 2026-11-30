"""Day-number readers for the date range check: calendar days of typed, parsed and far text cells.

Split from ``date_preserve`` to keep that module under its size goal. Nothing here knows a
strategy or a range; it turns a cell into a whole day number and says whether the cell holds one.
"""

from __future__ import annotations

import datetime
import re
from typing import Any

import numpy as np
import pandas as pd

_EPOCH = datetime.date(1970, 1, 1)
_PANDAS_ONLY_FORMATS = frozenset({"ISO8601", "mixed"})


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
_FRACTION = re.compile(r"(\.\d{6})\d+")


def _calendar_parse(text: str, date_format: str) -> datetime.date | None:
    """The calendar date of ``text`` under ``date_format`` with Python's year range, or None.

    pandas holds only 1677 to 2262, so a far date comes back NaT there. This reads the same token
    with the standard library: ``strptime`` for a real pattern (a fraction longer than six digits
    is cut to six when the pattern has ``%f``), ``fromisoformat`` for the pandas-only names
    ``ISO8601`` and ``mixed``. A token that fails here is genuinely malformed.
    """
    try:
        if date_format in _PANDAS_ONLY_FORMATS:
            return datetime.datetime.fromisoformat(
                _FRACTION.sub(r"\1", text).replace("Z", "+00:00")
            ).date()
        try:
            return datetime.datetime.strptime(text, date_format).date()
        except ValueError:
            if "%f" not in date_format:
                return None
            return datetime.datetime.strptime(_FRACTION.sub(r"\1", text), date_format).date()
    except (ValueError, OverflowError):
        return None
