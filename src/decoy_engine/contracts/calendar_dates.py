"""Read a column of dates by calendar day, not by nanosecond.

A `datetime.date` cell that pandas cannot hold (9999-12-31) turns into NaT under `pd.to_datetime`,
so a fit that parses first drops the row without a word. The fit and the profiler read these
columns here instead: the year, month and day of each cell, taken from the cell itself.

Text cells become dates through `parse_source_dates`, the only caller of `pd.to_datetime` on source
cells: a pandas warning about a date quotes the whole cell.

A column counts as calendar dates when it is an object column whose cells are all exactly
`datetime.date` (a `datetime.datetime` is a timestamp and keeps the pandas path).
"""

from __future__ import annotations

import threading
import warnings
from datetime import date
from typing import Any, Literal

import numpy as np
import pandas as pd

# `warnings.catch_warnings` swaps process-wide state, so two parses at once could restore each
# other's filters too early.
_PARSING = threading.RLock()


def parse_source_dates(
    values: Any, *, format: str | None = None, errors: Literal["raise", "coerce"] = "coerce"
) -> Any:
    """`pd.to_datetime` over source cells: no library warning, and no error text with a cell in it.

    pandas has no switch for its warnings, so a filter is the only way. Calls from any number of
    threads are safe among each other. Other code that changes the warning filters during a parse
    can still disturb the filter; Python shares them between threads.

    An error keeps its class, so a caller can tell a date out of range from a bad cell."""
    with _PARSING, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return pd.to_datetime(values, format=format, errors=errors)
        except Exception as exc:
            failed = type(exc)
    # Raised outside the handler: the pandas error, whose text holds the cell, is not its context.
    raise failed("a source cell cannot be read as a date")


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
