"""Whether a column of decimals holds whole numbers only, and how the detectors then read it.

A column of whole decimals is read as the column of whole numbers it is. One value with a
fraction keeps every value as written, because two zeros after the point is how money is
written. The answer belongs to the whole column. A reader that holds only a part of one states
the answer (`stated_columns`, `head_of`). Without a statement, the series a detector gets is the
column. The test and the digits are Arrow casts of the typed values, so no spelling of a
decimal and no `decimal` context changes either.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from typing import Any

import pyarrow as pa

_STATED: ContextVar[Mapping[str, bool] | None] = ContextVar("whole_decimal_columns", default=None)


@contextmanager
def stated_columns(answers: Mapping[str, bool]) -> Iterator[None]:
    """For the detectors in this block, `answers` says which columns are whole."""
    token = _STATED.set({**(_STATED.get() or {}), **answers})
    try:
        yield
    finally:
        _STATED.reset(token)


def stated(column: Hashable) -> bool | None:
    """What a reader stated about `column`, or None when it stated nothing."""
    return (_STATED.get() or {}).get(column)  # type: ignore[call-overload, unused-ignore]


# One declared type that holds every decimal128 column, so no type is inferred from the cells.
_ANY_DECIMAL = pa.decimal256(76, 38)


def typed_decimals(series: Any) -> pa.Array | None:
    """The non-empty values of a pandas column that holds Decimals only, as one Arrow array,
    or None for any other column."""
    # Only an object column, or an Arrow one of decimals; some dtypes cannot even be listed.
    if not str(series.dtype).startswith(("object", "decimal")):
        return None
    cells = series.dropna().to_numpy()
    # A column of text or of numbers stops at its first value.
    if not len(cells) or not all(isinstance(cell, Decimal) for cell in cells):
        return None
    try:
        return pa.array(cells, type=_ANY_DECIMAL)
    except pa.ArrowException:  # over 38 places or digits; the message can quote a value
        return None


def _without_places(values: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray | None:
    """Decimals cast to no places, or None when one has a fraction: a safe cast refuses it."""
    wide = pa.types.is_decimal256(values.type)
    try:
        return values.cast(pa.decimal256(76, 0) if wide else pa.decimal128(38, 0))
    except pa.ArrowInvalid:  # the message can quote a value, so it is dropped here
        return None


def all_whole(values: pa.Array | pa.ChunkedArray) -> bool:
    """Whether every non-empty value of a decimal array is a whole number."""
    return _without_places(values) is not None


def plain_digits(values: pa.Array) -> pa.Array | None:
    """Whole decimals as their digits (`321.00` reads `321`), or None when one is not whole."""
    whole = _without_places(values)
    return None if whole is None else whole.cast(pa.string())


def batches_are_whole(batches: Iterable[pa.RecordBatch]) -> bool:
    """Whether the batches of one column hold a value, and every value is a whole number."""
    present = False
    for batch in batches:
        column = batch.column(0)
        if not all_whole(column):
            return False
        present = present or column.null_count < len(column)
    return present


def whole_columns(frame: Any) -> dict[str, bool]:
    """The answer about each column of decimals of a whole pandas frame."""
    answers = {}
    for position, name in enumerate(frame.columns):
        values = typed_decimals(frame.iloc[:, position])
        if values is not None:
            answers[str(name)] = all_whole(values)
    return answers


@contextmanager
def head_of(frame: Any, rows: int | None) -> Iterator[Any]:
    """The first `rows` of a pandas frame (all of it for None), with the detectors told what the
    whole frame says about its decimal columns."""
    if rows is None or rows >= len(frame):
        yield frame
        return
    with stated_columns(whole_columns(frame)):
        yield frame.head(rows)
