"""Prep of a source Arrow table before `to_pandas` (pandas metadata, dictionary indices), split out of `pandas_compat` to hold its module-size budget."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine._pandas_meta import COLUMN_INDEX_ENTRY, decode_pandas_blob, present_fields_meta
from decoy_engine.internal.arrow_widening import plain_views

Mapper = Callable[[pa.DataType], pd.api.extensions.ExtensionDtype | None]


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


def descriptors_usable(blob: dict[str, Any]) -> bool:
    """True when every `columns` entry, index descriptors included, carries the two type keys
    pyarrow reads, and `columns` and `index_columns` are lists. The one shape rule of the read."""
    columns, index = blob.get("columns"), blob.get("index_columns")
    return (
        isinstance(columns, list)
        and isinstance(index, list)
        and all(_is_column_entry(c) for c in columns)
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
    if not isinstance(blob, dict) or not descriptors_usable(blob):
        return _drop_pandas_meta(table)
    columns, index = blob["columns"], blob["index_columns"]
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


def _has_uint64_index(arrow_type: pa.DataType) -> bool:
    return pa.types.is_dictionary(arrow_type) and arrow_type.index_type == pa.uint64()


def _signed_index_array(array: pa.Array) -> pa.Array:
    """`array` with its uint64 dictionary index recast to int64."""
    # A safe cast: an index of 2**63 or more raises `ArrowInvalid`, never wraps to a missing code.
    return pa.DictionaryArray.from_arrays(
        array.indices.cast(pa.int64()), array.dictionary, ordered=array.type.ordered
    )


def _needs_recast(arrow_type: pa.DataType, types_mapper: Mapper | None) -> bool:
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


def signed_dictionary_indices(
    data: pa.Table | pa.Array | pa.ChunkedArray, types_mapper: Mapper | None = None
) -> pa.Table | pa.Array | pa.ChunkedArray:
    """`data` with each top-level uint64 dictionary index recast to int64.

    pandas keeps no Arrow index type in a categorical, so the result is the same on every pyarrow.
    pyarrow before 26 refuses unsigned 64-bit indices in its categorical writer and 26 converts
    them; one signed index gives both stacks the same path. A column whose `types_mapper` claim is
    a `pd.ArrowDtype` for the source type is left as it is; any other claim raises `TypeError`.
    Values and nulls are untouched, and a dictionary nested in a list or struct already converts on
    both, so there is no recursion. Data with no such column is returned as is. Call this inside the
    handler that wraps `to_pandas`, so a failed cast is classified like any conversion failure.
    Every list view is rebuilt as a list first (`plain_views`): pyarrow 24 reads a sliced one wrong."""
    data = plain_views(data)
    if isinstance(data, pa.Table):
        for position, field in enumerate(data.schema):
            if _needs_recast(field.type, types_mapper):
                column = signed_dictionary_indices(data.column(position))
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
