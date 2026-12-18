"""C5c-ii: schema-aware admission of DETERMINISTIC Faker over bool/int/uint sources.

The native routes key a deterministic Faker column from the SOURCE value, canonicalized by
`generation.pool._canonicalize._canonicalize_source` and run through the compiled (or
reference) `derive_index` kernel. The oracle keys the SAME kernel from the pandas-materialized
value (`PoolSampler._deterministic` -> `derive_pool_indices`, which feeds the kernel a
`pa.Array.from_pandas(series)`). So the two routes agree on a column's draw key iff the
pandas conversion reconstructs the SAME physical value the resident Arrow array holds.

pandas reconstructs dtypes and column identity from the source's schema-level ``b"pandas"``
metadata and each field's metadata: an ``int64`` array tagged ``bool[pyarrow]`` reconstructs
to booleans, an ``Int64``/``Float64`` extension tag to a different logical dtype. A `pa.Field`
alone cannot prove the conversion is identity-preserving. This module is the CLOSED
metadata-shape allowlist that admits only the two shapes where the conversion is provably an
identity on the target physical value (Codex-authored rev-4 plan, docs/plans/
2026-10-09-c5c-ii-deterministic-nonstring-faker.md, section 10). Anything else declines to the
oracle, which keeps its existing behavior for that input.

This is an ADMISSION predicate, not a new public input validator: a parse or shape failure is
a decline, never a raised error.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

import pyarrow as pa

from decoy_engine._canonical import StrictJsonError, strict_json_loads
from decoy_engine._pandas_meta import COLUMN_INDEX_ENTRY, PLAIN_PAIRS
from decoy_engine.execution._operator_registry import (
    DETERMINISTIC_FAKER_SOURCE_TYPES,
    OPERATORS,
    POSITIONAL_FAKER_SOURCE_TYPES,
)
from decoy_engine.execution.native._requirements import keyed_reuse_pick_met
from decoy_engine.execution.native._route_decline_codes import CodedDecline, RouteDeclineCode, coded

# The string-output provider allowlist (the frozen C1 recipe). A deterministic Faker over a
# numeric source draws through the string pool, so the admitted set is bounded to these
# providers, whose output is string by construction; `resolve_admitted_pools` still validates
# the actual pool values (M7). This mirrors the position-keyed variant's allowlist.
_FAKER_PROVIDER_ALLOWLIST = OPERATORS["faker"].provider_allowlist or frozenset()

__all__ = [
    "DETERMINISTIC_FAKER_SOURCE_TYPES",
    "METADATA_NOT_ALLOWLISTED",
    "SCHEMA_NOT_GUARANTEED",
    "C5cIiAdmissionContext",
    "deterministic_faker_decline",
    "faker_provider_allowlisted",
    "faker_source_decline",
    "is_keyed_reuse_faker_column",
    "is_keyed_reuse_faker_entry",
    "metadata_shape_admits",
]


@dataclass(frozen=True)
class C5cIiAdmissionContext:
    """The chunked stream guarantee threaded into `plan_native_route` for C5c-ii.

    Present only when the input was a `_FixedSchemaChunks` producer AND the eager preflight's
    first chunk matched its captured schema metadata-inclusive, so `source_schema` is the schema
    the oracle will convert on every chunk. Absent (`None`) for every other caller, which cannot
    obtain C5c-ii admission."""

    source_schema: pa.Schema


def is_keyed_reuse_faker_entry(col_entry: Mapping[str, Any]) -> bool:
    """True for a faker column entry the keyed `reuse` pick may run: the same predicate as the seed
    form (`keyed_reuse_pick_met`), read from the resolved config. `allow_collisions: true` compiles
    to deterministic `reuse`. Mutually exclusive with `is_positional_faker_entry`."""
    collisions = bool(col_entry.get("allow_collisions"))
    return col_entry.get("strategy") == "faker" and keyed_reuse_pick_met(
        deterministic=bool(col_entry.get("deterministic")) or collisions,
        cardinality_mode="reuse" if collisions else (col_entry.get("cardinality_mode") or "reuse"),
        namespace=col_entry.get("namespace"),
    )


def is_keyed_reuse_faker_column(config: Mapping[str, Any], table: str, column: str) -> bool:
    """`is_keyed_reuse_faker_entry` for `column` of `table` in a whole job config."""
    col = _column_entry(config, table, column)
    return col is not None and is_keyed_reuse_faker_entry(col)


def _column_entry(config: Mapping[str, Any], table: str, column: str) -> Mapping[str, Any] | None:
    for table_cfg in config.get("tables") or ():
        if not isinstance(table_cfg, Mapping) or table_cfg.get("name") != table:
            continue
        for col in table_cfg.get("columns") or ():
            if isinstance(col, Mapping) and col.get("name") == column:
                return col
    return None


def faker_provider_allowlisted(config: Mapping[str, Any], table: str, column: str) -> bool:
    """True when `column`'s configured faker provider is in the string-output allowlist."""
    col = _column_entry(config, table, column)
    return col is not None and col.get("provider") in _FAKER_PROVIDER_ALLOWLIST


# The NEW deterministic-Faker source families this slice opens (bool, signed and unsigned
# integers; NOT float or temporal) live in the operator registry as the single source of truth and
# are re-exported here for the admission callers.

# Coded decline reason: the chunked stream carried no producer guarantee, so the schema the
# oracle will actually convert per chunk cannot be proven equal to the admission schema.
SCHEMA_NOT_GUARANTEED = "faker_conversion_schema_not_guaranteed"
# Coded decline reason: the guaranteed schema's metadata shape is outside the closed allowlist.
METADATA_NOT_ALLOWLISTED = "faker_conversion_metadata_not_allowlisted"

# The explicit physical-Arrow-type -> (pandas_type, numpy_type) table (section 10), held by the
# descriptor registry (`_pandas_meta`) that the output sanitizer also reads. A physical field
# whose type is absent here makes the whole pandas-metadata shape ineligible: an unlisted
# companion type (timestamp, decimal, ...) is not proven convertible, so the shape declines.
# The float and string rows permit ORDINARY COMPANION columns; they do not expand the Faker
# target domain (the caller gates the target type separately via DETERMINISTIC_FAKER_SOURCE_TYPES).
_PANDAS_TYPE_TABLE: Final = PLAIN_PAIRS

_REQUIRED_PANDAS_KEYS: Final = frozenset(
    {"index_columns", "column_indexes", "columns", "creator", "pandas_version"}
)
_REQUIRED_COLUMN_KEYS: Final = frozenset(
    {"name", "field_name", "pandas_type", "numpy_type", "metadata"}
)
_COLUMN_INDEX_SHAPE: Final = COLUMN_INDEX_ENTRY


def _strict_json_object(raw: bytes) -> dict[str, Any] | None:
    """Parse ``raw`` as a UTF-8 JSON OBJECT with the standard parser, rejecting duplicate
    object keys, malformed JSON, non-UTF-8 bytes and nonstandard numeric constants
    (NaN/Infinity). Returns the object, or ``None`` on any failure or a non-object top level."""

    try:
        decoded = strict_json_loads(raw, max_int_digits=None)
    except StrictJsonError:
        return None
    return decoded if isinstance(decoded, dict) else None


def _field_has_metadata(field: pa.Field) -> bool:
    meta = field.metadata
    return meta is not None and len(meta) > 0


def _is_extension(field: pa.Field) -> bool:
    return isinstance(field.type, pa.ExtensionType)


def _physical_type_entry_ok(field: pa.Field, entry: dict[str, Any]) -> bool:
    """One ``columns`` entry matches its physical field: exact key set, name/field_name equal
    to the physical name, ``metadata == null``, and BOTH ``pandas_type`` AND ``numpy_type``
    equal the physical-type table's pair. Checking ``pandas_type`` alone is insufficient: a
    physical int64 tagged ``numpy_type: bool[pyarrow]`` must decline (section 10)."""
    if set(entry) != _REQUIRED_COLUMN_KEYS:
        return False
    name, field_name = entry["name"], entry["field_name"]
    if not isinstance(name, str) or not isinstance(field_name, str):
        return False
    if name != field.name or field_name != field.name:
        return False
    if entry["metadata"] is not None:
        return False
    pair = _PANDAS_TYPE_TABLE.get(field.type)
    if pair is None:
        return False
    return (entry["pandas_type"], entry["numpy_type"]) == pair


def _index_layout_ok(obj: dict[str, Any], *, num_fields: int) -> bool:
    """The decoded pandas object's index layout is one of the two accepted shapes: an empty
    index, or a single default RangeIndex with the UTF-8 column-index entry (section 10).
    ``attributes`` may be absent or exactly ``{}``; no other keys qualify."""
    keys = set(obj)
    if not (_REQUIRED_PANDAS_KEYS <= keys <= _REQUIRED_PANDAS_KEYS | {"attributes"}):
        return False
    if "attributes" in obj and obj["attributes"] != {}:
        return False
    creator = obj["creator"]
    if not (
        isinstance(creator, dict)
        and set(creator) == {"library", "version"}
        and creator["library"] == "pyarrow"
        and isinstance(creator["version"], str)
        and creator["version"]
    ):
        return False
    if not (isinstance(obj["pandas_version"], str) and obj["pandas_version"]):
        return False
    index_columns, column_indexes = obj["index_columns"], obj["column_indexes"]
    if index_columns == [] and column_indexes == []:
        return True
    if not (isinstance(index_columns, list) and len(index_columns) == 1):
        return False
    entry = index_columns[0]
    if not isinstance(entry, dict) or set(entry) != {"kind", "name", "start", "stop", "step"}:
        return False
    stop = entry["stop"]
    if not (
        entry["kind"] == "range"
        and entry["name"] is None
        and entry["start"] == 0
        and entry["step"] == 1
        # bool is an int subclass in Python/JSON; a boolean ``stop`` is not a valid length.
        and isinstance(stop, int)
        and not isinstance(stop, bool)
        and stop >= 0
    ):
        return False
    return column_indexes == [_COLUMN_INDEX_SHAPE]


def metadata_shape_admits(
    schema: pa.Schema,
    *,
    column: str,
    ordinal: int,
    target_types: frozenset[pa.DataType] = DETERMINISTIC_FAKER_SOURCE_TYPES,
    companion_types: frozenset[pa.DataType] | None = None,
) -> bool:
    """True iff ``schema`` matches the closed metadata-shape allowlist for the target
    ``column`` at position ``ordinal`` (section 10). ``target_types`` is the physical family the
    target must belong to: the Faker set by default, the numeric bucket set for bucketize and
    top_code. ``companion_types``, when given, is an allowlist for every OTHER field's Arrow
    type: any field outside it declines in both shapes, so a built-in extension type (json,
    uuid) cannot pass as an ordinary companion. None keeps the Faker behaviour. Two shapes
    admit; everything else declines.

    Shape 1 -- metadata absent: schema metadata empty, every field's metadata empty, no field
    an Arrow extension type. The target is a plain bool/int/uint field.

    Shape 2 -- plain pandas metadata with an identity column mapping: schema metadata is exactly
    ``{b"pandas": <json>}``, all field metadata empty, no field an extension type, and the
    decoded pandas object has the required key set, a pyarrow ``creator``, one ``columns`` entry
    per physical field (in order, name == field_name == physical name, ``metadata: null``) whose
    ``pandas_type`` AND ``numpy_type`` match the physical-type table, and an accepted index
    layout.

    An unrecognized shape is NOT repaired, stripped, or interpreted optimistically.
    """
    names = schema.names
    # Unique names and an exact name/ordinal match for the target.
    if len(names) != len(set(names)):
        return False
    if not (0 <= ordinal < len(names)) or names[ordinal] != column:
        return False
    if any(_is_extension(f) for f in schema):
        return False
    if any(_field_has_metadata(f) for f in schema):
        return False
    if companion_types is not None and any(
        f.type not in companion_types for i, f in enumerate(schema) if i != ordinal
    ):
        return False

    schema_meta = schema.metadata
    if schema_meta is None or len(schema_meta) == 0:
        # Shape 1: the target must be a plain admitted physical type.
        return schema.field(ordinal).type in target_types

    # Shape 2: exactly the b"pandas" key, nothing else.
    if set(schema_meta) != {b"pandas"}:
        return False
    obj = _strict_json_object(schema_meta[b"pandas"])
    if obj is None:
        return False
    if not _index_layout_ok(obj, num_fields=len(names)):
        return False
    columns = obj["columns"]
    if not isinstance(columns, list) or len(columns) != len(names):
        return False
    for field, entry in zip(schema, columns, strict=True):
        if not isinstance(entry, dict) or not _physical_type_entry_ok(field, entry):
            return False
    # The target itself must be an admitted physical family (the table also lists float/string
    # for companions, so the per-entry check above does not by itself bound the target).
    return schema.field(ordinal).type in target_types


def faker_source_decline(
    source_type: pa.DataType,
    variant: Literal["pooled", "deterministic", "positional"],
    *,
    provider_allowlisted: bool = True,
) -> RouteDeclineCode | None:
    """The one decision on whether a faker column's source type is native, in both lanes.

    A string source always passes. A deterministic faker over another type also needs an
    allowlisted provider, because its pool must be string-output; a position-keyed one reads
    only the null mask, so the provider does not matter here. Source type is judged before the
    provider so a non-string source is named for what it is."""
    if pa.types.is_string(source_type) or pa.types.is_large_string(source_type):
        return None
    if variant == "pooled":
        admitted = False
    elif variant == "positional":
        admitted = source_type in POSITIONAL_FAKER_SOURCE_TYPES
    else:
        admitted = source_type in DETERMINISTIC_FAKER_SOURCE_TYPES and provider_allowlisted
    return None if admitted else RouteDeclineCode.FAKER_SOURCE_NOT_STRING


def deterministic_faker_decline(
    column: str,
    *,
    table: str,
    source_type: pa.DataType,
    admission: C5cIiAdmissionContext | None,
    provider_allowlisted: bool,
) -> CodedDecline | None:
    """Decide C5c-ii native admission for one effective-deterministic Faker column over a
    non-string source. Returns `None` to admit, else the coded decline (legacy reason + record).

    The caller has already established the column is an effective-deterministic Faker whose
    first-chunk source type is not string, that this node samples the original column (stock
    adapter, scalar Faker writer, no earlier writer) and that `source_type` is the first chunk's
    physical type. This gate adds the two conditions that prove the oracle's pandas conversion is
    an identity on the source value: a chunked stream guarantee, and the closed metadata-shape
    allowlist over the guaranteed schema. The string-output provider / pool check is the shared
    `resolve_admitted_pools` validator, not repeated here."""
    if (
        faker_source_decline(
            source_type, "deterministic", provider_allowlisted=provider_allowlisted
        )
        is not None
    ):
        # float / temporal / decimal / ... and any non-allowlisted (non-string-output) provider
        # keep the existing non-string decline reason, so they run the oracle unchanged.
        return coded(
            f"faker_source_type_not_string:{column}:{source_type}",
            RouteDeclineCode.FAKER_SOURCE_NOT_STRING,
            table,
            column,
        )
    if admission is None:
        return coded(
            f"{SCHEMA_NOT_GUARANTEED}:{column}",
            RouteDeclineCode.FAKER_SCHEMA_NOT_GUARANTEED,
            table,
            column,
        )
    schema = admission.source_schema
    names = schema.names
    if (
        column not in names
        or names.count(column) != 1
        or not metadata_shape_admits(schema, column=column, ordinal=names.index(column))
    ):
        return coded(
            f"{METADATA_NOT_ALLOWLISTED}:{column}",
            RouteDeclineCode.FAKER_METADATA_NOT_ALLOWLISTED,
            table,
            column,
        )
    return None
