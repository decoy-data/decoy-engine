"""The one table of value kinds: which values may share a column.

A `when:`-gated write leaves some rows as they were and replaces the rest, so one column can end
up holding the retained values beside the produced ones. Arrow holds one type per column, so the
two sides must agree on a kind. This module names the kinds and classifies both an Arrow type
and a pandas column's actual values, so the gated write decides from one table. It imports
pandas and pyarrow only.

Kinds: `bool`, `integer`, `float`, `decimal`, `string`, `temporal`, `binary`, `null` and
`unknown`. `family` folds `integer`, `float` and `decimal` into `number`. A bool is never a
number here, and an integer never shares a column with a float. The kind names are fixed text
and are the only thing an error may say about a value.
"""

from __future__ import annotations

import datetime
import decimal
import functools
import re
import warnings
from typing import Any, Final

import numpy as np
import pandas as pd
import pyarrow as pa

BOOL: Final = "bool"
INTEGER: Final = "integer"
FLOAT: Final = "float"
DECIMAL: Final = "decimal"
STRING: Final = "string"
TEMPORAL: Final = "temporal"
BINARY: Final = "binary"
NULL: Final = "null"
UNKNOWN: Final = "unknown"
# The family of `integer`, `float` and `decimal`.
NUMBER: Final = "number"
# What a `temporal` column can be compared with depends on which of these it holds.
DATE: Final = "date"
TIMESTAMP: Final = "timestamp"
TIMESTAMP_TZ: Final = "timestamp_tz"
TIME: Final = "time"

_NUMBER_KINDS: Final = frozenset({INTEGER, FLOAT, DECIMAL})


def family(kind: str) -> str:
    """The family of a kind: `number` for integer, float and decimal, else the kind itself."""
    return NUMBER if kind in _NUMBER_KINDS else kind


def compared_family_of_type(arrow_type: pa.DataType) -> str | None:
    """What a literal is compared with in a column of `arrow_type`: its family, with `temporal`
    split into date, timestamp, zoned timestamp and time. None for a type no rule covers."""
    t = arrow_type.value_type if pa.types.is_dictionary(arrow_type) else arrow_type
    if pa.types.is_date(t):
        return DATE
    if pa.types.is_timestamp(t):
        return TIMESTAMP if t.tz is None else TIMESTAMP_TZ
    if pa.types.is_time(t):
        return TIME
    found = family(kind_of_arrow_type(t))
    return found if found in (STRING, NUMBER, BOOL, BINARY) else None


def compared_family_of_values(values: pd.Series) -> str | None:
    """`compared_family_of_type` for a pandas column: from its dtype, also when it holds no value.

    Two dtypes say nothing without a value: an object column, and a float column, which is how
    pandas reads a CSV column of blanks. `null` is an object column without a value; None is a
    float column without one, a mix, or a type no rule covers."""
    dtype = values.dtype
    if isinstance(dtype, pd.ArrowDtype):
        return compared_family_of_type(dtype.pyarrow_dtype)
    if isinstance(dtype, pd.DatetimeTZDtype):
        return TIMESTAMP_TZ
    typed = _kind_of_typed_dtype(dtype)
    if typed == TEMPORAL:
        return TIMESTAMP if getattr(dtype, "kind", "O") == "M" else None
    if typed is not None and typed != FLOAT:
        return family(typed)
    families = {family(kind) for kind in kind_of_values(values)}
    if not families:
        return NULL if getattr(dtype, "kind", "") == "O" else None
    if len(families) != 1:
        return None
    found = families.pop()
    if found != TEMPORAL:
        return found
    first = values.dropna().iloc[0]
    if isinstance(first, datetime.datetime):
        return TIMESTAMP if first.tzinfo is None else TIMESTAMP_TZ
    if isinstance(first, datetime.date):
        return DATE
    return TIME if isinstance(first, datetime.time) else None


def decoded(values: pd.Series) -> pd.Series:
    """A dictionary-encoded column as the values it stands for, any other column as it is. Pandas
    orders the encoded form by its dictionary."""
    dtype = values.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        plain: Any = dtype.categories.dtype
        present = values.notna().to_numpy()
        if getattr(plain, "kind", "O") in "iu" and not present.all():
            # Not `astype`: with a blank it goes through float64 and rounds past 2^53.
            numbers = dtype.categories.to_numpy()
            cells = np.zeros(len(values), dtype=numbers.dtype)
            cells[present] = numbers[values.cat.codes.to_numpy()[present]]
            return pd.Series(
                pd.arrays.IntegerArray(cells, ~present), index=values.index, name=values.name
            )
        return values.astype(plain)
    if isinstance(dtype, pd.ArrowDtype) and pa.types.is_dictionary(dtype.pyarrow_dtype):
        return values.astype(pd.ArrowDtype(dtype.pyarrow_dtype.value_type))
    return values


def integer_column(cells: np.ndarray, present: np.ndarray, index: pd.Index) -> pd.Series:
    """A column with the int64 or uint64 `cells` in the rows where `present` is true, and none in
    the others. An unsigned one is always of the nullable type: numexpr reads the plain type as
    signed."""
    if cells.dtype.kind == "i" and present.all():
        return pd.Series(cells, index=index)
    values = np.zeros(len(present), dtype=cells.dtype)
    values[present] = cells
    return pd.Series(pd.arrays.IntegerArray(values, ~present), index=index)


class WrittenFloat(float):
    """A float literal with its spelling, so `1.10` can equal a decimal 1.10
    (`expressions._exact_numbers` reads it)."""

    text: str

    def __new__(cls, text: str) -> WrittenFloat:
        number = super().__new__(cls, text)
        number.text = text
        return number

    def __neg__(self) -> WrittenFloat:
        return WrittenFloat(self.text[1:] if self.text.startswith("-") else f"-{self.text}")


_LONG_EXPONENT: Final = re.compile(r"-?[0-9.]*[eE][+-]?[0-9]{10}")


def has_long_exponent(number: str) -> bool:
    """Whether the exponent of `number` is written with ten digits or more, zeros included. A float
    or a decimal may be unable to hold such a number, so no expression takes one."""
    return _LONG_EXPONENT.match(number.replace("_", "")) is not None


# A text that starts with a time. Pandas fills the parts it does not name from today's date.
_TIME_FIRST: Final = re.compile(
    r"([0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?: ?[AaPp][Mm])?)(.*)", re.DOTALL
)
_CLOCK_WORDS: Final = frozenset({"now", "today"})


@functools.lru_cache(maxsize=4096)
def moment_of(text: str) -> pd.Timestamp | None:
    """The fixed moment `text` names, or None.

    One reading for the check and for every row: a text that names the clock (`now`, `10:00`) and
    one with a time zone pandas does not know (it warns and drops the zone) name no moment."""
    if text.strip().lower() in _CLOCK_WORDS:
        return None
    timed = _TIME_FIRST.fullmatch(text)
    if timed is not None:
        day = timed[2].strip()
        return None if moment_of(day) is None else moment_of(f"{day} {timed[1]}")
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        try:
            moment = pd.Timestamp(text)
        except (ValueError, OverflowError):
            return None
    return None if warned or moment is pd.NaT else moment


def family_of_moment(text: str) -> str | None:
    """`timestamp` or `timestamp_tz` for a text that names one fixed moment, else None."""
    moment = moment_of(text)
    if moment is None:
        return None
    return TIMESTAMP if moment.tzinfo is None else TIMESTAMP_TZ


def _is_string_view(arrow_type: pa.DataType) -> bool:
    check = getattr(pa.types, "is_string_view", None)
    return bool(check is not None and check(arrow_type))


def kind_of_arrow_type(arrow_type: pa.DataType) -> str:
    """The kind an Arrow type holds. A dictionary is the kind of its values."""
    t = arrow_type
    if pa.types.is_dictionary(t):
        return kind_of_arrow_type(t.value_type)
    if pa.types.is_null(t):
        return NULL
    if pa.types.is_boolean(t):
        return BOOL
    if pa.types.is_integer(t):
        return INTEGER
    if pa.types.is_floating(t):
        return FLOAT
    if pa.types.is_decimal(t):
        return DECIMAL
    if pa.types.is_string(t) or pa.types.is_large_string(t) or _is_string_view(t):
        return STRING
    if (
        pa.types.is_date(t)
        or pa.types.is_time(t)
        or pa.types.is_timestamp(t)
        or pa.types.is_duration(t)
    ):
        return TEMPORAL
    if pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_fixed_size_binary(t):
        return BINARY
    return UNKNOWN


def _kind_of_scalar(value: Any) -> str:
    # bool first: a bool is an int in Python.
    if isinstance(value, bool | np.bool_):
        return BOOL
    if isinstance(value, int | np.integer):
        return INTEGER
    if isinstance(value, float | np.floating):
        return FLOAT
    if isinstance(value, decimal.Decimal):
        return DECIMAL
    if isinstance(value, str):
        return STRING
    if isinstance(value, bytes | bytearray | memoryview):
        return BINARY
    if isinstance(
        value, datetime.date | datetime.time | datetime.timedelta | np.datetime64 | np.timedelta64
    ):
        return TEMPORAL
    return UNKNOWN


_INFERRED: Final[dict[str, str]] = {
    "boolean": BOOL,
    "integer": INTEGER,
    "floating": FLOAT,
    "decimal": DECIMAL,
    "string": STRING,
    "bytes": BINARY,
    "datetime64": TEMPORAL,
    "datetime": TEMPORAL,
    "date": TEMPORAL,
    "timedelta64": TEMPORAL,
    "timedelta": TEMPORAL,
    "time": TEMPORAL,
}


def kind_of_values(values: pd.Series, rows: np.ndarray[Any, Any] | None = None) -> frozenset[str]:
    """The kinds among the non-null values of a pandas column.

    Empty when no value is present. One entry for a uniform column, more for a mixed one.
    Typed dtypes answer from the dtype; object and categorical columns answer from the values
    themselves, so `True` beside `1` reads as two kinds. `rows`, a boolean mask by position,
    limits the answer to those rows. Only an object or categorical column is sliced, so an
    Arrow-backed column is never copied.
    """
    dtype = values.dtype
    if isinstance(dtype, pd.ArrowDtype):
        return _if_present(values, kind_of_arrow_type(dtype.pyarrow_dtype), rows)
    typed = None if isinstance(dtype, pd.CategoricalDtype) else _kind_of_typed_dtype(dtype)
    if typed is not None:
        return _if_present(values, typed, rows)
    if rows is not None:
        values = values.iloc[np.flatnonzero(rows)]
    if isinstance(values.dtype, pd.CategoricalDtype):
        values = values.astype(object)
    return _object_kinds(values)


def _kind_of_typed_dtype(dtype: Any) -> str | None:
    if isinstance(dtype, pd.StringDtype):
        return STRING
    if isinstance(dtype, pd.BooleanDtype):
        return BOOL
    if isinstance(dtype, pd.DatetimeTZDtype | pd.PeriodDtype):
        return TEMPORAL
    kind = getattr(dtype, "kind", "O")
    if kind == "b":
        return BOOL
    if kind in "iu":
        return INTEGER
    if kind == "f":
        return FLOAT
    if kind in "mM":
        return TEMPORAL
    return None


def _if_present(values: pd.Series, kind: str, rows: np.ndarray[Any, Any] | None) -> frozenset[str]:
    present = values.notna().to_numpy(dtype=bool)
    if rows is not None:
        present = present & rows
    return frozenset({kind}) if bool(present.any()) else frozenset()


def _object_kinds(values: pd.Series) -> frozenset[str]:
    present = values.dropna()
    if present.empty:
        return frozenset()
    inferred = _INFERRED.get(pd.api.types.infer_dtype(present, skipna=True))
    if inferred is not None:
        return frozenset({inferred})
    # Mixed or unrecognised: only a scan over the values is exact.
    return frozenset(_kind_of_scalar(v) for v in present.tolist())
