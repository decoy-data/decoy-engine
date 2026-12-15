"""The checked source read (DATE-RANGE-SENTINEL S5a, section 4.4b).

`check_source_dates` is the one place the source date domain is judged: the type gate, the
strategy input restrictions (dictionary, pandas metadata), the calendar day of a `date64` and the
cell domain. A plain date or timestamp cell that pandas and Python cannot hold is refused here, on
every route, before anything converts it.

`date_read` is the set of physical field names a date strategy reads in the table. A field outside
it keeps main's conversion, so only rule 1 applies to it. The check returns its input object on
every admitted input and never converts to pandas. The text of every refusal names the table and
the column and holds no value.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from typing import Any, Final, NoReturn, TypeVar

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine._arrow_types import (
    CALENDAR_FIRST_DAY_NUMBER,
    CALENDAR_LAST_DAY_NUMBER,
    is_admitted_date_shape,
    is_date_dictionary,
    is_date_leaf,
    is_unclassified,
    type_kind,
    type_nodes,
)
from decoy_engine._pandas_meta import MalformedMeta, parse_source_meta, present_fields_meta
from decoy_engine.io._descriptor_channels import asks_arrow_date64, descriptor_verdict
from decoy_engine.io.bounded_reader import (
    SourceDateTypeUnsupportedError,
    SourceDateUnrepresentableError,
)

_pc: Any = pc  # pc.* funcs are generated at import; the stubs miss them.
_Batch = TypeVar("_Batch", pa.Table, pa.RecordBatch)

_MS_PER_DAY = 86_400_000
_WINDOW_ROWS = 65_536  # rows scanned at once, so scratch stays small on a long column
_TICKS_PER_SECOND = {"s": 1, "ms": 1_000, "us": 1_000_000, "ns": 1_000_000_000}
_SECONDS_PER_DAY = 86_400
# pandas reads the int64 minimum as NaT, so it is never a holdable instant.
_FIRST_TICK = int(np.iinfo(np.int64).min) + 1
_LAST_TICK = int(np.iinfo(np.int64).max)
# Two days is wider than any zone offset, so a cell this far inside the span needs no zone test.
_ZONE_MARGIN_DAYS = 2


def _holds_dates(arrow_type: pa.DataType) -> bool:
    """Whether a value of this type can contain a date or timestamp, at any depth. A layout the
    type walker cannot place counts as holding one, so it is refused, never passed."""
    return any(is_date_leaf(node) or is_unclassified(node) for node in type_nodes(arrow_type))


def _refuse(table: str, column: str | None, kind: str, *, container: bool = False) -> NoReturn:
    # No handler is open at the raise, so the error carries no cause or context.
    raise SourceDateTypeUnsupportedError(table=table, column=column, kind=kind, container=container)


def check_source_schema(schema: pa.Schema, *, table: str, date_read: Collection[str]) -> None:
    """Refuse a schema by rules 1 to 3, reading no row.

    Rule 1 covers every field. A malformed pandas blob then refuses before any field rule, and
    rules 2 and 3 run over the fields in `date_read`, in schema order. The blob is first reduced
    to the fields the schema holds, so the verdict judges what a route converts for it."""
    schema = present_fields_meta(schema)
    for name, arrow_type in zip(schema.names, schema.types, strict=True):
        if _holds_dates(arrow_type) and not is_admitted_date_shape(arrow_type):
            _refuse(table, name, type_kind(arrow_type), container=True)
    reads = [f for f in schema if f.name in date_read]
    if not reads:
        return
    meta = parse_source_meta(schema)
    if isinstance(meta, MalformedMeta):
        _refuse(table, meta.field, "pandas_metadata")
    for field in reads:
        if is_date_dictionary(field.type):
            _refuse(table, field.name, "dictionary")
        if descriptor_verdict(field, meta) != "identity":
            _refuse(table, field.name, "pandas_metadata")


def bind_date_read(schema: pa.Schema, candidates: Collection[str]) -> frozenset[str]:
    """The candidate names that are physical fields of `schema`, less its stored index fields.

    Both doors bind through here. Candidates are matched to field names by exact equality, so a
    table with none never parses the blob. A malformed blob keeps the candidates, so
    `check_source_schema` reaches its typed refusal before anything reads the index."""
    present = frozenset(candidates) & frozenset(schema.names)
    if not present:
        return present
    meta = parse_source_meta(present_fields_meta(schema))
    return present if isinstance(meta, MalformedMeta) else present - meta.stored_index


def date_scan_fields(schema: pa.Schema, read: Collection[str]) -> list[str]:
    """The fields a column-only scan of a lazy source reads: `read`, then every other plain date
    or timestamp field, in schema order. Rules 2 to 4 judge only `read`; the cell domain judges
    every plain date field, so a passed-through column is scanned too."""
    return [
        f.name
        for f in schema
        if f.name in read
        or pa.types.is_date32(f.type)
        or pa.types.is_date64(f.type)
        or pa.types.is_timestamp(f.type)
    ]


def _has_time_of_day(column: pa.Array | pa.ChunkedArray) -> bool:
    """Whether a `date64` column holds a non-null value that is not a whole number of days."""
    for start in range(0, len(column), _WINDOW_ROWS):
        ticks = column.slice(start, _WINDOW_ROWS).cast(pa.int64())
        days = _pc.divide(ticks, pa.scalar(_MS_PER_DAY, pa.int64()))  # truncates toward zero
        rest = _pc.subtract(ticks, _pc.multiply(days, pa.scalar(_MS_PER_DAY, pa.int64())))
        if _pc.any(_pc.not_equal(rest, 0)).as_py():
            return True
    return False


def _span(unit: str) -> tuple[int, int]:
    """First and last tick of calendar years 1 to 9999 in one unit, inside the int64 range."""
    per_day = _TICKS_PER_SECOND[unit] * _SECONDS_PER_DAY
    low = max(CALENDAR_FIRST_DAY_NUMBER * per_day, _FIRST_TICK)
    high = min((CALENDAR_LAST_DAY_NUMBER + 1) * per_day - 1, _LAST_TICK)
    return low, high


def _date64_span(*, floors: bool) -> tuple[int, int]:
    """The `date64` ticks whose day is in the calendar. A bare value gets its day truncated toward
    zero. A field read as `ArrowDtype(date64[ms])` gets it floored, which moves the low edge up."""
    first = CALENDAR_FIRST_DAY_NUMBER * _MS_PER_DAY
    low = first if floors else first - _MS_PER_DAY + 1
    return low, (CALENDAR_LAST_DAY_NUMBER + 1) * _MS_PER_DAY - 1


def _count_true(mask: Any) -> int:
    return int(_pc.sum(mask).as_py() or 0)


def _outside(ints: Any, low: int, high: int) -> Any:
    """Per-cell mask of the cells outside `[low, high]`; a null cell stays null."""
    return _pc.or_(
        _pc.less(ints, pa.scalar(low, ints.type)), _pc.greater(ints, pa.scalar(high, ints.type))
    )


# What a refused or unreadable zone string raises: pyarrow's own error is a `KeyError` subclass, and
# pandas raises `TypeError` for a `dateutil/` name it cannot find.
_ZONE_REFUSED: Final = (KeyError, ValueError, TypeError, pa.ArrowException)


def _resolve_zone(zone: str) -> Any | None:
    """The tzinfo pandas reads this zone name with, or None when the zone is not accepted.

    A zone counts only when pyarrow itself accepts the string, since pyarrow converts the column
    to pandas later: pandas alone takes `+0530` (and misreads it), `-0800`, `tzlocal()` and
    `dateutil/` names that pyarrow refuses. The offset is then asked of pandas, never of pyarrow:
    pyarrow 24 hands pandas a pytz zone and pyarrow 26 a zoneinfo zone, and the two disagree on the
    offset before a zone's first rule (New York local mean time is -4:56 in pytz and -4:56:02 in
    zoneinfo), which moves a cell at the nanosecond edge across the line. pandas 2 resolves a name
    the same way on both stacks. A fixed offset comes back as `datetime.timezone`."""
    try:
        pa.lib.string_to_tzinfo(zone)
        return pd.DatetimeTZDtype(unit="ns", tz=zone).tz
    except _ZONE_REFUSED:
        return None


def _band_failures(values: Any, tzinfo: Any, unit: str, low: int, high: int) -> list[int]:
    """The distinct instants whose local time leaves `[low, high]` or cannot be converted. The
    offset is added back to the integer tick, so the unit's precision is kept."""
    ticks = _TICKS_PER_SECOND[unit]
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    failed: list[int] = []
    for value in _pc.unique(values).to_pylist():
        try:
            offset = (epoch + timedelta(seconds=value // ticks)).astimezone(tzinfo).utcoffset()
        except OverflowError:
            failed.append(value)
            continue
        shift = 0 if offset is None else int(offset.total_seconds()) * ticks
        if not low <= value + shift <= high:
            failed.append(value)
    return failed


def _zoned_failures(ints: Any, tzinfo: Any, unit: str, low: int, high: int) -> int:
    """Rows outside the span, plus rows near its edge whose local time leaves it."""
    margin = _ZONE_MARGIN_DAYS * _TICKS_PER_SECOND[unit] * _SECONDS_PER_DAY
    rows = _count_true(_outside(ints, low, high))
    near_edge = _pc.and_(
        _pc.invert(_outside(ints, low, high)), _outside(ints, low + margin, high - margin)
    )
    edge_values = _pc.filter(ints, _pc.fill_null(near_edge, False))
    failed = _band_failures(edge_values, tzinfo, unit, low, high) if len(edge_values) else []
    if failed:
        rows += _count_true(_pc.is_in(ints, value_set=pa.array(failed, pa.int64())))
    return rows


def _unholdable_rows(column: Any, field: pa.Field, *, floors: bool) -> int | None:
    """The non-null rows of one plain date or timestamp column that no route can hold, or None
    when the column is holdable. A zone that does not resolve refuses the column with the count
    of its non-null rows, which is 0 when it is empty. One window is read at a time."""
    arrow_type = field.type
    zone = arrow_type.tz if pa.types.is_timestamp(arrow_type) else None
    tzinfo = None if zone is None else _resolve_zone(zone)
    unresolved = zone is not None and tzinfo is None
    if pa.types.is_date32(arrow_type):
        (low, high), cast_to = (CALENDAR_FIRST_DAY_NUMBER, CALENDAR_LAST_DAY_NUMBER), pa.int32()
    elif pa.types.is_date64(arrow_type):
        (low, high), cast_to = _date64_span(floors=floors), pa.int64()
    else:
        (low, high), cast_to = _span(arrow_type.unit), pa.int64()
    rows = 0
    for start in range(0, len(column), _WINDOW_ROWS):
        ints = column.slice(start, _WINDOW_ROWS).cast(cast_to)
        if unresolved:
            rows += len(ints) - ints.null_count
        elif tzinfo is not None:
            rows += _zoned_failures(ints, tzinfo, arrow_type.unit, low, high)
        else:
            rows += _count_true(_outside(ints, low, high))
    return rows if rows or unresolved else None


def _check_cells(data: pa.Table | pa.RecordBatch, table: str) -> None:
    """Rule 5: refuse the first plain date or timestamp column, in schema order, with a cell that
    no route can hold. A dictionary column is not judged here (rule 3)."""
    meta = None
    for i, field in enumerate(data.schema):
        if not is_date_leaf(field.type):
            continue
        floors = False
        if pa.types.is_date64(field.type):
            meta = meta or parse_source_meta(present_fields_meta(data.schema))
            floors = not isinstance(meta, MalformedMeta) and asks_arrow_date64(field, meta)
        count = _unholdable_rows(data.column(i), field, floors=floors)
        if count is not None:
            # No handler is open at the raise, so the error carries no cause or context.
            raise SourceDateUnrepresentableError(table=table, column=field.name, count=count)


def check_source_dates(data: _Batch, *, table: str, date_read: Collection[str]) -> _Batch:
    """Judge one table or record batch by rules 1 to 5 and return it unchanged.

    A refusal of type, encoding or metadata raises `SourceDateTypeUnsupportedError` naming the
    table, the column and the kind. A `date64` a strategy reads must hold whole days (kind
    `date64_time_of_day`). A plain date or timestamp cell outside what pandas and Python can hold
    raises `SourceDateUnrepresentableError` with the row count on the object, never in the text."""
    check_source_schema(data.schema, table=table, date_read=date_read)
    for i, field in enumerate(data.schema):
        if field.name in date_read and pa.types.is_date64(field.type):
            if _has_time_of_day(data.column(i)):
                _refuse(table, field.name, "date64_time_of_day")
    _check_cells(data, table)
    return data


__all__ = ["bind_date_read", "check_source_dates", "check_source_schema", "date_scan_fields"]
