"""Arrow-table front end for per-table transforms: `apply_table_transforms`.

`_transforms` holds the pandas ops. This module wraps them so a table's source
columns keep their exact Arrow values and types:

1. Convert the table the way the no-transform masking path does (pandas-metadata
   aware), except every null-bearing integer data column is read through the
   exact nullable dtypes (`to_pandas_fk_safe`), so no integer is rounded through
   float64. A stored pandas index stays out of the columns and is replaced by a
   fresh `RangeIndex`: the labels are the source row ordinals.
2. Run the ops with the ordinals carried as the index. pandas decides which rows
   survive, in what order, and computes derived columns. It never supplies the
   values of a source column.
3. Rebuild the output: a source column is `take(<original column>, <ordinals>)`
   under its original field (type, nullability, field metadata); a derived column
   is converted from pandas with an inferred type.
4. Keep the source's non-pandas schema metadata and attach fresh `pandas`
   metadata describing the final columns with the dtypes they had in the
   transform frame, so the adapter's metadata-aware conversion rebuilds them.

Filter predicates, sort keys and dedupe keys are evaluated on the pandas view, so
pandas semantics apply to those decisions (NaN and null both count as missing in
a predicate; dedupe treats them as equal). The emitted values are exact.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine.config import (
    SOURCE_ORIGIN,
    DeriveOp,
    DropColumnOp,
    TableConfig,
    TransformOp,
    final_bindings,
    generate_columns_of,
    typed_source_columns,
)
from decoy_engine.contracts.value_kind import compared_family_of_type
from decoy_engine.declared_casting import DeclaredCastRun
from decoy_engine.execution import _transforms
from decoy_engine.execution._fk_keys import to_pandas_fk_safe
from decoy_engine.execution._transforms_gate import find_table_config
from decoy_engine.expressions import copied_column
from decoy_engine.fileaccess import FileAccess, entry_point
from decoy_engine.internal.arrow_widening import null_bearing_int_fields
from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
from decoy_engine.plan.checks.derive_targets import check_derived_targets
from decoy_engine.profile._readers import LazySource
from decoy_engine.providers_v2 import ProviderRegistry
from decoy_engine.safe_output import attach_output_metadata

__all__ = [
    "apply_resident_table",
    "apply_table_transforms",
    "null_bearing_int_columns",
    "prepare_table_ops",
    "run_table_ops",
    "to_transform_frame",
    "transform_resolved_source",
]


@_transforms.transform_boundary("null_bearing_int_columns")
def null_bearing_int_columns(table: pa.Table) -> list[str]:
    """Integer columns with nulls that the transform frame maps to a nullable pandas dtype.

    The one conversion decision: `to_transform_frame` applies it and the resident-fit bound
    prices it, so the two cannot drift. A stored index field is left alone.
    """
    return null_bearing_int_fields(table)


@_transforms.transform_boundary("to_transform_frame")
def to_transform_frame(table: pa.Table, *, nullable: Collection[str] = ()) -> pd.DataFrame:
    """The pandas frame the ops run on, indexed by source row ordinal. An integer column in
    `nullable` gets its nullable type also when it has no blank."""
    frame = to_pandas_fk_safe(table, nullable)
    frame.index = pd.RangeIndex(table.num_rows)
    return frame


def _copied_types(
    types: Mapping[str, pa.DataType], ops: Sequence[TransformOp]
) -> dict[str, pa.DataType]:
    """The Arrow type of each `derive` that copies a column as it is. The values alone do not say
    it when they are all blank, or when no row is left."""
    held = dict(types)
    copies: dict[str, pa.DataType] = {}
    for op in ops:
        if isinstance(op, DropColumnOp):
            for column in op.columns:
                held.pop(column, None)
        elif isinstance(op, DeriveOp):
            copied = held.get(copied_column(op) or "")
            held.pop(op.column, None)
            copies.pop(op.column, None)
            # A dictionary column says its type itself, also without a value.
            if copied is not None and not pa.types.is_dictionary(copied):
                held[op.column] = copies[op.column] = copied
    return copies


def _families(types: Mapping[str, pa.DataType]) -> dict[str, str | None]:
    return {name: compared_family_of_type(kind) for name, kind in types.items()}


def _source_columns(
    config: Mapping[str, Any], name: str, table: pa.Table, ops: Sequence[TransformOp]
) -> _transforms.SourceColumns:
    """The families of `table`'s columns, and a typed view of each that a transform reads by its
    declared type (`config.typed_source_columns`)."""
    types = {field.name: field.type for field in table.schema}
    entry = find_table_config(config, name) or {}
    typed = typed_source_columns(entry, table.column_names, ops)
    if not typed:
        return _transforms.SourceColumns(types, _families(types))
    # Only this table's contracts: the run has compiled the whole config.
    only = {**config, "tables": [entry], "relationships": [], "targets": {}}
    cast = DeclaredCastRun(compile_declared_casting_contract(only))
    types |= {n: t for n, t in cast.typed_views(name).items() if n in typed}

    def view(column: str) -> Callable[[pd.Index[Any]], pd.Series[Any]]:
        def read(rows: pd.Index[Any]) -> pd.Series[Any]:
            here = pa.array(rows.to_numpy(dtype="int64"), type=pa.int64())
            cells = cast.typed_view(name, column, table.select([column]).take(here))
            # The nullable type also without a blank: the evaluator rounds a large unsigned one.
            frame = to_transform_frame(pa.table({column: cells}), nullable={column})
            return frame[column].set_axis(rows)

        return read

    return _transforms.SourceColumns(types, _families(types), {n: view(n) for n in typed})


def _apply_ops(
    table: pa.Table,
    ops: Sequence[TransformOp],
    source: _transforms.SourceColumns = _transforms.NO_SOURCE,
    *,
    positions: list[pa.Array] | None = None,
) -> pa.Table:
    """The result of the ops. `positions`, if given, receives the row of `table` that each result
    row came from."""
    copies = _copied_types(source.types, ops)
    frame = to_transform_frame(table)
    start_columns = list(frame.columns)
    frame = _transforms.apply_transforms(frame, list(ops), source=source)
    bindings = final_bindings(start_columns, ops)
    if [name for name, _ in bindings] != [str(c) for c in frame.columns]:
        raise _transforms.TransformError(reasons.runtime.TRANSFORM_LINEAGE_MISMATCH)
    ordinals = pa.array(frame.index.to_numpy(dtype="int64"), type=pa.int64())
    arrays: list[pa.Array | pa.ChunkedArray] = []
    fields: list[pa.Field] = []
    for name, origin in bindings:
        if origin == SOURCE_ORIGIN:
            position = table.schema.get_field_index(name)
            arrays.append(pc.take(table.column(position), ordinals))
            fields.append(table.schema.field(position))
        else:
            derived: pa.Array | pa.ChunkedArray | None = None
            try:
                derived = pa.array(frame[name], type=copies.get(name), from_pandas=True)
            except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
                # Arrow's text can describe the rejected value; the coded refusal is raised below,
                # outside the handler, so nothing is chained to it.
                derived = None
            if derived is None:
                raise _transforms.TransformError(
                    reasons.runtime.DERIVE_RESULT_NOT_CONVERTIBLE, column=name
                )
            arrays.append(derived)
            fields.append(pa.field(name, derived.type))
    # The pandas blob is derived from the columns this table really has (`fresh` names the dtypes
    # the transform frame gave them); no other source key, and no source `attributes`, is kept.
    fresh = pa.Schema.from_pandas(frame, preserve_index=False)
    # Only a column read straight from the source table is the source field; a derived one is new.
    carried = [name for name, origin in bindings if origin == SOURCE_ORIGIN]
    schema = attach_output_metadata(pa.schema(fields), fresh.metadata, carried=carried)
    if positions is not None:
        positions.append(ordinals)
    return pa.Table.from_arrays(arrays, schema=schema)


def _transform_ops(config: Mapping[str, Any], table_name: str) -> list[TransformOp]:
    entry = find_table_config(config, table_name)
    if entry is None or generate_columns_of(entry) or not entry.get("transforms"):
        return []
    return list(TableConfig.model_validate(dict(entry)).transforms)


@_transforms.transform_boundary("apply_resident_table")
def apply_resident_table(config: Mapping[str, Any], table_name: str, table: pa.Table) -> pa.Table:
    """Apply the configured transforms to a resident table whose schema the caller
    has already guarded (the preparation step checks it once)."""
    ops = _transform_ops(config, table_name)
    return _apply_ops(table, ops, _source_columns(config, table_name, table, ops))


@_transforms.transform_boundary("apply_table_transforms")
@entry_point
def apply_table_transforms(
    config: Mapping[str, Any],
    table_name: str,
    table: pa.Table,
    *,
    file_access: FileAccess | None = None,
    registry: ProviderRegistry | None = None,
) -> pa.Table:
    """Apply `table_name`'s configured transforms to `table` and return the result.

    `config` is the validated pipeline config dump. `registry` is the provider registry of the job,
    when it is not the default one; it decides which columns a provider writes. The table is returned as the
    same object when it declares no transforms or is generate-kind. Otherwise the
    ops are validated through `TableConfig`, a schema-only guard rejects duplicate
    physical field names (`duplicate_source_field_names`) and structured config
    references to a stored pandas index field (`config_references_stored_index`),
    and the ops run with row-lineage reconstruction, so surviving source columns
    keep their exact Arrow type, nullability, field metadata and values, and
    every null-bearing integer column stays exact.

    Filter, sort and dedupe decisions use pandas semantics (NaN and null both
    count as missing in a predicate; dedupe treats them as equal). Raises
    `TransformError` for an invalid op or expression.
    """
    ops = prepare_table_ops(config, table_name, table.schema, registry=registry)
    if not ops:
        return table
    return run_table_ops(config, table_name, table, ops)


@_transforms.transform_boundary("prepare_table_ops")
def prepare_table_ops(
    config: Mapping[str, Any],
    table_name: str,
    schema: pa.Schema,
    *,
    registry: ProviderRegistry | None = None,
) -> list[TransformOp]:
    """The ops of `table_name`, after every refusal that needs no value: the derived-column rule
    and the source schema. Both entries that run transforms on a caller's data start here."""
    ops = _transform_ops(config, table_name)
    if ops:
        check_derived_targets(config, table=table_name, registry=registry)
        _transforms.check_transform_source_schema(config, table_name, schema)
    return ops


@_transforms.transform_boundary("run_table_ops")
def run_table_ops(
    config: Mapping[str, Any],
    table_name: str,
    table: pa.Table,
    ops: Sequence[TransformOp],
    *,
    positions: list[pa.Array] | None = None,
) -> pa.Table:
    """Run prepared `ops` on `table`. `positions`, if given, receives the row of `table` that
    each result row came from."""
    source = _source_columns(config, table_name, table, ops)
    return _apply_ops(table, ops, source, positions=positions)


@_transforms.transform_boundary("transform_resolved_source")
def transform_resolved_source(
    config: Mapping[str, Any], table_name: str, source: pa.Table | LazySource
) -> pa.Table:
    """Route-side entry: guard first on the schema (a `LazySource` exposes its
    footer schema without reading values), then materialize and apply."""
    ops = _transform_ops(config, table_name)
    if not ops:
        return source.to_table() if isinstance(source, LazySource) else source
    _transforms.check_transform_source_schema(config, table_name, source.schema)
    table = source.to_table() if isinstance(source, LazySource) else source
    return _apply_ops(table, ops, _source_columns(config, table_name, table, ops))
