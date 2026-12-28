"""Refuse a relationship whose two key columns can never hold an equal key.

Decoy matches a child key with its parent key by value, and the text `7` is not the number 7. When
one file holds an ID as text and the other as a number, no row matches: under `preserve` and
`warn` every child then keeps its real ID. So the two types are compared before anything is
masked, column by column, also for a composite key.

`keys_can_match` is the one judge of two types, and it asks the join's own equality. The types are
those the run reads: after `read_as_text`, the declared casts and the table transforms. A type
that nothing tells before the run (a file that `validate` cannot open, a generated parent, a
column that a transform derives) is not judged by the plan. `refuse_unmatchable_keys` judges it at
the run, from the real tables, before the masking of the child. An empty type matches everything.

An error names the column to edit in ``path``, the other end in ``reference``, and no value.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.column_shape import ColumnShape, declared_shape
from decoy_engine.contracts.value_kind import NUMBER, STRING, family, kind_of_arrow_type
from decoy_engine.internal.key_domain import keys_can_match
from decoy_engine.plan._checks_when import source_column_types
from decoy_engine.plan._errors import PlanCompileError, refusal_error

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts
    from decoy_engine.profile._types import Profile
    from decoy_engine.relationships._graph import RelationshipEdge

__all__ = [
    "add_judged_schema",
    "check_relationship_key_types",
    "namespace_type_warnings",
    "refuse_unmatchable_keys",
]

# An Arrow type of each shape a declaration can give, for the one judge of two types.
_TYPE_OF_SHAPE: dict[ColumnShape, pa.DataType] = {
    ColumnShape.TEXT: pa.string(),
    ColumnShape.INTEGER: pa.int64(),
    ColumnShape.FLOAT: pa.float64(),
    ColumnShape.DECIMAL: pa.decimal128(38, 2),
    ColumnShape.DECIMAL_WIDE: pa.decimal128(38, 2),
    ColumnShape.BOOLEAN: pa.bool_(),
    ColumnShape.DATE: pa.date32(),
    ColumnShape.TIMESTAMP_NAIVE: pa.timestamp("us"),
    ColumnShape.TIMESTAMP_TZ: pa.timestamp("us", tz="UTC"),
}
_READ_AS_TEXT = SafeText.const(
    "This key column holds whole numbers and the other end of its relationship holds text, so no "
    "key can match. Add the column to read_as_text of its Parquet source."
)
_DECLARED_NUMBER = SafeText.const(
    "This key column is declared as a number with logical_type and the other end of its "
    "relationship holds text, so no key can match. Remove logical_type here, or declare the other "
    "end the same way."
)
_LAYOUT_NUMBER = SafeText.const(
    "The fixed-width layout reads this key column as a number and the other end of its "
    "relationship holds text, so no key can match. Declare the column as a string in the layout."
)
_HANDED_OVER = SafeText.const(
    "This key column holds numbers in the table that was handed over and the other end of its "
    "relationship holds text, so no key can match. Hand the column over as text."
)
_GENERATED = SafeText.const(
    "This generated key column holds numbers and the other end of its relationship holds text, so "
    "no key can match. Generate text, for example a sequence with a prefix, or read the other end "
    "as a number."
)


class _End(NamedTuple):
    table: str
    column: str


# The type of one key column, or None where nothing tells it.
_TypeOf = Callable[[str, str], "pa.DataType | None"]


def _pairs(config: Mapping[str, Any]) -> Iterator[tuple[_End, _End]]:
    """(parent column, child column) of each relationship, in config order. A raw config that the
    schema or the length check refuses gives nothing here."""
    for relationship in config.get("relationships") or ():
        parent = relationship.get("parent") if isinstance(relationship, Mapping) else None
        if not isinstance(parent, Mapping):
            continue
        for child in relationship.get("children") or ():
            if not isinstance(child, Mapping):
                continue
            names = parent.get("columns") or (), child.get("columns") or ()
            for above, below in zip(*names, strict=False):
                yield _End(parent.get("table", ""), above), _End(child.get("table", ""), below)


def _entry(config: Mapping[str, Any], end: _End) -> Mapping[str, Any]:
    for table in config.get("tables") or ():
        if isinstance(table, Mapping) and table.get("name") == end.table:
            for column in table.get("columns") or ():
                if isinstance(column, Mapping) and column.get("name") == end.column:
                    return column
    return {}


def _repair(config: Mapping[str, Any], end: _End, held: pa.DataType, generated: bool) -> Any:
    """The text for a number `end` whose other end is text: the edit that works for its source.
    None is the summary of the code, for a number that no setting reads as text."""
    if generated:
        return _GENERATED
    if not config:
        return None
    if _entry(config, end).get("logical_type") is not None:
        return _DECLARED_NUMBER
    source = (config.get("sources") or {}).get(end.table)
    source_format = source.get("format") if isinstance(source, Mapping) else None
    if source_format == "fixed_width":
        return _LAYOUT_NUMBER
    if source_format != "parquet":
        return _HANDED_OVER
    whole = pa.types.is_integer(held) or (pa.types.is_decimal(held) and held.scale == 0)
    return _READ_AS_TEXT if whole else None


def _refuse_pair(
    parent: _End,
    child: _End,
    type_of: _TypeOf,
    *,
    config: Mapping[str, Any],
    generated: Collection[str] = (),
) -> None:
    above, below = type_of(*parent), type_of(*child)
    if above is None or below is None or keys_can_match(above, below) is not False:
        return
    families = [family(kind_of_arrow_type(t)) for t in (above, below)]
    edit, held, other, text = child, below, parent, None
    if sorted(families) == sorted([NUMBER, STRING]):
        if families[0] == NUMBER:
            edit, held, other = parent, above, child
        text = _repair(config, edit, held, edit.table in generated)
    raise _error(edit, other, text)


def _error(edit: _End, other: _End, text: object) -> PlanCompileError:
    at_column = config_root_position("tables", Name(edit.table), "columns", Name(edit.column))
    return refusal_error(
        reasons.plan.RELATIONSHIP_KEY_TYPES_DIFFER,
        config_refusal(at_column, Problem.MISMATCH),
        text=text,
        reference=other.column,
    )


def check_relationship_key_types(
    config: Mapping[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> None:
    """Refuse, from what the plan knows, the first pair of key columns that can never match.

    With a ``profile`` (a compile), a table that is in neither it nor ``sources`` is not judged: a
    per-table entry knows only the table it masks."""
    pairs = list(_pairs(config))
    if not pairs:
        return
    type_of = _planned_types(config, profile, sources)
    for parent, child in pairs:
        _refuse_pair(parent, child, type_of, config=config)


def _planned_types(
    config: Mapping[str, Any], profile: Profile | None, sources: SourceFacts
) -> _TypeOf:
    """The type of each column as far as the plan knows it."""
    profiled = None if profile is None else {t.name for t in profile.tables}
    readers: dict[str, Callable[[str], Any]] = {}
    for table in config.get("tables") or ():
        name = table.get("name") if isinstance(table, Mapping) else None
        if not isinstance(name, str) or table.get("generate_columns"):
            continue
        if profiled is None or name in profiled or name in sources.resident:
            readers[name] = source_column_types(config, table, profile=profile, sources=sources)

    def type_of(table: str, column: str) -> pa.DataType | None:
        reader = readers.get(table)
        found = None if reader is None else reader(column)
        return _TYPE_OF_SHAPE.get(found) if isinstance(found, ColumnShape) else found

    return type_of


def namespace_type_warnings(
    config: Mapping[str, Any], *, profile: Profile | None, sources: SourceFacts
) -> tuple[str, ...]:
    """One value-free warning per namespace that a number column and a text column of two tables
    name. A shared namespace says that equal values get equal masks, and these two never do.
    Nothing proves that the columns belong together, so it is no refusal; a pair of a relationship
    is refused before this runs."""
    named: dict[str, dict[str, _End]] = {}
    out: list[str] = []
    type_of = _planned_types(config, profile, sources)
    for table in config.get("tables") or ():
        for column in table.get("columns") or ():
            namespace = column.get("namespace")
            held = type_of(table["name"], column["name"]) if namespace else None
            kind = None if held is None else family(kind_of_arrow_type(held))
            if kind not in (NUMBER, STRING):
                continue
            ends = named.setdefault(namespace, {})
            other = ends.get(STRING if kind == NUMBER else NUMBER)
            if kind not in ends and other is not None and other.table != table["name"]:
                out.append(
                    f"{reasons.plan.NAMESPACE_KEY_TYPES_DIFFER}: column {other.column!r} in table "
                    f"{other.table!r} and column {column['name']!r} in table {table['name']!r} "
                    "share a namespace, but one holds numbers and the other text, so equal values "
                    "get different masked values. Read both as text (read_as_text on a Parquet "
                    "source) if they belong together."
                )
            ends.setdefault(kind, _End(table["name"], column["name"]))
    return tuple(out)


def refuse_unmatchable_keys(
    edges: Iterable[RelationshipEdge],
    schemas: Mapping[str, pa.Schema],
    *,
    config: Mapping[str, Any],
    generated: Collection[str] = (),
) -> None:
    """The same rule at the run, from the schemas of the tables it holds. ``generated`` names the
    tables that this run generated; a generated child draws its keys from its parent and is not
    judged. A column with a ``logical_type`` is judged by it, because a chunk is cast later."""

    def type_of(table: str, column: str) -> pa.DataType | None:
        entry = _entry(config, _End(table, column))
        if entry.get("logical_type") is not None:
            return _TYPE_OF_SHAPE.get(
                declared_shape(
                    logical_type=entry["logical_type"], parse_format=entry.get("parse_format")
                )
            )
        schema = schemas.get(table)
        position = -1 if schema is None else schema.get_field_index(column)
        return schema.field(position).type if schema is not None and position >= 0 else None

    for edge in edges:
        if edge.child_table in generated:
            continue
        for above, below in zip(edge.parent_columns, edge.child_columns, strict=True):
            _refuse_pair(
                _End(edge.parent_table, above),
                _End(edge.child_table, below),
                type_of,
                config=config,
                generated=generated,
            )


def add_judged_schema(
    schemas: dict[str, pa.Schema],
    table: str,
    schema: pa.Schema,
    edges: Iterable[RelationshipEdge],
) -> None:
    """Record the schema of a table a route just loaded, and judge it against those before it. A
    route that loads one table at a time stops here, before it masks that table."""
    schemas[table] = schema
    refuse_unmatchable_keys(edges, schemas, config={})
