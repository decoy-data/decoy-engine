"""What scan reads from the raw text of a delimited file.

Two checks, both counts or booleans and never a cell value:

- the header guard asks whether a row declared as a header looks like data, so a headerless
  file read with `has_header: true` is flagged instead of silently losing its first record;
- the leading-zero count reads the sampled rows as text, because type inference turns `007`
  into the integer 7 and the zero is gone by the time anything downstream could notice.

And the text of the number columns (`SourceText.numbers`), which the detectors read in place of the
typed cells: `078291952` is an SSN and its integer is not, and one empty cell turns a column of whole
numbers into decimals.

All read through the shared CSV reader (`read_csv_source` with the resolved dialect) and add
no pandas read of their own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from decoy_engine.detection.detectors import run_all_detectors
from decoy_engine.profiling.cell_format import leading_zero_mask

# Detectors that recognise a value by its own shape. A name-hinted detector (person name,
# address, first name) needs a column label to fire, and the guard labels its cells c0..cn so a
# header such as `Name,City` can never trip a hint. Those detectors are absent on purpose.
GUARD_DETECTORS = frozenset({"email", "ssn", "us_phone", "pan", "iban", "ipv4"})
_DATE_DETECTORS = frozenset({"iso_date", "us_date", "eu_date"})


def _is_number(cell: str) -> bool:
    try:
        float(cell)
    except ValueError:
        return False
    return True


def header_looks_like_data(cells: Sequence[str]) -> bool:
    """True when the header holds a structured PII value, or every cell is a number or a date.

    A header of words (`first_name,email`, `Name,City,State,Zip`) is never flagged. A person
    name or an address in the first record is not detected: that is a stated limit.
    """
    if not cells:
        return False
    every_cell_is_data = True
    for position, cell in enumerate(cells):
        label = f"c{position}"
        found = {m.detector_id for m in run_all_detectors(pd.Series([cell], name=label), label)}
        if found & GUARD_DETECTORS:
            return True
        if not (_is_number(cell) or found & _DATE_DETECTORS):
            every_cell_is_data = False
    return every_cell_is_data


def count_leading_zeros(frames: Iterable[pd.DataFrame]) -> dict[str, int]:
    """Per column, how many non-null text values are a zero then a digit, after an optional sign.

    Each frame is consumed before the next arrives, so a chunked read of a large file holds
    one chunk at a time. `0.5` and a lone `0` do not count: no zero is lost there.
    """
    counts: dict[str, int] = {}
    for frame in frames:
        for column in frame.columns:
            hits = leading_zero_mask(frame[column])
            counts[str(column)] = counts.get(str(column), 0) + int(hits.sum())
    return counts


class SourceText(NamedTuple):
    """The sampled rows read again as text: the leading zeros of every column read, the text of the
    number columns (one row per sampled row), and how many rows the text read found."""

    leading_zeros: dict[str, int]
    numbers: pd.DataFrame
    rows: int


def number_columns(frame: pd.DataFrame) -> list[str]:
    """The columns type inference read as numbers."""
    return [
        str(name)
        for name, dtype in frame.dtypes.items()
        if pd.api.types.is_numeric_dtype(dtype) and not pd.api.types.is_bool_dtype(dtype)
    ]


def read_source_text(
    frames: Iterable[pd.DataFrame],
    numbers: Sequence[str],
    positions: Any = None,
    *,
    count_zeros: bool = True,
) -> SourceText:
    """Consume a text read of the source. `positions` are the row numbers of a sample, in sample
    order; None keeps every row.

    Each frame is consumed before the next arrives, so a chunked read of a large file holds one
    chunk at a time, plus the number columns of the rows it keeps.
    """
    zeros: Counter[str] = Counter()
    kept: list[pd.DataFrame] = []
    rows = 0
    for frame in frames:
        if count_zeros:
            for column, hits in count_leading_zeros([frame]).items():
                zeros[column] += hits
        part = frame[list(numbers)].set_axis(range(rows, rows + len(frame)), axis=0)
        kept.append(part if positions is None else part[part.index.isin(positions)])
        rows += len(frame)
    text = pd.concat(kept) if kept else pd.DataFrame(columns=list(numbers), dtype=object)
    if positions is not None:
        text = text.reindex(positions)
    return SourceText(dict(zeros), text.reset_index(drop=True), rows)


def restore_whole_numbers(frame: pd.DataFrame, text: pd.DataFrame) -> pd.DataFrame:
    """`frame` with each decimal column whose filled cells are all written as whole numbers held as
    exact integers. Only the text decides, never the empty cell: a sample can miss that cell. A
    column with no filled cell, or with a number past 64 bits, stays as it was read."""
    restored = frame.copy(deep=False)
    for column in text.columns:
        if not pd.api.types.is_float_dtype(frame[column].dtype):
            continue
        filled = text[column].notna().to_numpy(dtype=bool)
        if not filled.any():
            continue
        numbers = np.zeros(len(frame), dtype=np.int64)
        try:
            # `int` of the text, cell by cell: it refuses `30387.00`, `1e9` and `inf`.
            numbers[filled] = text[column].to_numpy(dtype=object)[filled].astype(np.int64)
        except (OverflowError, ValueError):
            continue
        restored[column] = pd.arrays.IntegerArray(numbers, ~filled)
    return restored


def with_leading_zeros(frame: pd.DataFrame, text: pd.DataFrame) -> pd.DataFrame:
    """`frame` for a model detector: a number column that holds a leading zero as its text. Any
    other number reads the same from its type, so its column stays typed."""
    padded = [c for c in text.columns if bool(leading_zero_mask(text[c]).any())]
    shown = frame.copy(deep=False)
    for column in padded:
        shown[column] = text[column]
    return shown
