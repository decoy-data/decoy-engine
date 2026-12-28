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

_NUMBER_KINDS: Final = frozenset({INTEGER, FLOAT, DECIMAL})


def family(kind: str) -> str:
    """The family of a kind: `number` for integer, float and decimal, else the kind itself."""
    return NUMBER if kind in _NUMBER_KINDS else kind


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


def family_of_values(values: pd.Series | list[Any]) -> str | None:
    """The one family of the non-null values of a column, or None when they are of two or none.
    A plain list of cells is read as an object column."""
    held = values if isinstance(values, pd.Series) else pd.Series(values, dtype=object)
    families = {family(kind) for kind in kind_of_values(held)}
    return families.pop() if len(families) == 1 else None
