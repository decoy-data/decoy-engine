"""The schema of in-memory source data, from its physical types and the config's declarations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine.contracts.declared_casting import CONTRACT_FIELDS, build_contract
from decoy_engine.contracts.declared_dtype import declared_arrow_type


@dataclass(frozen=True)
class SourceSchemaResolution:
    schema: pa.Schema | None
    unresolved: tuple[()]


def resolve_source_schema(
    columns: Sequence[Mapping[str, Any]], physical: pa.Schema
) -> SourceSchemaResolution:
    entries = {entry.get("name"): entry for entry in columns}
    schema = physical
    for index, field in enumerate(physical):
        entry = entries.get(field.name)
        if pa.types.is_null(field.type) and entry is not None:
            resolved = _declared_type(entry)
            if resolved is not None:
                schema = schema.set(index, field.with_type(resolved))
    return SourceSchemaResolution(schema, ())


def _declared_type(entry: Mapping[str, Any]) -> pa.DataType | None:
    dtype = entry.get("dtype")
    exact = declared_arrow_type(dtype) if isinstance(dtype, str) else None
    if exact is not None:
        return exact
    contract = {key: entry[key] for key in CONTRACT_FIELDS if entry.get(key) is not None}
    if not contract:
        return None
    return pa.binary() if build_contract(contract).binary_input else pa.string()
