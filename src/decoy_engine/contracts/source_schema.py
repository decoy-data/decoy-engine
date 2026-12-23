"""The schema of in-memory source data, from its physical types and the config's declarations.

Nothing here holds a cell, so no cell can pick a type: an untyped (Arrow `null`) column is typed
by a declaration or reported as unresolved. Pattern source: the caller states column types at the
read boundary, as with `pyarrow.csv.ConvertOptions(column_types=)`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pyarrow as pa

from decoy_engine._execution_error import name_text
from decoy_engine.contracts.declared_casting import CONTRACT_FIELDS, build_contract
from decoy_engine.contracts.declared_dtype import declared_arrow_type

_Kind = Literal["undeclared", "inexact_dtype", "nested"]


@dataclass(frozen=True)
class UnresolvedColumn:
    position: int  # 1-based, in the physical schema
    count: int  # fields in the physical schema
    kind: _Kind
    column: str | None  # the config entry's name; None when no entry matched


@dataclass(frozen=True)
class SourceSchemaResolution:
    schema: pa.Schema | None  # None when anything is unresolved
    unresolved: tuple[UnresolvedColumn, ...]


def resolve_source_schema(
    columns: Sequence[Mapping[str, Any]], physical: pa.Schema
) -> SourceSchemaResolution:
    """Type every `null` field of `physical` from the table's `columns` config entries.

    Reports every unresolved column at once and raises nothing for them. Invalid F06 fields on
    an entry that needs them raise `DeclaredCastContractError`. The `repr` of a resolved result
    prints the schema, whose field names include headers the config does not know: do not log it.
    """
    entries = {entry.get("name"): entry for entry in columns}
    schema = physical
    unresolved: list[UnresolvedColumn] = []
    for index, field in enumerate(physical):
        untyped = pa.types.is_null(field.type)
        if not untyped and not _holds_null(field.type):
            continue
        entry = entries.get(field.name)
        kind: _Kind = "nested"
        if untyped:
            resolved = None if entry is None else _declared_type(entry)
            if resolved is not None:
                schema = schema.set(index, field.with_type(resolved))
                continue
            unset = entry is None or entry.get("dtype") is None
            kind = "undeclared" if unset else "inexact_dtype"
        column = None if entry is None else field.name
        unresolved.append(UnresolvedColumn(index + 1, len(physical), kind, column))
    if unresolved:
        return SourceSchemaResolution(None, tuple(unresolved))
    return SourceSchemaResolution(_without_pandas_key(schema), ())


def unresolved_text(table: str, item: UnresolvedColumn) -> str:
    """The one wording for an unresolved column."""
    source = f"source {name_text(table)} column"
    if item.column is None:
        where = f"{source} {item.position} of {item.count}"
        if item.kind == "nested":
            return (
                f"{where} has an untyped nested field and no columns entry; cast it to a "
                "typed list, struct or dictionary before the call"
            )
        return (
            f"{where} has no type in the data and no columns entry; add a columns entry "
            "with dtype, or give the column a typed dtype before the call"
        )
    lead = f"{source} {name_text(item.column)}"
    if item.kind == "nested":
        return (
            f"{lead} has an untyped nested field; cast it to a typed list, struct or "
            "dictionary before the call"
        )
    if item.kind == "inexact_dtype":
        return (
            f"{lead} declares a dtype that names no exact Arrow type; use string, large_string, "
            "bool, an integer width, date32, timestamp[unit] or decimal128(p, s)"
        )
    return (
        f"{lead} has no type in the data and none in the config; add dtype to the column, "
        "or give the column a typed dtype before the call"
    )


def typed_source_table(data: pa.Table, resolved: pa.Schema) -> pa.Table:
    """`data` under its resolved schema: only `null` columns are cast, which reads no value."""
    if data.schema.equals(resolved, check_metadata=True):
        return data
    if data.schema.names != resolved.names or any(
        not pa.types.is_null(source.type) and source.type != target.type
        for source, target in zip(data.schema, resolved, strict=True)
    ):
        raise ValueError("the resolved schema does not describe this table")
    if not data.num_columns:  # only batches keep the row count of a table with no columns
        batches = [batch.replace_schema_metadata(resolved.metadata) for batch in data.to_batches()]
        return pa.Table.from_batches(batches, schema=resolved)
    columns = [
        column.cast(target.type) if pa.types.is_null(column.type) else column
        for column, target in zip(data.columns, resolved, strict=True)
    ]
    return pa.Table.from_arrays(columns, schema=resolved)


def _without_pandas_key(schema: pa.Schema) -> pa.Schema:
    """A frame's dtype record is stale once the schema is resolved, and engine readers trust it."""
    metadata = dict(schema.metadata or {})
    if metadata.pop(b"pandas", None) is None:
        return schema
    return schema.with_metadata(metadata) if metadata else schema.remove_metadata()


def _holds_null(dtype: pa.DataType) -> bool:
    """Whether an Arrow `null` sits anywhere inside `dtype`."""
    if pa.types.is_dictionary(dtype):
        children = [dtype.value_type]
    else:
        children = [dtype.field(i).type for i in range(dtype.num_fields)]
    return any(pa.types.is_null(child) or _holds_null(child) for child in children)


def _declared_type(entry: Mapping[str, Any]) -> pa.DataType | None:
    """The raw type a `columns` entry declares, or None when it declares no exact one."""
    contract = {key: entry[key] for key in CONTRACT_FIELDS if entry.get(key) is not None}
    if contract:
        # Under a cast contract `dtype` names the type after parsing, so it is not the raw type.
        return pa.binary() if build_contract(contract).binary_input else pa.string()
    dtype = entry.get("dtype")
    return declared_arrow_type(dtype) if isinstance(dtype, str) else None
