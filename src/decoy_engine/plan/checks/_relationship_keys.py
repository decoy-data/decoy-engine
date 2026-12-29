"""The two checks of a relationship's key columns: one key per parent row, and types that match.

**A generated parent.** A child key resolves against the parent's key column. When the parent is generated and its key
repeats, one child value matches several parent rows and a post-run key check can only report the
duplicates after the fact. Joins in SQL need a ``PRIMARY KEY`` or ``UNIQUE`` constraint on the
parent side for the same reason, so the plan asks for the equivalent proof up front.

What counts as proof, per relationship parent that is a generate table: a ``row_count`` of at
most one; a ``sequence`` column with a non-zero ``step`` among the key columns; a column with
``unique: true`` among them; or a ``unique_together`` entry whose names, as a set, are exactly the
declared key columns. Anything else is refused with the table, the columns and the fix. A masked
or sourced parent is not this rule's business, and no submitted value reaches the message.

**Key types.** Decoy matches a child key with its parent key by value, and the text `7` is not the number 7. When
one file holds an ID as text and the other as a number, no row matches: under `preserve` and
`warn` every child then keeps its real ID. So the two types are compared before anything is
masked, column by column, also for a composite key.

`keys_can_match` is the one judge of two types, and it asks the join's own equality. The types are
those the run reads: after `read_as_text`, the declared casts and the table transforms, and those
the generator emits. A type that nothing tells before the run (a file that `validate` cannot open,
a generated formula, a column that a transform derives) is not judged by the plan. Every runner
calls `refuse_unmatchable_keys` on the tables it holds, before the masking of the child
(`tests/sentry/defects/test_key_types_judged.py`). An empty type matches everything.

An error names the column to edit in ``path``, the other end in ``reference``, and no value.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from enum import Enum
from itertools import islice, permutations
from typing import TYPE_CHECKING, Any, NamedTuple

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_whole_number
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.config import declares_unique, generate_columns_of
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.read_as_text import source_descriptor
from decoy_engine.contracts.value_kind import NUMBER, STRING, compared_family_of_type
from decoy_engine.generation._admission import admitted_types
from decoy_engine.internal.key_domain import keys_can_match
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._literal_types import known_tables

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts
    from decoy_engine.profile._types import Profile
    from decoy_engine.relationships._graph import RelationshipEdge

__all__ = [
    "NamespaceTypeSplit",
    "add_judged_schema",
    "check_generated_parent_keys",
    "check_relationship_key_types",
    "edge_schemas",
    "edges_within",
    "namespace_type_splits",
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
    "key can match. Add this line to the Parquet source of the table, with the name of the column: "
    "read_as_text: [column]"
)
_HELD = SafeText.const(
    "This key column holds whole numbers and the other end of its relationship holds text, so no "
    "key can match. If the run reads a Parquet file, add this line to its source, with the name of "
    "the column: read_as_text: [column]. If you hand the table over, hand the column over as text."
)
_LAYOUT_NUMBER = SafeText.const(
    "The fixed-width layout reads this key column as a number and the other end of its "
    "relationship holds text, so no key can match. Give the column type: str in the layout."
)
_HANDED_OVER = SafeText.const(
    "This key column holds numbers in the table that was handed over and the other end of its "
    "relationship holds text, so no key can match. Hand the column over as text."
)
_GENERATED = SafeText.const(
    "This generated key column holds numbers and the other end of its relationship holds text, so "
    "no key can match. Generate the key as text: a sequence without output_type is text."
)


def _key_is_provable(table: dict[str, Any], keys: list[str], generated: dict[str, Any]) -> bool:
    rows = table.get("row_count")
    if isinstance(rows, int) and rows <= 1:
        return True
    if any(declares_unique(generated[name]) for name in keys if name in generated):
        return True
    pairs = table.get("unique_together")
    if not isinstance(pairs, list):
        return False
    wanted = set(keys)
    return any(
        isinstance(pair, list) and all(isinstance(m, str) for m in pair) and set(pair) == wanted
        for pair in pairs
    )


def check_generated_parent_keys(config: dict[str, Any]) -> None:
    """Refuse a generate table used as a relationship parent without a provably unique key.

    Raises ``PlanCompileError`` on the first such parent, naming table and key columns.
    """
    tables, relationships = config.get("tables"), config.get("relationships")
    if not isinstance(tables, list) or not isinstance(relationships, list):
        return
    by_name = {
        t["name"]: t for t in tables if isinstance(t, dict) and isinstance(t.get("name"), str)
    }
    for relationship in relationships:
        parent = relationship.get("parent") if isinstance(relationship, dict) else None
        if not isinstance(parent, dict):
            continue
        table_name, keys = parent.get("table"), parent.get("columns")
        table = by_name.get(table_name) if isinstance(table_name, str) else None
        if table is None:
            continue
        columns = table.get("generate_columns")
        if not isinstance(columns, list) or not isinstance(keys, list) or not keys:
            continue
        if not all(isinstance(k, str) for k in keys):
            continue
        generated = {
            c["name"]: c for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)
        }
        named = [k for k in keys if k in generated]
        if not named or _key_is_provable(table, keys, generated):
            continue
        summary = reasons.lookup(str(reasons.plan.RELATIONSHIP_PARENT_NOT_UNIQUE))[0].summary
        shown = ", ".join(repr(k) for k in keys)
        raise PlanCompileError(
            code=reasons.plan.RELATIONSHIP_PARENT_NOT_UNIQUE,
            path=f"tables.{parent['table']}.generate_columns.{named[0]}",
            message=(
                f"{summary} At table {parent['table']!r}, key columns {shown}. "
                "Set `unique: true` on the key column or use a `sequence`."
            ),
        )


_DERIVED = SafeText.const(
    "This derived key column holds numbers and the other end of its relationship holds text, so no "
    "key can match. Write its expression so that it gives text, for example from a column in "
    "read_as_text, or give the other end the same type."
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
            above, below = parent.get("table"), child.get("table")
            names = parent.get("columns") or (), child.get("columns") or ()
            for key, reference in zip(*names, strict=False):
                if all(isinstance(name, str) for name in (above, below, key, reference)):
                    yield _End(str(above), key), _End(str(below), reference)


class _Origin(Enum):
    """Where a run takes a key column from, which decides the edit that changes its type."""

    FILE = "a source file, as its descriptor reads it"
    HANDED_OVER = "a table that the caller supplies"
    HELD = "a table that a runner holds, from a file or from the caller"
    DERIVED = "a transform of the table"
    GENERATED = "a generated table"


_OriginOf = Callable[[_End], _Origin]
_EDIT_OF_ORIGIN = {
    _Origin.HANDED_OVER: _HANDED_OVER,
    _Origin.DERIVED: _DERIVED,
    _Origin.GENERATED: _GENERATED,
}


def _repair(config: Mapping[str, Any], end: _End, held: pa.DataType, origin: _Origin) -> Any:
    """The text for a number `end` whose other end is text: the edit that works for its origin.
    None is the summary of the code, for a number that no setting reads as text."""
    if origin in _EDIT_OF_ORIGIN:
        return _EDIT_OF_ORIGIN[origin]
    source_format = (source_descriptor(config, end.table) or {}).get("format")
    from_file = origin is _Origin.FILE
    if source_format == "parquet":
        return (_READ_AS_TEXT if from_file else _HELD) if is_whole_number(held) else None
    if source_format == "fixed_width":
        return _LAYOUT_NUMBER if from_file else None
    return None if from_file else _HANDED_OVER


def _refuse_pair(
    parent: _End,
    child: _End,
    type_of: _TypeOf,
    *,
    config: Mapping[str, Any],
    origin_of: _OriginOf,
) -> None:
    above, below = type_of(*parent), type_of(*child)
    if above is None or below is None or keys_can_match(above, below) is not False:
        return
    families = [compared_family_of_type(t) for t in (above, below)]
    edit, held, other, text = child, below, parent, None
    if set(families) == {NUMBER, STRING}:
        if families[0] == NUMBER:
            edit, held, other = parent, above, child
        text = _repair(config, edit, held, origin_of(edit))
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
    generated = _generated_types(config, {end.table for pair in pairs for end in pair})

    def origin_of(end: _End) -> _Origin:
        if end in generated:
            return _Origin.GENERATED
        return _Origin.HANDED_OVER if end.table in sources.handed_over else _Origin.FILE

    for parent, child in pairs:
        _refuse_pair(
            parent,
            child,
            lambda *end: generated.get(_End(*end)) or type_of(*end),
            config=config,
            origin_of=origin_of,
        )


def _planned_types(
    config: Mapping[str, Any], profile: Profile | None, sources: SourceFacts
) -> _TypeOf:
    """The type of each source column as far as the plan knows it. A column that a transform
    derives has none here, and neither has a generated one."""
    tables = {
        table.name: (table, set(table.untouched(table.columns())))
        for table in known_tables(config, profile, sources)
    }

    def type_of(table: str, column: str) -> pa.DataType | None:
        source, columns = tables.get(table, (None, ()))
        if source is None or column not in columns:
            return None
        held = source.held(column, cast=True)
        return _TYPE_OF_SHAPE.get(held) if isinstance(held, ColumnShape) else held

    return type_of


def _generated_types(config: Mapping[str, Any], wanted: set[str]) -> dict[_End, pa.DataType]:
    """The type of each generated column that the config fixes, by the generator's own decision. A
    column whose type generation leaves to the drawn values is absent. Empty when no table in
    ``wanted`` is generated, and for a raw config the schema refuses."""
    tables = [t for t in config.get("tables") or () if isinstance(t, Mapping)]
    named = [t.get("name") for t in tables if generate_columns_of(t)]
    if not all(isinstance(name, str) for name in named) or not wanted & set(named):
        return {}
    return {
        _End(table, column): held
        for table, columns in admitted_types(dict(config)).items()
        for column, held in columns.items()
    }


class NamespaceTypeSplit(NamedTuple):
    """A number column and a text column, each ``(table, column)``, of two tables that share a
    namespace."""

    number: tuple[str, str]
    text: tuple[str, str]


def namespace_type_splits(
    config: Mapping[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> tuple[NamespaceTypeSplit, ...]:
    """One pair per namespace that a number column and a text column of two tables name. A shared
    namespace says that equal values get equal masks, and these two never do. Nothing proves that
    the columns belong together, so it is no refusal; a pair of a relationship is refused."""
    named: dict[str, list[tuple[str, _End]]] = {}
    type_of = _planned_types(config, profile, sources)
    for table in config.get("tables") or ():
        for column in table.get("columns") or ():
            held = type_of(table["name"], column["name"]) if column.get("namespace") else None
            kind = None if held is None else compared_family_of_type(held)
            if kind in (NUMBER, STRING):
                end = _End(table["name"], column["name"])
                named.setdefault(column["namespace"], []).append((kind, end))
    out: list[NamespaceTypeSplit] = []
    for ends in named.values():
        apart = (
            NamespaceTypeSplit((one.table, one.column), (other.table, other.column))
            for (kind, one), (other_kind, other) in permutations(ends, 2)
            if kind == NUMBER and other_kind == STRING and one.table != other.table
        )
        out.extend(islice(apart, 1))
    return tuple(out)


def namespace_type_warnings(
    config: Mapping[str, Any], *, profile: Profile | None, sources: SourceFacts
) -> tuple[str, ...]:
    """The warning of the plan for each pair of `namespace_type_splits`, value-free."""
    return tuple(
        f"{reasons.plan.NAMESPACE_KEY_TYPES_DIFFER}: column {number[1]!r} in table {number[0]!r} "
        f"and column {text[1]!r} in table {text[0]!r} share a namespace, but the first holds "
        "numbers and the second text, so equal values get different masked values. Read both as "
        "text (read_as_text on a Parquet source) if they belong together."
        for number, text in namespace_type_splits(config, profile=profile, sources=sources)
    )


def refuse_unmatchable_keys(
    edges: Iterable[RelationshipEdge],
    schemas: Mapping[str, pa.Schema],
    config: Mapping[str, Any] | None = None,
    generated: Collection[str] = (),
) -> None:
    """The same rule at the run, on the schemas of the tables that a runner holds; ``generated``
    names those it generated. A runner calls it before it masks a table, whoever compiled its
    plan. The ``config`` tells a column that a transform derives and the format of a source. A
    ``logical_type`` needs no care here: the plan asks for the same one on both ends.

    ``schemas`` has every table of ``edges``. One that is missing is a fault of the runner and no
    unknown type, so it is an error."""
    known = config or {}

    def type_of(table: str, column: str) -> pa.DataType | None:
        if table not in schemas:
            raise AssertionError("the runner gave no schema for a table of a relationship")
        position = schemas[table].get_field_index(column)
        return schemas[table].field(position).type if position >= 0 else None

    def origin_of(end: _End) -> _Origin:
        if end.table in generated:
            return _Origin.GENERATED
        return _Origin.DERIVED if _is_derived(known, end) else _Origin.HELD

    for edge in edges:
        for above, below in zip(edge.parent_columns, edge.child_columns, strict=True):
            _refuse_pair(
                _End(edge.parent_table, above),
                _End(edge.child_table, below),
                type_of,
                config=known,
                origin_of=origin_of,
            )


def _is_derived(config: Mapping[str, Any], end: _End) -> bool:
    return any(
        op.get("op") == "derive" and op.get("column") == end.column
        for table in config.get("tables") or ()
        if table.get("name") == end.table
        for op in table.get("transforms") or ()
    )


def edge_schemas(
    edges: Iterable[RelationshipEdge],
    tables: Mapping[str, Any],
    captured: Mapping[str, pa.Schema] | None = None,
) -> dict[str, pa.Schema]:
    """The schema of each table in ``tables`` that a relationship names. A lazy source opens its
    file for its schema, so no other table is asked, and a ``captured`` schema is taken as it is."""
    named = {name for edge in edges for name in (edge.parent_table, edge.child_table)}
    schemas = {n: s for n, s in (captured or {}).items() if n in named and n in tables}
    for name in named & tables.keys() - schemas.keys():
        schemas[name] = tables[name].schema
    return schemas


def edges_within(
    edges: Iterable[RelationshipEdge], tables: Collection[str]
) -> list[RelationshipEdge]:
    """The relationships with both ends in ``tables``, the tables that a runner was given. A run
    narrowed to some tables, a chunk and the table-by-table route hold one end of the others."""
    return [e for e in edges if e.parent_table in tables and e.child_table in tables]


def add_judged_schema(
    schemas: dict[str, pa.Schema],
    table: str,
    source: pa.Table,
    edges: Iterable[RelationshipEdge],
    config: Mapping[str, Any],
) -> None:
    """Record the schema of a table a route just loaded, and judge it against those before it.

    A route that loads one table at a time stops here, before it masks that table. The plan has
    judged each type that a file, a declared cast or `read_as_text` gives before the first mask;
    what is left is a type that only the data shows, such as that of a derived key."""
    schemas[table] = source.schema
    refuse_unmatchable_keys(edges_within(edges, schemas), schemas, config)
