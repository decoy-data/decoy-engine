"""What scan reads from the raw text of a delimited file.

Two checks, both counts or booleans and never a cell value:

- the header guard asks whether a row declared as a header looks like data, so a headerless
  file read with `has_header: true` is flagged instead of silently losing its first record;
- the leading-zero count reads the sampled rows as text, because type inference turns `007`
  into the integer 7 and the zero is gone by the time anything downstream could notice.

And the text of the columns that hold numbers (`SourceText.numbers`), which the detectors read in place of the
typed cells: `078291952` is an SSN and its integer is not, and one empty cell turns a column of whole
numbers into decimals.

All read through the shared CSV reader (`read_csv_source` with the resolved dialect) and add
no pandas read of their own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine._arrow_types import INPUT_BUFFER_BYTES
from decoy_engine._execution_error import lazy_source_changed, source_column_unrepresentable
from decoy_engine.contracts.read_as_text import read_as_text_columns
from decoy_engine.detection import all_whole, batches_are_whole
from decoy_engine.detection.detectors import run_all_detectors
from decoy_engine.internal.cell_text import column_text
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.profiling._scan_integrity import KEY_BATCH_ROWS
from decoy_engine.profiling.cell_format import leading_zero_mask

# Detectors that recognise a value by its own shape. A name-hinted detector (person name,
# address, first name) needs a column label to fire, and the guard labels its cells c0..cn so a
# header such as `Name,City` can never trip a hint. Those detectors are absent on purpose.
GUARD_DETECTORS = frozenset({"email", "ssn", "us_phone", "pan", "iban", "ipv4"})
_FLOAT_EXACT = 2**53  # every integer below it has its own float64
_AMOUNT = r"[+-]?[0-9]*\.[0-9]{2,}"
DATE_DETECTORS = frozenset({"iso_date", "us_date", "eu_date"})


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
        if not (_is_number(cell) or found & DATE_DETECTORS):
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
    columns that hold numbers (one row per sampled row), and how many rows the text read found."""

    leading_zeros: dict[str, int]
    numbers: pd.DataFrame
    rows: int


def number_columns(frame: pd.DataFrame) -> list[str]:
    """The columns that hold numbers, alone or mixed with words: pandas types a large file part by
    part, so one late word leaves the earlier cells numbers in an object column."""
    return [str(name) for name in frame.columns if _holds_numbers(frame[name])]


def _holds_numbers(series: pd.Series) -> bool:
    if series.dtype == object:
        filled = series[series.notna().to_numpy(dtype=bool)]
        return any(not isinstance(cell, (str, bool)) for cell in filled)
    return pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)


def text_is_missing(frame: pd.DataFrame, text: pd.DataFrame) -> bool:
    """True when a cell the typed read filled has no text: the two reads do not pair."""
    return any(bool((text[c].isna() & frame[c].notna()).any()) for c in text.columns)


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


def detection_text_for(
    frame: pd.DataFrame, text: pd.DataFrame | None, rows: int | None
) -> pd.DataFrame | None:
    """The first `rows` of the caller's `text` for `frame`, refused when the two do not pair. Text of a cell that is empty
    in `frame` (`NA`, or one the caller dropped) is left out, so both count the same cells. No
    message names a column or holds a cell."""
    if text is None:
        return None
    if not isinstance(text, pd.DataFrame):
        raise TypeError(f"detection_text must be a DataFrame, not {type(text).__name__}")
    once = text.columns.is_unique and frame.columns.is_unique
    if not once or set(text.columns) != set(frame.columns):
        raise ValueError("detection_text must hold the same columns as the frame, each once")
    if len(text) != len(frame):
        raise ValueError("detection_text must hold the same number of rows as the frame")
    paired = text.reset_index(drop=True)
    if text_is_missing(frame.reset_index(drop=True), paired):
        raise ValueError("detection_text has no text for a filled cell of the frame")
    for column in paired.columns:
        empty = frame[column].isna().to_numpy(dtype=bool)
        if bool(paired[column].notna().to_numpy(dtype=bool)[empty].any()):
            paired[column] = paired[column].mask(empty)
    return paired if rows is None else paired.head(rows)


def with_typed_finds(
    frame: pd.DataFrame, text: pd.DataFrame, flagged: Collection[str]
) -> list[str]:
    """`flagged` plus the columns that a detector knows by their typed form alone, in frame order.

    One case is left out: a number whose text has two or more decimals is an amount, and its typed
    form (`30387.0`) has lost what says so. Such a cell is read from its text here too."""
    found = set(flagged)
    frame = frame.reset_index(drop=True)
    for column in frame.columns:
        typed, written = frame[column], text[column]
        if str(column) in found or typed.equals(written):
            continue
        if _holds_numbers(typed):
            amount = written.str.strip().str.fullmatch(_AMOUNT, na=False).to_numpy(dtype=bool)
            typed = typed.astype(object).where(~amount, written.to_numpy())
        if not column_text(typed).equals(column_text(written)) and run_all_detectors(
            typed, str(column)
        ):
            found.add(str(column))
    return [str(c) for c in frame.columns if str(c) in found]


def stored_integers(table: str, reader: Any, schema: Any, frame: pd.DataFrame) -> pd.DataFrame:
    """The scanned `frame` with its rows numbered from 0 and each column the file stores as integers
    held as integers.

    A Parquet file can store row labels, and pandas makes an integer column with a null a float one. That is exact below 2**53; a larger number is read
    from the file again."""
    if not isinstance(frame.index, pd.RangeIndex):
        frame = frame.reset_index(drop=True)
    if schema is None or not frame.columns.is_unique:  # a repeated name is refused by the caller
        return frame
    again = None
    stored = frame.copy(deep=False)
    for field in schema:
        dtype = exact_int_types_mapper(field.type)
        if dtype is None or field.name not in frame or frame[field.name].dtype.kind != "f":
            continue
        column = frame[field.name]
        if column.abs().max() >= _FLOAT_EXACT:
            again = reader.sample_table(len(frame)) if again is None else again
            if again.num_rows != len(frame):
                raise lazy_source_changed(table, "the scan read it twice and the rows differ")
            column = arrow_to_series(
                again.column(field.name),
                on_unrepresentable=source_column_unrepresentable(),
                types_mapper=exact_int_types_mapper,
                name=field.name,
            )
        stored[field.name] = column.astype(dtype).array
    return stored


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


def decimal_columns(
    table: str,
    descriptor: Mapping[str, Any],
    schema: Any,
    frame: pd.DataFrame,
    *,
    reached_end: bool,
) -> dict[str, tuple[int, int, bool, int]]:
    """Each column a source stores as decimals, with its precision, its places, whether the
    whole column holds whole numbers and the integer digits of the longest value read. `hash`
    reads the places: 5 and 5.00 get two tokens. Where the column has places and `frame` is a
    sample, the column is read again from a local file. A cloud object is not read again, so it
    proves nothing and the answer is no. A sample with no value in the column reads it too,
    whatever its places."""
    found: dict[str, tuple[int, int, bool, int]] = {}
    for field in schema or ():
        kind = field.type
        if not pa.types.is_decimal(kind) or field.name not in frame:
            continue
        cells = frame[field.name].dropna()
        if reached_end or (len(cells) > 0 and kind.scale <= 0):
            whole = len(cells) > 0 and (kind.scale <= 0 or all_whole(pa.array(cells, type=kind)))
        else:
            whole = _file_is_whole(table, descriptor, field.name)
        digits = max((cell.adjusted() + 1 for cell in cells if cell), default=0)
        found[field.name] = (kind.precision, kind.scale, whole, max(digits, 0))
    return found


def whole_answers(found: Mapping[str, tuple[int, int, bool, int]]) -> dict[str, bool]:
    """What the detectors are told about the decimal columns with places of `decimal_columns`."""
    return {name: whole for name, (_, places, whole, _) in found.items() if places > 0}


def _file_is_whole(table: str, descriptor: Mapping[str, Any], column: str) -> bool:
    """One column of a local file, read again with the bounded open of a chunked run."""
    if descriptor.get("type") != "file":
        return False
    # Imported here because decoy_engine.profile imports this package.
    from decoy_engine.profile import LazySource

    source = LazySource(
        Path(descriptor["path"]),
        field_key=f"sources.{table}.path",
        read_as_text=read_as_text_columns(descriptor),
    )
    opened = source.open_batches(
        KEY_BATCH_ROWS, pre_buffer=False, buffer_size=INPUT_BUFFER_BYTES, columns=[column]
    )
    try:
        return batches_are_whole(opened.batches)
    finally:
        opened.close()


def frame_for_models(frame: pd.DataFrame, text: pd.DataFrame) -> pd.DataFrame:
    """`frame` for a model detector: a mixed column, or one that holds a leading zero, as its text.
    Any other number reads the same from its type, so its column stays typed."""
    shown = frame.copy(deep=False)
    for column in text.columns:
        if frame[column].dtype == object or bool(leading_zero_mask(text[column]).any()):
            shown[column] = text[column]
    return shown
