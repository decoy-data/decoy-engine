"""Whether a column of decimals holds whole numbers only, and how the detectors then read it.

A column of whole decimals is read as the column of whole numbers it is. One cell with a
fraction keeps every cell as written, because two zeros after the point is how money is written.
The answer belongs to the whole column. A reader that holds only a part of one states the answer
(`stated_columns`). Without a statement, the series a detector gets is the column.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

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
        found = pc.match_substring_regex(values, _WHOLE)  # type: ignore[attr-defined, unused-ignore]
        return pc.all(found).as_py() is not False  # type: ignore[attr-defined, unused-ignore]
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


def stated(column: Hashable) -> bool | None:
    """What a reader stated about `column`, or None when it stated nothing."""
    return (_STATED.get() or {}).get(column)  # type: ignore[call-overload, unused-ignore]


def plain_digits(written: pa.Array) -> pa.Array:
    """The texts of whole decimals without their places: `321.00` reads `321`."""
    return pc.replace_substring_regex(written, _PLACES, "")  # type: ignore[attr-defined, unused-ignore]
