"""The one place a date or time of day pandas cannot hold is widened to a type it can.

`date32` and `date64` become `timestamp[ms]` and a nanosecond `time64` becomes a duration since
midnight, both exact. `internal/pandas_compat.py` calls this on its retry after a failed
conversion and keeps the stored record; nothing else widens.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from typing import Any, Final, Literal, get_args

import pyarrow as pa

# Typed as Any: the compute kernels are registered at runtime, so stubs miss them.
pc: Any = importlib.import_module("pyarrow.compute")

# Arrow integer value pandas reads as NaT in a timestamp or duration column.
ARROW_INT64_MIN = -(2**63)

# The one registry of widenable Arrow types, by name. Eligibility, the stored record, the profile
# field and its redaction all ask this and nothing else.
WidenedTypeName = Literal["date32[day]", "date64[ms]", "time64[ns]"]
WIDENABLE: Final[Mapping[str, pa.DataType]] = {
    str(t): t for t in (pa.date32(), pa.date64(), pa.time64("ns"))
}
if set(WIDENABLE) != set(get_args(WidenedTypeName)):
    raise AssertionError("WIDENABLE and WidenedTypeName name different types")


def is_widenable(arrow_type: pa.DataType) -> bool:
    """The types a read-only consumer can hold losslessly: dates, and nanosecond times of day."""
    return str(arrow_type) in WIDENABLE


# A time of day widens to the duration since midnight, so a tick outside one day has no meaning.
_DAY_NS: Final = 86_400 * 10**9


def _int64_view(array: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    if isinstance(array, pa.ChunkedArray):
        return pa.chunked_array([c.view(pa.int64()) for c in array.chunks], type=pa.int64())
    return array.view(pa.int64())


def widens_exactly(array: pa.Array | pa.ChunkedArray) -> bool:
    """True when every value widens to itself.

    A `date32` always does. A `date64` or time at the int64 minimum would read as NaT, and a time
    of day outside one day has no duration, so those are refused rather than widened."""
    if pa.types.is_date32(array.type):
        return True
    bounds = pc.min_max(_int64_view(array))
    low, high = bounds["min"].as_py(), bounds["max"].as_py()
    if low is None:
        return True  # all null
    if pa.types.is_date64(array.type):
        return bool(low != ARROW_INT64_MIN)
    return bool(low >= 0 and high < _DAY_NS)


def widen_array(array: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    """`date32` and `date64` as `timestamp[ms]`, `time64[ns]` as `duration[ns]` (time since midnight).

    Both are exact, and pandas holds them as `datetime64[ms]` and `timedelta64[ns]`."""
    if pa.types.is_date(array.type):
        return array.cast(pa.timestamp("ms"))
    return _int64_view(array).cast(pa.duration("ns"))


def widen_columns(table: pa.Table, names: Iterable[str]) -> tuple[pa.Table, dict[str, str]]:
    """`table` with each widenable named column replaced in place, and `{column: original type}`."""
    record: dict[str, str] = {}
    for name in names:
        position = table.schema.get_field_index(name)
        if position < 0 or not is_widenable(table.schema.field(position).type):
            continue
        if not widens_exactly(table.column(position)):
            continue
        field = table.schema.field(position)
        record[name] = str(field.type)
        wide = widen_array(table.column(position))
        table = table.set_column(position, field.with_type(wide.type), wide)
    return table, record


def exact_int_targets(source: pa.Table | pa.Schema, columns: Iterable[str]) -> list[str]:
    """The named columns `table_to_pandas_exact_ints` re-reads: present and integer-typed.

    Takes a table or just its schema, so the converter and the memory pricing that predicts it
    share this one selector.
    """
    schema = source if isinstance(source, pa.Schema) else source.schema
    fields = {f.name: f.type for f in schema}
    return [col for col in columns if col in fields and pa.types.is_integer(fields[col])]
