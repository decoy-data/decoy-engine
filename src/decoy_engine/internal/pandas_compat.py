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
from typing import TYPE_CHECKING, Any, Final, Literal, NoReturn, cast, get_args

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine._pandas_meta import WIDENED_ATTR, present_fields_meta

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


# Arrow integer value pandas reads as NaT in a timestamp or duration column.
_ARROW_INT64_MIN = -(2**63)


def arrow_missing_mask(arr: pa.Array) -> pa.Array:
    """Rows pandas reads as missing: Arrow nulls, NaN, and the int64 minimum in a timestamp."""
    mask = pc.is_null(arr)
    if pa.types.is_floating(arr.type):
        mask = pc.or_(mask, pc.is_nan(arr))
    if pa.types.is_timestamp(arr.type) or pa.types.is_duration(arr.type):
        mask = pc.or_kleene(mask, pc.equal(arr.cast(pa.int64()), _ARROW_INT64_MIN))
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
            table.column(position).to_pandas(types_mapper=types_mapper)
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


# The one registry of widenable Arrow types, by name. Eligibility, the stored record, the profile
# field and its redaction all ask this and nothing else.
WidenedTypeName = Literal["date32[day]", "date64[ms]", "time64[ns]"]
_WIDENABLE: Final[Mapping[str, pa.DataType]] = {
    str(t): t for t in (pa.date32(), pa.date64(), pa.time64("ns"))
}
if set(_WIDENABLE) != set(get_args(WidenedTypeName)):
    raise AssertionError("_WIDENABLE and WidenedTypeName name different types")


def _is_widenable(arrow_type: pa.DataType) -> bool:
    """The types a read-only consumer can hold losslessly: dates, and nanosecond times of day."""
    return str(arrow_type) in _WIDENABLE


# A time of day widens to the duration since midnight, so a tick outside one day has no meaning.
_DAY_NS: Final = 86_400 * 10**9


def _int64_view(array: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    if isinstance(array, pa.ChunkedArray):
        return pa.chunked_array([c.view(pa.int64()) for c in array.chunks], type=pa.int64())
    return array.view(pa.int64())


def _widens_exactly(array: pa.Array | pa.ChunkedArray) -> bool:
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
        return bool(low != _ARROW_INT64_MIN)
    return bool(low >= 0 and high < _DAY_NS)


def _widen_array(array: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    """`date32` and `date64` as `timestamp[ms]`, `time64[ns]` as `duration[ns]` (time since midnight).

    Both are exact, and pandas holds them as `datetime64[ms]` and `timedelta64[ns]`."""
    if pa.types.is_date(array.type):
        return array.cast(pa.timestamp("ms"))
    return _int64_view(array).cast(pa.duration("ns"))


def _widened(table: pa.Table, names: Iterable[str]) -> tuple[pa.Table, dict[str, str]]:
    """`table` with each widenable named column replaced in place, and `{column: original type}`."""
    record: dict[str, str] = {}
    for name in names:
        position = table.schema.get_field_index(name)
        if position < 0 or not _is_widenable(table.schema.field(position).type):
            continue
        if not _widens_exactly(table.column(position)):
            continue
        field = table.schema.field(position)
        record[name] = str(field.type)
        wide = _widen_array(table.column(position))
        table = table.set_column(position, field.with_type(wide.type), wide)
    return table, record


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
        k: cast(WidenedTypeName, v) for k, v in record.items() if type(v) is str and v in _WIDENABLE
    }


def widened_type(column: Any) -> pa.DataType | None:
    """The Arrow type a widened series was read as, else None: the single lookup."""
    if not isinstance(column, pd.Series) or column.dtype.kind not in "mM":
        return None
    name = widened_columns(column).get(column.name)
    return None if name is None else _WIDENABLE[name]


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


def _projected_meta(table: pa.Table) -> pa.Table:
    """`table` carrying only the pandas descriptors of the fields it holds.

    The reduction itself is `present_fields_meta`, so the admission verdict judges the blob a
    route converts. The same table object comes back when nothing is dropped."""
    if not isinstance(table, pa.Table):
        return table
    schema = table.schema
    reduced = present_fields_meta(schema)
    if reduced is schema:
        return table
    return table.replace_schema_metadata(reduced.metadata)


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
    return _stamped(
        frame, _record_from_frame(frame, table, physical, ignore_metadata, on_unrepresentable)
    )


def _record_from_frame(
    frame: pd.DataFrame,
    original: pa.Table,
    physical: Mapping[str, str],
    ignore_metadata: bool,
    on_unrepresentable: _OnUnrepresentable,
) -> dict[Any, str]:
    """`{label: original Arrow type}` for each widened column, keyed by the frame's own label.

    A zero-row conversion of the unwidened table takes the same footer path as the real one, so
    it maps each widened field (`physical`) to its frame position. The footer can relabel a
    field, so the physical name is never the key, and a datetime dtype alone records nothing."""
    if not physical:
        return {}
    source = original if ignore_metadata else _projected_meta(original)
    failure: ClassifiedFailure | None = None
    try:
        probe = source.slice(0, 0).to_pandas(
            types_mapper=pd.ArrowDtype, ignore_metadata=ignore_metadata
        )
        stored = source.schema.pandas_metadata or {}
    except (*_UNREPRESENTABLE, TypeError, KeyError) as exc:
        failure, raised = _classify(exc), exc
    else:
        raised = None
    if raised is not None:  # outside the handler: memory and resource failures keep their class
        _raise_resource(failure, raised)
        if failure is not None and failure.fresh is not None:
            raise failure.fresh from None
        _fail(on_unrepresentable, None)
    raw = stored.get("index_columns") if isinstance(stored, dict) and not ignore_metadata else None
    index = {c for c in raw if isinstance(c, str)} if isinstance(raw, list) else set()
    fields = [n for n in source.schema.names if n not in index]
    if not probe.columns.equals(frame.columns) or len(fields) != len(frame.columns):
        _fail(on_unrepresentable, None)
    record: dict[Any, str] = {}
    for position, name in enumerate(fields):
        if name not in physical or frame.dtypes.iloc[position].kind not in "mM":
            continue
        label = frame.columns[position]
        if len(frame.columns.get_indexer_for([label])) > 1:
            _fail(on_unrepresentable, str(label))
        record[label] = physical[name]
    return record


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
        converted = current if ignore_metadata else _projected_meta(current)
        try:
            frame = converted.to_pandas(types_mapper=types_mapper, ignore_metadata=ignore_metadata)
            return frame, record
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
            if (
                own is None
                or position < 0
                or not _is_widenable(current.schema.field(position).type)
            ):
                continue
            if own.fresh is not None:
                raise own.fresh from None
        wide, added = _widened(current, [n for n, own in failing if own is None])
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
            series = current.to_pandas(types_mapper=types_mapper)
            if attempt:
                series.attrs[WIDENED_ATTR] = {name: str(array.type)}
            return series
        except _UNREPRESENTABLE as exc:
            failure = _classify(exc)
            original = exc
        _raise_resource(failure, original)
        if attempt or not widen or not _is_widenable(array.type):
            break
        if failure is not None and failure.fresh is not None:
            raise failure.fresh from None  # a memory failure is never widened away
        if not _widens_exactly(array):
            break
        current = _widen_array(array)
    twin = failure.fresh if failure is not None else None
    if twin is not None:
        try:
            array.to_pandas(types_mapper=types_mapper)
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
            wide, physical = _widened(table, union)
            frame, _ = _convert(wide, **{**kwargs, "widen": False})
        record = _record_from_frame(
            frame, table, physical, kwargs["ignore_metadata"], on_unrepresentable
        )
        frames.append(_stamped(frame, record))
    return frames[0], frames[1]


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
    beyond 2**53. Columns not named, or not integer-typed, keep pyarrow's default. A column that
    does not fit its own dtype calls `on_unconvertible(column)` (or `on_unrepresentable` when none
    is given), which must raise.
    """
    df = arrow_to_frame(table, on_unrepresentable=on_unrepresentable)
    for col in columns:
        if col not in table.column_names or not pa.types.is_integer(table.schema.field(col).type):
            continue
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
