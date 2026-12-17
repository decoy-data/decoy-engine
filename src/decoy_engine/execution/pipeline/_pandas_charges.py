"""What the Arrow-to-pandas converter allocates, priced column by column.

`pandas_charges` is the one decision for both the resident and the lazy byte estimate, so the
two cannot disagree. It lives here, not in `internal/pandas_compat.py`, which holds the
converter it prices and is at its size limit.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

import pandas as pd
import pyarrow as pa


# The (Arrow type, pandas dtype) pairs under which the converter hands the Arrow payload buffers to
# pandas without copying them; the dtype is the `numpy_type` of the table's pandas metadata. This
# is an allowlist: a column that is not named here is priced as a full pandas copy. Each pair is
# held by a test that converts the column and compares buffer addresses
# (tests/unit/internal/test_pandas_charges.py); add a pair only with that proof. An integer
# column that holds a null, or that the run selects as an exact integer, is a copy even so.
def _arrow_dtype_names(*types: pa.DataType) -> dict[pa.DataType, frozenset[str]]:
    return {t: frozenset({pd.ArrowDtype(t).name}) for t in types}


_ZERO_COPY_PAIRS: Final[dict[pa.DataType, frozenset[str]]] = {
    **_arrow_dtype_names(
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.uint64(),
        pa.float32(),
        pa.float64(),
        pa.bool_(),
        pa.binary(),
        pa.large_binary(),
    ),
    # Either string dtype keeps the payload; the 32-bit-offset type gets 64-bit offsets rebuilt.
    pa.string(): frozenset({"string[pyarrow]", "large_string[pyarrow]"}),
    pa.large_string(): frozenset({"string[pyarrow]", "large_string[pyarrow]"}),
}
_OBJECT_POINTER_BYTES: Final = 8
_OFFSET_BYTES: Final = 8  # pandas keeps a string payload with 64-bit offsets


@dataclass(frozen=True)
class PandasCharges:
    """What converting one table to pandas adds, per column.

    `row_bytes` is the bytes per row the converted column allocates beyond the Arrow buffers
    (0 for a column that shares them). `widened` names the shared 32-bit-offset string columns:
    pandas rebuilds their offsets at 64 bits, so each chunk adds one terminal offset too.
    """

    row_bytes: Mapping[str, int]
    widened: frozenset[str]


def _pandas_dtype_names(schema: pa.Schema) -> dict[str, str]:
    meta = schema.pandas_metadata or {}
    return {
        entry["field_name"]: str(entry.get("numpy_type", ""))
        for entry in meta.get("columns", ())
        if entry.get("field_name") is not None
    }


def _copy_row_bytes(arrow_type: pa.DataType, *, selected: bool, has_nulls: bool) -> int:
    """Bytes per row of the pandas column built from a column of `arrow_type`.

    A selected integer becomes a nullable integer array: its values plus a one-byte mask. An
    unselected integer widens to float64 when it holds a null. A boolean with a null becomes an
    object column. A dictionary keeps codes no wider than its index type. Everything else
    without a fixed numpy form (strings, decimals, dates, lists) is an object column: one pointer
    per row, which is all the converter allocates for the array itself.
    """
    t = arrow_type
    if pa.types.is_integer(t):
        if selected:
            return t.bit_width // 8 + 1
        return _OBJECT_POINTER_BYTES if has_nulls else t.bit_width // 8
    if pa.types.is_boolean(t):
        return _OBJECT_POINTER_BYTES if has_nulls else 1
    if pa.types.is_floating(t) or pa.types.is_timestamp(t) or pa.types.is_duration(t):
        return t.bit_width // 8
    if pa.types.is_dictionary(t):
        return t.index_type.bit_width // 8
    return _OBJECT_POINTER_BYTES


def _zero_copy_dtypes(arrow_type: pa.DataType) -> frozenset[str]:
    try:
        return _ZERO_COPY_PAIRS.get(arrow_type, frozenset())
    except TypeError:  # an extension type that cannot be hashed is not on the allowlist
        return frozenset()


def pandas_charges(
    schema: pa.Schema,
    selected_ints: Iterable[str] = (),
    null_columns: Iterable[str] = (),
) -> PandasCharges:
    """The ONE decision of what the Arrow-to-pandas converter allocates, column by column.

    Every column is charged a full pandas copy unless it is on the zero-copy allowlist
    (`_ZERO_COPY_PAIRS`). `selected_ints` are the columns `table_to_pandas_exact_ints` re-reads
    as exact nullable integers, and `null_columns` the columns known to hold a null (a lazy table
    passes none, so an unknown null is not charged); an integer in either set is a copy. Resident and lazy pricing both call this, so the two cannot disagree.
    """
    selected = set(selected_ints)
    nulls = set(null_columns)
    dtypes = _pandas_dtype_names(schema)
    row_bytes: dict[str, int] = {}
    widened: set[str] = set()
    for field in schema:
        t = field.type
        reread = pa.types.is_integer(t) and (field.name in selected or field.name in nulls)
        if dtypes.get(field.name) in _zero_copy_dtypes(t) and not reread:
            widens = pa.types.is_string(t)
            row_bytes[field.name] = _OFFSET_BYTES if widens else 0
            if widens:
                widened.add(field.name)
            continue
        row_bytes[field.name] = _copy_row_bytes(
            t,
            selected=field.name in selected and pa.types.is_integer(t),
            has_nulls=field.name in nulls,
        )
    return PandasCharges(row_bytes, frozenset(widened))
