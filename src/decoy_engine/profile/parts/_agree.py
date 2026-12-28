"""Whether parts are one table: schemas and footer facts in, the set's facts or a refusal out.

Pattern: Spark reads a Parquet folder under one schema and does not merge schemas by default.
This rule is stricter than Spark, `pyarrow.dataset` and DuckDB, which cast later files to the
first: a masked identifier is never retyped because of a file name. Every part is compared with
the first. Key-value and field metadata do not count, except pyarrow's `pandas` block, which
decides the dtypes and index a frame gets; the size of its `RangeIndex` does not count, and the
set states its total row count there, as one file with all the rows would.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine._execution_error import name_repr
from decoy_engine.io.source_refusals import source_refusal
from decoy_engine.profile._readers import FooterFacts
from decoy_engine.reasons import config as codes

if TYPE_CHECKING:
    from collections.abc import Sequence

_PANDAS = b"pandas"


def _pandas_shape(schema: pa.Schema) -> object:
    """The part of the `pandas` block two parts must share: column types and index columns."""
    raw = (schema.metadata or {}).get(_PANDAS)
    if raw is None:
        return None
    try:
        block = json.loads(raw)
        index = [
            {k: v for k, v in entry.items() if k not in ("start", "stop")}
            if isinstance(entry, dict) and entry.get("kind") == "range"
            else entry
            for entry in block["index_columns"]
        ]
        return (block["columns"], block.get("column_indexes"), index)
    except (ValueError, KeyError, TypeError, AttributeError):
        return raw


def _difference(first: pa.Schema, other: pa.Schema) -> str | None:
    """How `other` differs from `first`, or `None`. Type names are left out: a nested type
    spells its field names."""
    if len(other) != len(first):
        return "it has another number of columns"
    if other.names != first.names and sorted(other.names) == sorted(first.names):
        return "its columns are in another order"
    for position, (ours, theirs) in enumerate(zip(first, other, strict=True), start=1):
        if theirs.name != ours.name:
            return f"column {position} has another name"
        column = f"column {name_repr(ours.name)}"
        if theirs.type != ours.type:
            if pa.types.is_null(ours.type) or pa.types.is_null(theirs.type):
                return f"{column} has no type in one of them; write that part with a typed schema"
            return f"{column} has another type"
        if theirs.nullable != ours.nullable:
            return f"{column} differs in whether it can hold nulls"
    if _pandas_shape(other) != _pandas_shape(first):
        return "it has other pandas column types or index columns"
    return None


def _with_total_rows(schema: pa.Schema, first_rows: int, total: int) -> pa.Schema:
    """`schema` with each `RangeIndex` of its `pandas` block spanning `total` rows."""
    metadata = dict(schema.metadata or {})
    if total == first_rows or _PANDAS not in metadata:
        return schema
    try:
        block: Any = json.loads(metadata[_PANDAS])
        ranges = [e for e in block["index_columns"] if isinstance(e, dict) and e["kind"] == "range"]
        for entry in ranges:
            entry["stop"] = entry["start"] + total * entry["step"]
    except (ValueError, KeyError, TypeError):
        return schema
    if not ranges:
        return schema
    metadata[_PANDAS] = json.dumps(block).encode()
    return schema.with_metadata(metadata)


def agree(table: str, parts: Sequence[FooterFacts]) -> FooterFacts:
    """The facts of the parts as one table: sums of rows, null counts and row groups, the
    largest row group, and the first part's schema. A null count one part does not know is
    unknown for the set."""
    first = parts[0]
    for position, part in enumerate(parts[1:], start=2):
        difference = _difference(first.schema, part.schema)
        if difference is not None:
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_SCHEMA_MISMATCH,
                table,
                f"part {position} of {len(parts)} differs from the first part: {difference}",
            )
    nulls: dict[str, int | None] = dict.fromkeys((name for name, _ in first.null_counts), 0)
    for part in parts:
        counts = dict(part.null_counts)
        for name, total in nulls.items():
            count = counts.get(name)
            nulls[name] = None if total is None or count is None else total + count
    rows = sum(part.num_rows for part in parts)
    return FooterFacts(
        num_rows=rows,
        schema=_with_total_rows(first.schema, first.num_rows, rows),
        null_counts=tuple(nulls.items()),
        row_groups=sum(part.row_groups for part in parts),
        max_row_group_rows=max(part.max_row_group_rows for part in parts),
        max_row_group_bytes=max(part.max_row_group_bytes for part in parts),
    )
