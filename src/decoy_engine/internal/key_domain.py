"""The type domain of a key value: one rule for the keyed faker draw and for FK REMAP.

The keyed faker derives its key bytes from the source value's domain (`faker_key_bytes`). An
orphan FK value is minted from its own raw value, so it gets the same fake whether it arrives as a
parent row or as an orphan only when the child and parent key types are a declared pair
(`REMAP_KEY_PAIRS`); every other pair is refused before a row is read. Pandas and the standard
library only.
"""

from __future__ import annotations

import datetime as dt
import numbers
from enum import Enum

import pandas as pd
import pyarrow as pa

__all__ = ["REMAP_KEY_PAIRS", "KeyDomain", "column_key_domain", "key_domain", "remap_key_class"]


class KeyDomain(Enum):
    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    TEXT = "text"
    TS_NAIVE = "ts_naive"
    TS_AWARE = "ts_aware"
    # A type whose key is its exact value, so it pairs only with the identical type
    # (date32, decimal128).
    EXACT = "exact"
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


# The declared REMAP pairs: an orphan child key of the second class is minted from its raw value
# under a parent key of the first. Every pair not named here is refused. A class in
# `_IDENTICAL_ONLY` pairs only with the identical Arrow type.
REMAP_KEY_PAIRS: frozenset[tuple[KeyDomain, KeyDomain]] = frozenset(
    (domain, domain)
    for domain in (
        KeyDomain.BOOL,
        KeyDomain.INT,
        KeyDomain.FLOAT,
        KeyDomain.TEXT,
        KeyDomain.TS_NAIVE,
        KeyDomain.TS_AWARE,
        KeyDomain.EXACT,
    )
)
_IDENTICAL_ONLY = frozenset({KeyDomain.TS_AWARE, KeyDomain.EXACT})


def _value_type(typ: pa.DataType) -> pa.DataType:
    return typ.value_type if pa.types.is_dictionary(typ) else typ


def _arrow_class(typ: pa.DataType) -> KeyDomain | None:
    """The key class of one non-null Arrow type, or `None` for a type no pair admits."""
    if pa.types.is_boolean(typ):
        return KeyDomain.BOOL
    if pa.types.is_integer(typ):
        return KeyDomain.INT
    if pa.types.is_floating(typ):
        return KeyDomain.FLOAT
    if pa.types.is_string(typ) or pa.types.is_large_string(typ):
        return KeyDomain.TEXT
    if pa.types.is_timestamp(typ):
        return KeyDomain.TS_NAIVE if typ.tz is None else KeyDomain.TS_AWARE
    if pa.types.is_date32(typ) or pa.types.is_decimal128(typ):
        return KeyDomain.EXACT
    return None


def remap_key_class(parent: pa.DataType, child: pa.DataType) -> KeyDomain | None:
    """The shared key class of a REMAP parent and child key type, or `None` when not a declared pair.

    A dictionary type is judged by its value type. A null type holds no value, so it pairs with
    any type.
    """
    parent, child = _value_type(parent), _value_type(child)
    parent_null, child_null = pa.types.is_null(parent), pa.types.is_null(child)
    if parent_null or child_null:
        other = child if parent_null else parent
        return (
            KeyDomain.OTHER if pa.types.is_null(other) else (_arrow_class(other) or KeyDomain.OTHER)
        )
    parent_class, child_class = _arrow_class(parent), _arrow_class(child)
    if parent_class is None or child_class is None:
        return None
    if (parent_class, child_class) not in REMAP_KEY_PAIRS:
        return None
    if parent_class in _IDENTICAL_ONLY and parent != child:
        return None
    return parent_class


def _is_null(value: object) -> bool:
    return bool(pd.api.types.is_scalar(value) and pd.isna(value))


def _one_python_type(values: list[object]) -> bool:
    return len({type(v) for v in values}) <= 1


def column_key_domain(column: pd.Series) -> KeyDomain | None:
    """The one class a whole key column holds, or `None` for a column that mixes classes.

    A naive and a zone-aware datetime are two classes, and so are a bool and an integer: one
    Arrow array cannot hold both, so the faker refuses such a column instead of keying by order.
    """
    kind = column.dtype.kind
    if kind == "b":
        return KeyDomain.BOOL
    if kind in "iu":
        return KeyDomain.INT
    if kind == "f":
        return KeyDomain.FLOAT
    if kind == "M":
        return KeyDomain.TS_NAIVE if getattr(column.dt, "tz", None) is None else KeyDomain.TS_AWARE
    if kind != "O":
        return KeyDomain.EXACT
    inferred = pd.api.types.infer_dtype(column, skipna=True)
    simple = _INFERRED.get(inferred)
    if simple is not None:
        return simple
    values = [v for v in column.tolist() if not _is_null(v)]
    if inferred == "datetime":
        aware = {v.tzinfo is not None for v in values}
        if len(aware) > 1:
            return None
        return KeyDomain.TS_AWARE if aware == {True} else KeyDomain.TS_NAIVE
    return KeyDomain.EXACT if _one_python_type(values) else None


_INFERRED: dict[str, KeyDomain] = {
    "boolean": KeyDomain.BOOL,
    "integer": KeyDomain.INT,
    "floating": KeyDomain.FLOAT,
    "string": KeyDomain.TEXT,
    "date": KeyDomain.EXACT,
    "decimal": KeyDomain.EXACT,
}
