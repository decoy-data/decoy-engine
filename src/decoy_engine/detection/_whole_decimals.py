"""Whether a column of decimals holds whole numbers only, and how the detectors then read it.

A column of whole decimals is read as the column of whole numbers it is. One cell with a
fraction keeps every cell as written, because two zeros after the point is how money is written.
The answer belongs to the whole column. A reader that holds only a part of one states the answer
(`stated_columns`). Without a statement, the series a detector gets is the column.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

# The text of a whole `Decimal`: no fraction but zeros. A zero with many places reads `0E-10`.
_WHOLE = r"^-?(\d+(\.0*)?|0E-\d+)$"
_PLACES = r"(\.0*|E-\d+)$"
_STATED: ContextVar[Mapping[str, bool] | None] = ContextVar("whole_decimal_columns", default=None)


@contextmanager
def stated_columns(answers: Mapping[str, bool]) -> Iterator[None]:
    """For the detectors in this block, `answers` says which columns are whole."""
    token = _STATED.set({**(_STATED.get() or {}), **answers})
    try:
        yield
    finally:
        _STATED.reset(token)


def all_whole(values: pa.Array | pa.ChunkedArray) -> bool:
    """Whether every non-empty value of a decimal array, or of its text, is a whole number."""
    if pa.types.is_string(values.type):
        return pc.all(pc.match_substring_regex(values, _WHOLE)).as_py() is not False
    # A safe cast to no places refuses a fraction, and costs far less than reading the text.
    wide = pa.types.is_decimal256(values.type)
    try:
        values.cast(pa.decimal256(76, 0) if wide else pa.decimal128(38, 0))
    except pa.ArrowInvalid:  # the message can quote a cell, so it is dropped here
        return False
    return True


def batches_are_whole(batches: Iterable[pa.RecordBatch]) -> bool:
    """`all_whole` over every batch of a read of one column."""
    return all(all_whole(batch.column(0)) for batch in batches)


def _holds_decimals(series: pd.Series) -> bool:
    kind = series.dtype
    if isinstance(kind, pd.ArrowDtype):
        return bool(pa.types.is_decimal(kind.pyarrow_dtype))
    # An object column only: a column of text or of floats holds no Decimal.
    return (
        pd.api.types.is_object_dtype(kind)
        and pd.api.types.infer_dtype(series, skipna=True) == "decimal"
    )


def read_as_numbers(series: pd.Series, texts: pd.Series) -> pd.Series:
    """`texts`, the distinct texts of the cells of `series`, as the detectors read them: the plain
    digits for a column of whole decimals, unchanged for any other column."""
    if not _holds_decimals(series):
        return texts
    stated = (_STATED.get() or {}).get(str(series.name))
    written = pa.array(texts.to_numpy(), pa.string())
    if not (all_whole(written) if stated is None else stated):
        return texts
    digits = pc.replace_substring_regex(written, _PLACES, "").to_numpy(zero_copy_only=False)
    return pd.Series(digits.astype(object), index=texts.index)
