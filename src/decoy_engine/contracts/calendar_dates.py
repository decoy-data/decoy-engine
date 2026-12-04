"""Read a column of dates by calendar day, not by nanosecond.

A `datetime.date` cell that pandas cannot hold (9999-12-31) turns into NaT under `pd.to_datetime`,
so a fit that parses first drops the row without a word. The fit and the profiler read these
columns here instead: the year, month and day of each cell, taken from the cell itself.

A column counts as calendar dates when it is an object column whose cells are all exactly
`datetime.date` (a `datetime.datetime` is a timestamp and keeps the pandas path).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import pandas as pd


def holds_calendar_dates(non_null: pd.Series) -> bool:
    """True for a non-empty object column whose every cell is a plain `datetime.date`."""
    return bool(
        non_null.dtype == object
        and len(non_null) > 0
        and all(type(cell) is date for cell in non_null.tolist())
    )


def day_parts(non_null: pd.Series) -> tuple[Any, Any, Any]:
    """The `(year, month, day)` integer arrays of a column of dates or timestamps."""
    if non_null.dtype == object:
        cells = non_null.tolist()
        years = np.fromiter((c.year for c in cells), dtype=np.int64, count=len(cells))
        months = np.fromiter((c.month for c in cells), dtype=np.int64, count=len(cells))
        days = np.fromiter((c.day for c in cells), dtype=np.int64, count=len(cells))
        return years, months, days
    stamps = pd.DatetimeIndex(non_null)
    return stamps.year.to_numpy(), stamps.month.to_numpy(), stamps.day.to_numpy()


def day_text(year: int, month: int, day: int) -> str:
    """`YYYY-MM-DD`, four digits for every year."""
    return f"{year:04d}-{month:02d}-{day:02d}"
