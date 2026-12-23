"""The one place a date or time of day pandas cannot hold is widened to a type it can.

`date32` and `date64` become `timestamp[ms]` and a nanosecond `time64` becomes a duration since
midnight, both exact. `internal/pandas_compat.py` calls this on its retry after a failed
conversion and keeps the stored record; nothing else widens.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from typing import Any, Final, Literal, get_args

import numpy as np
import pyarrow as pa

from decoy_engine._arrow_types import type_kind, type_nodes
from decoy_engine._pandas_meta import stored_index_fields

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


def null_bearing_int_fields(table: pa.Table) -> list[str]:
    """Integer data fields with a null: the ones plain `to_pandas()` turns into float64.

    That default rounds past 2**53 before any strategy runs, so a masking or transform read
    re-reads each of them through the per-type nullable dtype. A null-free field is exact already.
    A stored index field is not a data column of the frame and is skipped."""
    stored_index = stored_index_fields(table.schema)
    return [
        field.name
        for field in table.schema
        if field.name not in stored_index
        and pa.types.is_integer(field.type)
        and table.column(field.name).null_count > 0
    ]


# `type_kind` is the one owner of nested kinds. Each kind is read exactly here, or listed as left to
# pyarrow; `tests/unit/internal/test_exact_nested_read.py` fails on a kind that is in neither.
# The plain list family: one value child, no view or key. A proven nested type is kept only through
# these (`exact_values.keeps_proven_type`); the wider set below adds what the source read walks.
PLAIN_LIST_KINDS: Final = frozenset({"list", "large_list", "fixed_size_list"})
_LIST_KINDS: Final = PLAIN_LIST_KINDS | {"map", "list_view", "large_list_view"}
_VIEW_KINDS: Final = frozenset({"list_view", "large_list_view"})
EXACT_NESTED_KINDS: Final = _LIST_KINDS | {"struct"}
LEFT_TO_PYARROW_KINDS: Final = frozenset({"dictionary", "union", "run_end_encoded", "extension"})


def list_values(array: pa.Array) -> tuple[pa.Array, np.ndarray[Any, np.dtype[np.int64]]]:
    """A list-like array's leaf values and each row's offsets into them, both for this slice only.

    A map gives its items, since the keys are read from pyarrow's own cell. The values under a null
    row are kept, so every row's range is `offsets[i]:offsets[i + 1]` whatever its validity, except
    in a list view, whose null rows hold nothing. A list view's rows may overlap or leave gaps, so
    its values are taken row by row into one run (a cast to a list is not used: pyarrow 24 builds
    a short offsets buffer for it)."""
    kind = type_kind(array.type)
    if kind in _VIEW_KINDS:
        return _view_values(array)
    if kind == "fixed_size_list":
        size = array.type.list_size
        values = array.values.slice(array.offset * size, len(array) * size)
        return values, np.arange(len(array) + 1, dtype=np.int64) * size
    offsets = np.asarray(array.offsets, dtype=np.int64)
    child = array.items if kind == "map" else array.values
    return child.slice(int(offsets[0]), int(offsets[-1] - offsets[0])), offsets - offsets[0]


def _view_values(array: pa.Array) -> tuple[pa.Array, np.ndarray[Any, np.dtype[np.int64]]]:
    sizes = np.where(np.asarray(array.is_valid()), np.asarray(array.sizes, dtype=np.int64), 0)
    offsets = np.concatenate(([0], np.cumsum(sizes))).astype(np.int64)
    starts = np.asarray(array.offsets, dtype=np.int64)
    positions = np.repeat(starts - offsets[:-1], sizes) + np.arange(offsets[-1], dtype=np.int64)
    return array.values.take(pa.array(positions, pa.int64())), offsets


def _has_view(arrow_type: pa.DataType) -> bool:
    return any(type_kind(t) in _VIEW_KINDS for t in type_nodes(arrow_type))


def plain_views(data: Any) -> Any:
    """`data` with each list view, at any depth, rebuilt as a list; data with none is returned as is.

    pyarrow 24 reads a sliced list view (a nonzero offset) with its real rows as None, so no list
    view reaches `to_pandas`. The rows and their values are the same, taken through `list_values`."""
    if isinstance(data, pa.Table):
        for position, field in enumerate(data.schema):
            if _has_view(field.type):
                column = plain_views(data.column(position))
                data = data.set_column(position, field.with_type(column.type), column)
        return data
    if not isinstance(data, pa.Array | pa.ChunkedArray) or not _has_view(data.type):
        return data
    if isinstance(data, pa.ChunkedArray):
        chunks = [_plain_array(c) for c in data.chunks]
        return pa.chunked_array(chunks, type=chunks[0].type if chunks else data.type)
    return _plain_array(data)


def _plain_array(array: pa.Array) -> pa.Array:
    kind = type_kind(array.type)
    valid = np.asarray(array.is_valid())
    if kind == "struct":
        children = [plain_views(array.field(i)) for i in range(array.type.num_fields)]
        fields = [f.with_type(c.type) for f, c in zip(array.type, children, strict=True)]
        return pa.StructArray.from_arrays(children, fields=fields, mask=pa.array(~valid))
    if kind not in _LIST_KINDS:
        return array
    values, offsets = list_values(array)
    inner = plain_views(values)
    if kind == "fixed_size_list":
        return pa.FixedSizeListArray.from_arrays(inner, array.type.list_size, mask=pa.array(~valid))
    # Row validity is a mask, never a null offset: Arrow fills a null offset with the next valid one,
    # which would hand the values under a null row to the row before it. A view always becomes a
    # large list, so every chunk of a column gets the same type.
    wide = kind in {"large_list", "list_view", "large_list_view"}
    offsets_array = pa.array(offsets, pa.int64() if wide else pa.int32())
    mask = pa.array(~valid)
    if kind == "map":
        first = int(np.asarray(array.offsets)[0])
        keys = array.keys.slice(first, len(inner))
        return pa.MapArray.from_arrays(offsets_array, keys, inner, mask=mask)
    return (pa.LargeListArray if wide else pa.ListArray).from_arrays(
        offsets_array, inner, mask=mask
    )


def needs_exact_nested(array: pa.Array, *, in_list: bool = False) -> bool:
    """True when `array` holds a null integer leaf under a list or a struct, which `to_pandas` reads
    through float (a struct's nullable integer field rounds past 2**53 like a list leaf does).

    Reads `null_count` of the leaf arrays only, never a value. A plain integer column, with no
    list or struct above it, is left alone: it is a scalar column, not a nested cell."""
    arrow_type = array.type
    if pa.types.is_integer(arrow_type):
        return in_list and array.null_count > 0
    kind = type_kind(arrow_type)
    if kind in _LIST_KINDS:
        return needs_exact_nested(list_values(array)[0], in_list=True)
    if kind == "struct":
        return any(needs_exact_nested(child, in_list=True) for child in array.flatten())
    return False


def exact_nested_int_targets(table: pa.Table) -> list[str]:
    """The columns `table_to_pandas_exact_ints` rereads for nested integers.

    A list-like or struct column with an integer leaf under a list and a null in that leaf. Every
    such column is wrong in the default read, whatever consumes it, so this is not tied to the
    lossless set."""
    return [
        field.name
        for field in table.schema
        if any(needs_exact_nested(chunk) for chunk in table.column(field.name).chunks)
    ]
