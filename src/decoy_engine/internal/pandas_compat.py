"""Cross-version pandas compatibility helpers.

CONTRACT (audit M5, 2026-06-12): dtype labels emitted into persisted
payloads (ColumnProfile, distribution snapshots) feed user-held snapshot
digests, so they must not drift when the pandas version changes. pandas
3 made ``str`` the default inferred string dtype where pandas 1.5-2.x
inferred ``object``; reporting the new label verbatim silently broke
every pre-existing baseline digest.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, NoReturn, cast

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine._pandas_meta import WIDENED_ATTR, arrow_columns
from decoy_engine.internal.arrow_meta_prep import _label_free_meta, _projected_meta
from decoy_engine.internal.arrow_widening import (
    ARROW_INT64_MIN,
    WIDENABLE,
    WidenedTypeName,
    is_widenable,
    widen_array,
    widen_columns,
    widens_exactly,
)

if TYPE_CHECKING:
    from decoy_engine.fileaccess import ClassifiedFailure

# Typed as Any: the compute kernels are registered at runtime, so stubs miss them.
pc: Any = importlib.import_module("pyarrow.compute")

# pandas-3 default datetime inference resolution is 'us' where 1.5-2.x
# always produced 'ns'. Resolution is uniform within one pandas version,
# so cross-frame drift comparison loses nothing by pinning the label.
_DATETIME_RES = re.compile(r"^datetime64\[(s|ms|us|ns)(, .+)?\]\Z")


def canonical_dtype_label(dtype: Any) -> str:
    """Stable dtype label across pandas major versions.

    Two pandas-3 inference changes are normalized to their historical
    labels so digests stay byte-stable across the 2.x -> 3.x boundary:
    the DEFAULT inferred string dtype (``str`` -> ``object``) and the
    default datetime resolution (``datetime64[us]`` ->
    ``datetime64[ns]``, timezone suffix preserved). Explicitly-requested
    extension dtypes (``string``, ``string[pyarrow]``, ...) pass through
    unchanged, as do all other dtypes.
    """
    label = str(dtype)
    if label == "str":
        return "object"
    m = _DATETIME_RES.match(label)
    if m:
        return f"datetime64[ns{m.group(2) or ''}]"
    return label


def arrow_missing_mask(arr: pa.Array) -> pa.Array:
    """Rows pandas reads as missing: Arrow nulls, NaN, and the int64 minimum in a timestamp."""
    mask = pc.is_null(arr)
    if pa.types.is_floating(arr.type):
        mask = pc.or_(mask, pc.is_nan(arr))
    if pa.types.is_timestamp(arr.type) or pa.types.is_duration(arr.type):
        mask = pc.or_kleene(mask, pc.equal(arr.cast(pa.int64()), ARROW_INT64_MIN))
    return pc.fill_null(mask, True)


def arrow_dtype_label(t: pa.DataType, has_missing: bool, canonical: Any) -> str:
    """The dtype label pandas gives the column an Arrow column of type `t` converts to."""
    if pa.types.is_integer(t):
        return "float64" if has_missing else str(t)
    if pa.types.is_boolean(t):
        return "object" if has_missing else "bool"
    if pa.types.is_floating(t):
        return {16: "float16", 32: "float32", 64: "float64"}[t.bit_width]
    if pa.types.is_timestamp(t):
        # The pandas dtype names a zone through its tzinfo (`pytz.FixedOffset(330)` for
        # "+05:30"), so ask pyarrow for the dtype it converts to instead of formatting `tz`.
        return str(canonical(str(t.to_pandas_dtype())))
    if pa.types.is_duration(t):
        return f"timedelta64[{t.unit}]"
    if pa.types.is_dictionary(t):
        return "category"
    return "object"


def utc_naive_datetimes(series: pd.Series) -> pd.Series:
    """Coerce to datetimes, drop what does not parse, and express tz-aware values as naive UTC.

    Snapshot datetime stats and the fitted resolution must read values in the same time
    frame, and two machines in different zones must not diverge, so both call this one rule.
    """
    stamps = pd.to_datetime(series, errors="coerce").dropna()
    if getattr(stamps.dtype, "tz", None) is not None:
        stamps = stamps.dt.tz_convert("UTC").dt.tz_localize(None)
    return stamps


# Each Arrow integer type maps to its own same-width, same-signedness nullable pandas dtype, so a
# null-bearing integer column stays exact (no float64 round trip) and keeps its width.
_ARROW_INT_TO_NULLABLE_DTYPE: Final[dict[pa.DataType, type[pd.api.extensions.ExtensionDtype]]] = {
    pa.int8(): pd.Int8Dtype,
    pa.int16(): pd.Int16Dtype,
    pa.int32(): pd.Int32Dtype,
    pa.int64(): pd.Int64Dtype,
    pa.uint8(): pd.UInt8Dtype,
    pa.uint16(): pd.UInt16Dtype,
    pa.uint32(): pd.UInt32Dtype,
    pa.uint64(): pd.UInt64Dtype,
}


def exact_int_types_mapper(arrow_type: pa.DataType) -> pd.api.extensions.ExtensionDtype | None:
    """`to_pandas(types_mapper=...)` hook: the nullable dtype for an Arrow integer type, else None."""
    dtype_cls = _ARROW_INT_TO_NULLABLE_DTYPE.get(arrow_type)
    return dtype_cls() if dtype_cls is not None else None


# A value pandas cannot hold raises ValueError (a date past year 9999; ArrowInvalid is a subclass,
# as is a sub-microsecond time64), OverflowError, or a bare ArrowException (a string with invalid
# UTF-8: "Wrapping <cell text> failed"). Every one quotes the cell.
_UNREPRESENTABLE: Final = (pa.ArrowException, ValueError, OverflowError)


_Mapper = Callable[[pa.DataType], pd.api.extensions.ExtensionDtype | None]


def _has_uint64_index(arrow_type: pa.DataType) -> bool:
    return pa.types.is_dictionary(arrow_type) and arrow_type.index_type == pa.uint64()


def _signed_index_array(array: pa.Array) -> pa.Array:
    """`array` with its uint64 dictionary index recast to int64."""
    # A safe cast: an index of 2**63 or more raises `ArrowInvalid`, never wraps to a missing code.
    return pa.DictionaryArray.from_arrays(
        array.indices.cast(pa.int64()), array.dictionary, ordered=array.type.ordered
    )


def _needs_recast(arrow_type: pa.DataType, types_mapper: _Mapper | None) -> bool:
    """Whether a uint64 dictionary needs the signed-index recast.

    A mapper claim is read before and after the recast: only `None` both times, or a
    `pd.ArrowDtype` for the source type (which converts through `__from_arrow__` on both stacks),
    is accepted. Any other claim would see a different type after the recast, or reach a writer
    that pyarrow 24 refuses, so it raises `TypeError` with fixed text."""
    if not _has_uint64_index(arrow_type):
        return False
    if not types_mapper:  # pyarrow tests the mapper by truth, not identity
        return True
    claimed = types_mapper(arrow_type)
    if isinstance(claimed, pd.ArrowDtype):
        return False
    signed = pa.dictionary(pa.int64(), arrow_type.value_type, arrow_type.ordered)
    if claimed is None and types_mapper(signed) is None:
        return True
    raise TypeError(
        "types_mapper must return None or a pandas ArrowDtype for a "
        "dictionary column with uint64 indices"
    )


def _signed_dictionary_indices(
    data: pa.Table | pa.Array | pa.ChunkedArray, types_mapper: _Mapper | None = None
) -> pa.Table | pa.Array | pa.ChunkedArray:
    """`data` with each top-level uint64 dictionary index recast to int64.

    pandas keeps no Arrow index type in a categorical, so the result is the same on every pyarrow.
    pyarrow before 26 refuses unsigned 64-bit indices in its categorical writer and 26 converts
    them; one signed index gives both stacks the same path. A column whose `types_mapper` claim is
    a `pd.ArrowDtype` for the source type is left as it is; any other claim raises `TypeError`.
    Values and nulls are untouched, and a dictionary nested in a list or struct already converts on
    both, so there is no recursion. Data with no such column is returned as is. Call this inside the handler that wraps `to_pandas`, so a failed cast is
    classified like any conversion failure."""
    if isinstance(data, pa.Table):
        for position, field in enumerate(data.schema):
            if _needs_recast(field.type, types_mapper):
                column = _signed_dictionary_indices(data.column(position))
                data = data.set_column(position, field.with_type(column.type), column)
        return data
    if not isinstance(data, pa.Array | pa.ChunkedArray) or not _needs_recast(
        data.type, types_mapper
    ):
        return data
    if isinstance(data, pa.ChunkedArray):
        kind = pa.dictionary(pa.int64(), data.type.value_type, data.type.ordered)
        return pa.chunked_array([_signed_index_array(c) for c in data.chunks], type=kind)
    return _signed_index_array(data)


# The callback is told the failing column, or None when no single column reproduces the failure.
_OnUnrepresentable = Callable[[str | None], NoReturn]


def _fail(on_unrepresentable: Callable[[Any], NoReturn], column: str | None) -> NoReturn:
    on_unrepresentable(column)
    raise TypeError("on_unrepresentable must raise")


def _classify(exc: Exception) -> ClassifiedFailure | None:
    """The one memory classification (`fileaccess.classified_failure`); imported late, see above."""
    from decoy_engine.fileaccess import classified_failure

    return classified_failure(exc)


def _raise_resource(failure: ClassifiedFailure | None, original: BaseException) -> None:
    """Raise a memory or resource failure value-free; return for any other kind.

    Called after the handler has closed. `fresh` carries no chain and fixed text; a type that
    cannot be rebuilt keeps the original object.
    """
    if failure is None or failure.kind == "text_memory":
        return
    if failure.fresh is not None:
        raise failure.fresh
    raise original


def _first_failing_column(
    table: pa.Table, types_mapper: _Mapper | None, *, collect: bool = False
) -> list[tuple[str, ClassifiedFailure | None]]:
    """The first column that does not convert alone (every such column with `collect`), or [].

    Each entry carries the column's own classified failure (a memory text), or None. A recognized
    conversion failure counts as that column failing: its text may quote a cell and is dropped
    here, never chained. A resource failure, or any other exception, propagates as itself.
    """
    failing: list[tuple[str, ClassifiedFailure | None]] = []
    for position, name in enumerate(table.column_names):
        try:
            _signed_dictionary_indices(table.column(position), types_mapper).to_pandas(
                types_mapper=types_mapper
            )
        except _UNREPRESENTABLE as exc:
            failure = _classify(exc)
            original = exc
        else:
            continue
        _raise_resource(failure, original)
        failing.append((name, failure))
        if not collect:
            break
    return failing


def _stamped(frame: pd.DataFrame, record: Mapping[str, str]) -> pd.DataFrame:
    """`frame` whose widened record is this conversion's own: one restored from stored pandas
    metadata names no real widening and could carry any text, so it is dropped."""
    frame.attrs.pop(WIDENED_ATTR, None)
    if record:
        frame.attrs[WIDENED_ATTR] = dict(record)
    return frame


def widened_columns(frame: pd.DataFrame | pd.Series) -> Mapping[Any, WidenedTypeName]:
    """Experimental: column name to the Arrow type it had before widening; empty when none was."""
    record = frame.attrs.get(WIDENED_ATTR)
    if not isinstance(record, Mapping):
        return {}
    return {
        k: cast(WidenedTypeName, v) for k, v in record.items() if type(v) is str and v in WIDENABLE
    }


def widened_type(column: Any) -> pa.DataType | None:
    """The Arrow type a widened series was read as, else None: the single lookup."""
    if not isinstance(column, pd.Series) or column.dtype.kind not in "mM":
        return None
    name = widened_columns(column).get(column.name)
    return None if name is None else WIDENABLE[name]


def text_form(column: pd.Series) -> pd.Series:
    """Each value of `column` as text. A widened time of day is formatted per value: pandas formats
    a timedelta column as a whole, so midnight would read differently by neighbour."""
    if widened_type(column) == pa.time64("ns"):
        return column.map(str).astype(str)
    return column.astype(str)


def unwidened(column: Any) -> Any:
    """A widened series as the Arrow array it was read from; any other column unchanged.

    Identity and distinct counts read this, so widening never changes what counts as the same
    value: a widened date compares as a date, not as the midnight that starts it."""
    original = widened_type(column)
    if original is None:
        return column
    wide = pa.array(column, from_pandas=True)
    if pa.types.is_time64(original):
        return wide.view(original)
    return wide.cast(original)


def arrow_to_frame(
    table: pa.Table,
    *,
    on_unrepresentable: _OnUnrepresentable,
    widen: bool = False,
    types_mapper: _Mapper | None = None,
    ignore_metadata: bool = False,
) -> pd.DataFrame:
    """Experimental: the one Arrow-to-pandas conversion of a table (source-read boundary, S1b).

    A column pandas cannot hold calls `on_unrepresentable(column)` (None when no single column
    reproduces the failure) after the conversion's handler has closed, so the coded error carries
    no pandas or Arrow text (which quotes the value). `ignore_metadata` keeps every physical
    field a plain column under its own name, instead of restoring a stored pandas index.

    With `widen=True` a `date32`, `date64` or nanosecond `time64` column pandas cannot hold is
    converted to `datetime64[ms]` or `timedelta64[ns]` instead, and `widened_columns(frame)` names
    it. Columns that convert normally keep their normal dtype. Only read-only consumers widen: a
    caller that writes the frame back to Arrow would change the column type.
    """
    frame, physical = _convert(
        table,
        on_unrepresentable=on_unrepresentable,
        widen=widen,
        types_mapper=types_mapper,
        ignore_metadata=ignore_metadata,
    )
    return _stamped(frame, _record_from_frame(frame, physical, on_unrepresentable))


def _record_from_frame(
    frame: pd.DataFrame,
    physical: Mapping[str, str],
    on_unrepresentable: _OnUnrepresentable,
) -> dict[str, str]:
    """`{field name: original Arrow type}` for each widened column that is a datetime in `frame`.

    `_convert` named the frame's columns by field name, so the record is keyed by that name and
    a datetime dtype alone records nothing."""
    record: dict[str, str] = {}
    for position, name in enumerate(frame.columns):
        if name not in physical or frame.dtypes.iloc[position].kind not in "mM":
            continue
        if len(frame.columns.get_indexer_for([name])) > 1:
            _fail(on_unrepresentable, str(name))
        record[name] = physical[name]
    return record


def _named_by_field(
    frame: pd.DataFrame, converted: pa.Table, on_unrepresentable: _OnUnrepresentable
) -> pd.DataFrame:
    """`frame` with its columns named by the table's physical field names.

    A pandas label read from stored metadata (a relabelled field, a swap, an integer, `None` or
    tuple label) is never trusted: the plan, the profile and the handlers all address a column by
    its field name. Position is the link, and the non-index fields keep their physical order in
    the converted frame. A count that differs means pandas read the table some other way, which
    is refused without a value."""
    fields = list(arrow_columns(converted.schema))
    if len(fields) != len(frame.columns):
        _fail(on_unrepresentable, None)
    frame.columns = pd.Index(fields, dtype=object, tupleize_cols=False)
    return frame


def _convert(
    table: pa.Table,
    *,
    on_unrepresentable: _OnUnrepresentable,
    widen: bool,
    types_mapper: _Mapper | None,
    ignore_metadata: bool,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """The conversion and widening retry; the record is keyed by physical field name."""
    record: dict[str, str] = {}
    current = table
    failing: list[tuple[str, ClassifiedFailure | None]] = []
    for attempt in range(2):
        converted = current if ignore_metadata else _label_free_meta(_projected_meta(current))
        try:
            frame = _signed_dictionary_indices(converted, types_mapper).to_pandas(
                types_mapper=types_mapper, ignore_metadata=ignore_metadata
            )
            if ignore_metadata:
                converted = converted.replace_schema_metadata(None)
            return _named_by_field(frame, converted, on_unrepresentable), record
        except _UNREPRESENTABLE as exc:
            failure = _classify(exc)
            original = exc
        _raise_resource(failure, original)
        twin = failure.fresh if failure is not None else None
        # Probed outside the handler above, so no exception raised from here carries a context
        # that quotes the value.
        failing = _first_failing_column(current, types_mapper, collect=True)
        if attempt or not widen or not failing:
            break
        # A memory failure of a widenable column is the caller's to classify, never widened away.
        for name, own in failing:
            position = current.schema.get_field_index(name)
            if own is None or position < 0 or not is_widenable(current.schema.field(position).type):
                continue
            if own.fresh is not None:
                raise own.fresh from None
        wide, added = widen_columns(current, [n for n, own in failing if own is None])
        failing = [(n, own) for n, own in failing if n not in added]
        if failing:
            break
        if twin is not None:
            raise twin from None  # a whole-table memory failure is never widened away
        current, record = wide, added
    column = failing[0][0] if failing else None
    if column is None and twin is not None:
        raise twin from None
    _fail(on_unrepresentable, column)


def arrow_to_series(
    array: pa.Array | pa.ChunkedArray,
    *,
    on_unrepresentable: Callable[[str], NoReturn],
    widen: bool = False,
    types_mapper: _Mapper | None = None,
    name: str = "",
) -> pd.Series:
    """Experimental: `arrow_to_frame` for one column; `name` is what the callback is told.

    With `widen=True` a failing date or nanosecond time is widened as in `arrow_to_frame`."""
    current = array
    for attempt in range(2):
        try:
            signed = _signed_dictionary_indices(current, types_mapper)
            series = signed.to_pandas(types_mapper=types_mapper)
            if signed is not current:
                # The rebuilt array has no field name; the source's name stays the Series name.
                series.name = getattr(current, "_name", None)
            if attempt:
                series.attrs[WIDENED_ATTR] = {name: str(array.type)}
            return series
        except _UNREPRESENTABLE as exc:
            failure = _classify(exc)
            original = exc
        _raise_resource(failure, original)
        if attempt or not widen or not is_widenable(array.type):
            break
        if failure is not None and failure.fresh is not None:
            raise failure.fresh from None  # a memory failure is never widened away
        if not widens_exactly(array):
            break
        current = widen_array(array)
    twin = failure.fresh if failure is not None else None
    if twin is not None:
        try:
            _signed_dictionary_indices(array, types_mapper).to_pandas(types_mapper=types_mapper)
        except _UNREPRESENTABLE as exc:
            retry_failure = _classify(exc)
            retry_original = exc
        else:
            raise twin from None
        # The retry can hit a typed allocation failure the first attempt reported ambiguously.
        _raise_resource(retry_failure, retry_original)
    _fail(on_unrepresentable, name)


def arrow_to_frame_pair(
    source: pa.Table,
    output: pa.Table,
    *,
    on_unrepresentable: _OnUnrepresentable,
    widen: bool = False,
    types_mapper: _Mapper | None = None,
    ignore_metadata: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Experimental: a source table and its output converted together, one rule for both sides.

    A column widened on either side is widened on both, so a source date past year 9999 and an
    in-range output date compare as the same type. Converted alone, the output stays
    `datetime.date` objects and `==` against the widened source reads every row as changed."""
    kwargs: dict[str, Any] = {
        "on_unrepresentable": on_unrepresentable,
        "widen": widen,
        "types_mapper": types_mapper,
        "ignore_metadata": ignore_metadata,
    }
    frames: list[pd.DataFrame] = []
    converted = [_convert(t, **kwargs) for t in (source, output)]
    union = set(converted[0][1]) | set(converted[1][1])
    for table, (frame, physical) in zip((source, output), converted, strict=True):
        if union - set(physical):
            wide, physical = widen_columns(table, union)
            frame, _ = _convert(wide, **{**kwargs, "widen": False})
        record = _record_from_frame(frame, physical, on_unrepresentable)
        frames.append(_stamped(frame, record))
    return frames[0], frames[1]


def exact_int_targets(table: pa.Table, columns: Iterable[str]) -> list[str]:
    """The named columns `table_to_pandas_exact_ints` re-reads: present and integer-typed."""
    fields = {f.name: f.type for f in table.schema}
    return [col for col in columns if col in fields and pa.types.is_integer(fields[col])]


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


def table_to_pandas_exact_ints(
    table: pa.Table,
    columns: Iterable[str],
    *,
    on_unrepresentable: _OnUnrepresentable,
    types_mapper: _Mapper = exact_int_types_mapper,
    on_unconvertible: Callable[[str], NoReturn] | None = None,
) -> pd.DataFrame:
    """`arrow_to_frame` with the named integer columns kept exact as nullable integer dtypes.

    Plain `to_pandas()` widens an integer column holding any null to float64, which rounds values
    beyond 2**53. Other columns keep pyarrow's default (`exact_int_targets`). A column that does
    not fit its dtype calls `on_unconvertible(column)` (else `on_unrepresentable`), which raises.
    """
    df = arrow_to_frame(table, on_unrepresentable=on_unrepresentable)
    for col in exact_int_targets(table, columns):
        series = arrow_to_series(
            table.column(col),
            on_unrepresentable=on_unconvertible or on_unrepresentable,
            types_mapper=types_mapper,
            name=col,
        )
        # `.array` carries no index, so the assignment is positional even when `df` has a
        # non-default index.
        df[col] = series.array
    return df


def numeric_cells(series: pd.Series) -> np.ndarray[Any, np.dtype[np.float64]]:
    return np.asarray(pd.to_numeric(series, errors="coerce").dropna(), dtype=float)


def finite_numeric_cells(series: pd.Series) -> np.ndarray[Any, np.dtype[np.float64]]:
    """The series' numeric cells as floats with nan and +-inf dropped."""
    arr = numeric_cells(series)
    return np.extract(np.isfinite(arr), arr)


# numpy refuses a bin count for a range that is too narrow (1e15 plus noise) or too wide (+-1e308).
_REFUSED = (ValueError, IndexError)


def _right_closed_histogram(
    values: np.ndarray[Any, np.dtype[np.float64]], bins: int, lo: float, hi: float
) -> tuple[Any, Any]:
    """`bins` equal-width bins over `[lo, hi]`, each `(left, right]` and `lo` in the first.

    This is the `pd.cut(include_lowest=True)` rule. When `hi - lo` is finite the edges are
    exactly `np.linspace(lo, hi, bins + 1)`, as in pandas, so a value on a boundary lands in
    the same bin. Only when `hi - lo` overflows (`[-max, max]`) is each edge `lo*(1-t) + hi*t`,
    which never passes float max, with the edges kept nondecreasing. Edges may repeat when the
    range sits at the float floor; the counts still add up.
    """
    if np.isfinite(hi - lo):
        edges = np.linspace(lo, hi, bins + 1)
    else:
        t = np.linspace(0.0, 1.0, bins + 1)
        edges = np.maximum.accumulate(lo * (1.0 - t) + hi * t)
        edges[0], edges[-1] = lo, hi
    codes = np.clip(np.searchsorted(edges, values, side="left") - 1, 0, bins - 1)
    return np.bincount(codes, minlength=bins), edges


def histogram_for_range(
    values: np.ndarray[Any, np.dtype[np.float64]],
    bins: int,
    lo: float,
    hi: float,
    *,
    right_closed: bool = False,
) -> tuple[Any, Any]:
    """Counts and edges over `[lo, hi]`; fewer bins than asked when numpy refuses `bins`.

    A snapshot must not crash on such a column. No error text is kept, so no cell can leak.
    `right_closed` counts as `pd.cut` does and always returns exactly `bins` bins.
    """
    with np.errstate(all="ignore"):
        if right_closed:
            return _right_closed_histogram(values, bins, lo, hi)
        try:
            return np.histogram(values, bins=bins, range=(lo, hi))
        except _REFUSED:
            pass
        good, bad = 1, bins  # `bad` is refused; bisect for the largest accepted count below it
        while bad - good > 1:
            mid = (good + bad) // 2
            try:
                np.histogram(values, bins=mid, range=(lo, hi))
                good = mid
            except _REFUSED:
                bad = mid
        try:
            return np.histogram(values, bins=good, range=(lo, hi))
        except _REFUSED:
            return np.array([values.size]), np.array([lo, hi])
