"""The shape of every column a shape-reading strategy touches, assembled from every fact we hold.

``build_column_shapes`` is the one function the plan check, ``compile_plan`` and
``run_config_only_checks`` call to get shapes. For each column it takes the first fact that
applies: an F06 declaration, a ``nested`` child, a text source format or a column in
`read_as_text`, the profile's observed shape, the source schema, else ``unknown``. The two text
facts come before the profile so a profile taken before an edit cannot override the config.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine._nested_json import nested_children
from decoy_engine.contracts.column_shape import (
    TEXT_SOURCE_FORMATS,
    ColumnShape,
    ColumnShapes,
    SourceFacts,
    classify_column,
    declared_shape,
    source_format_for,
)
from decoy_engine.contracts.read_as_text import read_as_text_columns, source_descriptor
from decoy_engine.contracts.strategy_requirements import SHAPE_REQUIREMENTS_BY_STRATEGY

if TYPE_CHECKING:
    from decoy_engine.profile._types import Profile

__all__ = [
    "build_column_shapes",
    "shape_reading_columns",
    "source_arrow_type",
    "source_column_shape",
]


def _reads_shape(col: Mapping[str, Any]) -> bool:
    """Whether this column's strategy, or its nested child's, has a shape rule."""
    strategy = col.get("strategy")
    if strategy in SHAPE_REQUIREMENTS_BY_STRATEGY:
        return True
    provider_config = col.get("provider_config")
    if strategy == "nested" and isinstance(provider_config, Mapping):
        return any(
            c.strategy in SHAPE_REQUIREMENTS_BY_STRATEGY for c in nested_children(provider_config)
        )
    return False


def shape_reading_columns(config: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Each ``(table name, column entry)`` under a strategy that has a shape rule, in config order."""
    tables = config.get("tables")
    for table in tables if isinstance(tables, list) else []:
        if not isinstance(table, dict) or not isinstance(table.get("name"), str):
            continue
        for col in table.get("columns") or []:
            if isinstance(col, dict) and isinstance(col.get("name"), str) and _reads_shape(col):
                yield table["name"], col


def _profiled(profile: Profile | None, table: str, column: str) -> ColumnShape:
    if profile is None:
        return ColumnShape.UNKNOWN
    for t in profile.tables:
        if t.name == table:
            for c in t.columns:
                if c.name == column:
                    return c.shape
    return ColumnShape.UNKNOWN


def _read_as_text(config: Mapping[str, Any], table: str, column: str) -> bool:
    return column in read_as_text_columns(source_descriptor(config, table))


def source_arrow_type(
    config: Mapping[str, Any], table: str, column: str, schema: pa.Schema | None
) -> pa.DataType | None:
    """The type a source column is read with, before its declared cast, or None when it is not
    known here. A column in `read_as_text` is text, whatever the file stores, so a caller may give
    the footer of the file as `schema`, or none."""
    if _read_as_text(config, table, column):
        return pa.string()
    # -1 for a name that is not there, or is there twice.
    position = -1 if schema is None else schema.get_field_index(column)
    return None if schema is None or position < 0 else schema.field(position).type


def source_column_shape(
    config: Mapping[str, Any],
    table: str,
    column: str,
    entry: Mapping[str, Any] | None,
    *,
    profile: Profile | None = None,
    sources: SourceFacts,
) -> ColumnShape:
    """The shape of one source column, after its declared cast. ``entry`` is its config entry, or
    None when the config lists no such column."""
    if entry is not None and entry.get("logical_type") is not None:
        return declared_shape(
            logical_type=entry["logical_type"], parse_format=entry.get("parse_format")
        )
    fmt = source_format_for(config.get("sources"), table, resident=sources.resident)
    if fmt in TEXT_SOURCE_FORMATS or _read_as_text(config, table, column):
        return ColumnShape.TEXT
    # A resident table's own schema outranks the profile, which may have read a
    # descriptor file for the same table; any other table is read profile first.
    observed = _profiled(profile, table, column)
    read = source_arrow_type(config, table, column, sources.schemas.get(table))
    from_schema = classify_column(source_format=fmt, arrow_type=read)
    first, second = (
        (from_schema, observed) if table in sources.resident else (observed, from_schema)
    )
    return second if first is ColumnShape.UNKNOWN else first


def build_column_shapes(
    config: Mapping[str, Any],
    *,
    profile: Profile | None = None,
    sources: SourceFacts,
) -> ColumnShapes:
    """``(table, column) -> shape`` for every column under a shape-reading strategy.

    ``sources`` names the tables the caller supplied in memory: those are shaped by their own
    schema, never by a config descriptor's file format."""
    out: dict[tuple[str, str], ColumnShape] = {}
    for table, col in shape_reading_columns(config):
        name = col["name"]
        if col.get("logical_type") is None and col.get("strategy") == "nested":
            shape = ColumnShape.TEXT
        else:
            shape = source_column_shape(config, table, name, col, profile=profile, sources=sources)
        out[(table, name)] = shape
    return dict(sorted(out.items()))
