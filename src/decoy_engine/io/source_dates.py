"""The checked source read, schema half (DATE-RANGE-SENTINEL S5a, section 4.4b).

`check_source_dates` is the one place the source date domain is judged. This slice holds rules 1
to 4: the type gate, the strategy input restrictions (dictionary, pandas metadata) and the
calendar day of a `date64`. The cell domain (rule 5) comes later, and no route calls this yet.

`date_read` is the set of physical field names a date strategy reads in the table. A field outside
it keeps main's conversion, so only rule 1 applies to it. The check returns its input object on
every admitted input and never converts to pandas. The text of every refusal names the table and
the column and holds no value.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, NoReturn, TypeVar

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine._arrow_types import (
    is_admitted_date_shape,
    is_date_dictionary,
    is_date_leaf,
    is_unclassified,
    type_kind,
    type_nodes,
)
from decoy_engine._pandas_meta import MalformedMeta, parse_source_meta, present_fields_meta
from decoy_engine.io._descriptor_channels import descriptor_verdict
from decoy_engine.io.bounded_reader import SourceDateTypeUnsupportedError

_pc: Any = pc  # pc.* funcs are generated at import; the stubs miss them.
_Batch = TypeVar("_Batch", pa.Table, pa.RecordBatch)

_MS_PER_DAY = 86_400_000
_WINDOW_ROWS = 65_536  # rows scanned at once, so scratch stays small on a long column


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


def check_source_dates(data: _Batch, *, table: str, date_read: Collection[str]) -> _Batch:
    """Judge one table or record batch by rules 1 to 4 and return it unchanged.

    A refusal raises `SourceDateTypeUnsupportedError` naming the table, the column and the kind.
    A `date64` a strategy reads must hold whole days (kind `date64_time_of_day`)."""
    check_source_schema(data.schema, table=table, date_read=date_read)
    for i, field in enumerate(data.schema):
        if field.name in date_read and pa.types.is_date64(field.type):
            if _has_time_of_day(data.column(i)):
                _refuse(table, field.name, "date64_time_of_day")
    return data


__all__ = ["bind_date_read", "check_source_dates", "check_source_schema", "date_scan_fields"]
