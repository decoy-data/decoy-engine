"""Pandas-metadata prep of a source Arrow table before `to_pandas`, split out of `pandas_compat` to hold its module-size budget."""

from __future__ import annotations

import json
from typing import Any

import pyarrow as pa

from decoy_engine._pandas_meta import COLUMN_INDEX_ENTRY, decode_pandas_blob, present_fields_meta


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


def _plain_level() -> dict[str, Any]:
    """One `column_indexes` entry for an unnamed string label level, from the descriptor owner."""
    return {**COLUMN_INDEX_ENTRY, "metadata": dict(COLUMN_INDEX_ENTRY["metadata"])}


def _is_column_entry(entry: object) -> bool:
    """A `columns` member carrying the two type keys pyarrow reads from every entry."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("pandas_type"), str)
        and isinstance(entry.get("numpy_type"), str)
    )


def _drop_pandas_meta(table: pa.Table) -> pa.Table:
    """`table` converted as plain Arrow: the pandas blob is not a usable descriptor."""
    kept = {k: v for k, v in (table.schema.metadata or {}).items() if k != b"pandas"}
    return table.replace_schema_metadata(kept or None)


def _label_free_meta(table: pa.Table) -> pa.Table:
    """`table` whose pandas metadata cannot steer column labels.

    Data columns are renamed by position afterwards, so pandas is given one plain label level and
    each data column's `name` is its field name. Index and dtype descriptors stay. A blob that
    does not decode to the expected shape is dropped, so the table converts as plain Arrow rather
    than crashing inside pyarrow. A table with no columns is left alone: rewriting its metadata
    would rebuild it without its row count."""
    if not isinstance(table, pa.Table) or b"pandas" not in (table.schema.metadata or {}):
        return table
    if table.num_columns == 0:
        return table
    blob = decode_pandas_blob(table.schema)
    columns = blob.get("columns") if isinstance(blob, dict) else None
    index = blob.get("index_columns") if isinstance(blob, dict) else None
    if (
        not isinstance(blob, dict)
        or not isinstance(columns, list)
        or not isinstance(index, list)
        or not all(_is_column_entry(c) for c in columns)
    ):
        return _drop_pandas_meta(table)
    plain = [
        {**c, "name": c["field_name"]}
        if isinstance(c, dict)
        and isinstance(c.get("field_name"), str)
        and c["field_name"] != ""
        and c["field_name"] not in index
        else c
        for c in columns
    ]
    rewritten = {**blob, "columns": plain, "column_indexes": [_plain_level()]}
    return table.replace_schema_metadata(
        {**(table.schema.metadata or {}), b"pandas": json.dumps(rewritten).encode()}
    )
