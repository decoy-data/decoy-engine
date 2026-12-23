"""NO-OWN-VALUE acceptance: the delivery-boundary oracle.

The oracle reads the Arrow table a run returns (`run.outputs[TABLE]`, after the handler's
conversion; it does not read a written parquet file back) and
compares each delivered cell with the source cell of the same row. Both cells are put in one
canonical spelling first, so a value that changed type on the way out still counts as the source
value. It imports nothing from the engine on purpose: a wrong production comparison cannot make
this check agree with it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Hashable, Sequence
from typing import Any

import pandas as pd
import pyarrow as pa

Spelling = Callable[[Any], Hashable]


def text_spelling(cell: Any) -> Hashable:
    """A text cell. Bytes read as UTF-8; bytes that are not UTF-8 get a spelling no text has."""
    if isinstance(cell, (bytes, bytearray)):
        try:
            return bytes(cell).decode("utf-8")
        except UnicodeDecodeError:
            return ("unreadable", bytes(cell))
    return str(cell)


def zip_spelling(cell: Any) -> Hashable:
    """A ZIP code as its number: the integer 1234 and the text "01234" are one ZIP."""
    text = str(cell).strip()
    if not text.isdigit():
        raise AssertionError(f"not a ZIP spelling: {cell!r}")
    return int(text)


def integer_spelling(cell: Any) -> Hashable:
    """An integer of any width or container, compared exactly (no float round trip)."""
    return int(cell)


def timestamp_spelling(cell: Any) -> Hashable:
    """A naive instant at any precision, as its epoch nanoseconds."""
    if isinstance(cell, dt.datetime) and cell.tzinfo is not None:
        raise AssertionError(f"a zoned timestamp needs its own spelling: {cell!r}")
    return pd.Timestamp(cell).value


def _is_null(cell: Any) -> bool:
    return cell is None or (not isinstance(cell, (bytes, str)) and bool(pd.isna(cell)))


def self_rows(source: Sequence[Any], delivered: Sequence[Any], spelling: Spelling) -> list[int]:
    """The rows whose delivered cell is that row's own non-null source value."""
    assert len(source) == len(delivered), (len(source), len(delivered))
    return [
        row
        for row, (src, out) in enumerate(zip(source, delivered, strict=True))
        if not _is_null(src) and not _is_null(out) and spelling(src) == spelling(out)
    ]


def assert_delivered_clean(
    source: Sequence[Any], out: pa.Table, column: str, spelling: Spelling
) -> list[Any]:
    """The delivered column is null exactly where the source is, and no row holds its own source
    value. Returns the delivered cells."""
    delivered = out.column(column).to_pylist()
    assert [_is_null(d) for d in delivered] == [_is_null(s) for s in source]
    found = self_rows(source, delivered, spelling)
    assert not found, [(row, source[row], delivered[row]) for row in found]
    return delivered
