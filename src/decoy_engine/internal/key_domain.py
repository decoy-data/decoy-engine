"""The type domain of a key value: one rule for the keyed faker draw and for FK REMAP.

The keyed faker derives its key bytes from the source value's domain (`faker_key_bytes`), and an
orphan FK value is minted in its parent column's domain (`fk_remap_source`), so the same value
gets the same fake whether it arrives as a parent row or as an orphan. Pandas and the standard
library only.
"""

from __future__ import annotations

import datetime as dt
import numbers
from enum import Enum
from typing import Any

import pandas as pd
import pyarrow as pa

__all__ = ["KeyDomain", "column_key_domain", "key_domain"]


class KeyDomain(Enum):
    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    TEXT = "text"
    TS_NAIVE = "ts_naive"
    OTHER = "other"


def key_domain(value: object) -> KeyDomain:
    """The domain of one non-null value."""
    if isinstance(value, bool):
        return KeyDomain.BOOL
    if isinstance(value, numbers.Integral):
        return KeyDomain.INT
    if isinstance(value, numbers.Real):
        return KeyDomain.FLOAT
    if isinstance(value, str):
        return KeyDomain.TEXT
    if isinstance(value, dt.datetime) and value.tzinfo is None:
        return KeyDomain.TS_NAIVE
    return KeyDomain.OTHER


def _arrow_domain(typ: pa.DataType) -> KeyDomain | None:
    if pa.types.is_boolean(typ):
        return KeyDomain.BOOL
    if pa.types.is_integer(typ):
        return KeyDomain.INT
    if pa.types.is_floating(typ):
        return KeyDomain.FLOAT
    if pa.types.is_string(typ) or pa.types.is_large_string(typ):
        return KeyDomain.TEXT
    if pa.types.is_timestamp(typ) and typ.tz is None:
        return KeyDomain.TS_NAIVE
    return None


_INFERRED: dict[str, KeyDomain] = {
    "boolean": KeyDomain.BOOL,
    "integer": KeyDomain.INT,
    "floating": KeyDomain.FLOAT,
    "string": KeyDomain.TEXT,
}


def column_key_domain(column: Any) -> KeyDomain | None:
    """The domain a whole column holds, or `None` for a mixed or other column.

    `column` is a pandas Series or an Arrow type. A `None` answer means REMAP keeps the
    orphan's own type, as before.
    """
    if isinstance(column, pa.DataType):
        return _arrow_domain(column)
    kind = column.dtype.kind
    if kind == "b":
        return KeyDomain.BOOL
    if kind in "iu":
        return KeyDomain.INT
    if kind == "f":
        return KeyDomain.FLOAT
    if kind == "M":
        return KeyDomain.TS_NAIVE if getattr(column.dt, "tz", None) is None else None
    return _INFERRED.get(pd.api.types.infer_dtype(column, skipna=True))
