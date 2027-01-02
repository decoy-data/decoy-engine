"""The compile check that a column is compared with a literal of its own type.

`check_literal_types` judges the `filter` and `derive` expressions of a table's transforms and the
`when:` of its columns, in the order the run evaluates them. It is the last check of a compile, so
each older refusal keeps its place. What no fact types here is left to the run, which applies the
same rules to the values.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pydantic

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine.config import (
    SOURCE_ORIGIN,
    DeriveOp,
    FilterOp,
    TransformOp,
    final_bindings,
    parse_ops,
    typed_source_columns,
)
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.read_as_text import read_as_text_columns, source_descriptor
from decoy_engine.contracts.value_kind import (
    BOOL,
    DATE,
    NUMBER,
    STRING,
    TEMPORAL,
    TIMESTAMP,
    TIMESTAMP_TZ,
    compared_family_of_type,
)
from decoy_engine.expressions import families_after
from decoy_engine.expressions._expression_types import (
    EVALUATOR_NAMES,
    expression_type_mismatch,
    parse_expression,
)
from decoy_engine.plan._checks_when import check_when_types
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._column_shapes import source_arrow_type, source_column_shape
from decoy_engine.plan.column_access import creates_own_target, handler_written_columns
from decoy_engine.profile import declared_columns
from decoy_engine.profile._fixed_width_reader import declared_layout_schema
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.derived_aggregate import aggregate_refusal, aggregate_takes

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts
    from decoy_engine.profile._types import Profile

_AGGREGATE = "derived_aggregate"
# The families whose values no sum takes, as the kind an aggregate would read.
_KIND_OF_FAMILY = {STRING: STRING, DATE: TEMPORAL, TIMESTAMP: TEMPORAL, TIMESTAMP_TZ: TEMPORAL}

_FAMILY_OF_SHAPE: dict[ColumnShape, str] = {
    ColumnShape.TEXT: STRING,
    ColumnShape.INTEGER: NUMBER,
    ColumnShape.FLOAT: NUMBER,
    ColumnShape.DECIMAL: NUMBER,
    ColumnShape.DECIMAL_WIDE: NUMBER,
    ColumnShape.BOOLEAN: BOOL,
    ColumnShape.DATE: DATE,
    ColumnShape.TIMESTAMP_NAIVE: TIMESTAMP,
    ColumnShape.TIMESTAMP_TZ: TIMESTAMP_TZ,
}


@dataclass(frozen=True)
class _SourceTable:
    """One table whose source is known here, with what each source column holds."""

    config: Mapping[str, Any]
    name: str
    entries: dict[str, dict[str, Any]]
    ops: list[TransformOp]
    profile: Profile | None
    sources: SourceFacts

    def schema(self) -> Any:
        """The Arrow schema of the source, when it is known without a read: the one the caller
        holds, else the one a fixed-width layout declares."""
        held = self.sources.schemas.get(self.name)
        if held is not None or self.name in self.sources.resident:
            return held
        source = source_descriptor(self.config, self.name)
        if source is None or source.get("format") != "fixed_width":
            return None
        return declared_layout_schema(source.get("layout"))

    def lists_only_declared(self) -> bool:
        """Whether `columns` knows no more than the config: no schema and no profile."""
        profiled = () if self.profile is None else (t.name for t in self.profile.tables)
        return self.schema() is None and self.name not in profiled

    def columns(self) -> list[str]:
        """The columns of the source: from its schema, else its profile, else those the source
        names in `read_as_text` and the declared ones that no rule may create."""
        schema = self.schema()
        if schema is not None:
            return list(schema.names)
        for profiled in () if self.profile is None else self.profile.tables:
            if profiled.name == self.name:
                return [c.name for c in profiled.columns]
        created = {name for name, entry in self.entries.items() if creates_own_target(entry)}
        declared = [c for c in declared_columns(self.config, self.name) if c not in created]
        named = read_as_text_columns(source_descriptor(self.config, self.name))
        return list(dict.fromkeys([*named, *declared]))

    def held(self, column: str, *, cast: bool) -> pa.DataType | ColumnShape | None:
        """What a source column holds: its Arrow type, or its shape where no schema is known.
        `cast` reads it by its declared type, as a `when:` does and a transform does for the
        columns of `typed_source_columns`."""
        entry = self.entries.get(column) if cast else None
        schema = self.schema()
        if schema is not None and (entry is None or entry.get("logical_type") is None):
            return source_arrow_type(self.config, self.name, column, schema)
        return source_column_shape(
            self.config, self.name, column, entry, profile=self.profile, sources=self.sources
        )

    def family(self, column: str, *, cast: bool) -> str | None:
        """The family of what a source column holds."""
        held = self.held(column, cast=cast)
        if held is None or isinstance(held, ColumnShape):
            return None if held is None else _FAMILY_OF_SHAPE.get(held)
        return compared_family_of_type(held)

    def untouched(self, columns: list[str]) -> list[str]:
        """The source columns that reach the rules as the source holds them. A column that a
        transform derives is not one."""
        bound = dict(final_bindings(columns, self.ops))
        return [column for column, origin in bound.items() if origin == SOURCE_ORIGIN]


def known_tables(
    config: Mapping[str, Any], profile: Profile | None, sources: SourceFacts
) -> Iterator[_SourceTable]:
    """The tables to judge. With a `profile` (a compile), a table that is in neither it nor
    `sources` is left out: a per-table entry knows only the table it masks. So is one of a raw
    config the schema refuses."""
    profiled = None if profile is None else {t.name for t in profile.tables}
    for table in config.get("tables", []) or []:
        name = table.get("name") if isinstance(table, dict) else None
        if not isinstance(name, str):
            continue
        if profiled is not None and name not in profiled and name not in sources.resident:
            continue
        entries = {
            c["name"]: c
            for c in table.get("columns", []) or []
            if isinstance(c, dict) and isinstance(c.get("name"), str)
        }
        try:
            ops = parse_ops(table.get("transforms") or [])
        except pydantic.ValidationError:
            continue
        yield _SourceTable(config, name, entries, ops, profile, sources)


def check_literal_types(
    config: Mapping[str, Any],
    *,
    profile: Profile | None = None,
    sources: SourceFacts,
    registry: Any = None,
) -> None:
    """Refuse an expression of a transform, then a `when:`, that meets two types, then an
    aggregate over a column whose type the config fixes and it cannot take. `registry` is the
    run's provider registry (the default one when omitted)."""
    for table in known_tables(config, profile, sources):
        gated = any(
            isinstance(e.get("when"), str) and e["when"].strip() for e in table.entries.values()
        )
        aggregated = any(e.get("strategy") == _AGGREGATE for e in table.entries.values())
        if not (table.ops or gated or aggregated):
            continue
        columns = table.columns()
        _check_transforms(table, columns)
        held = {c: table.family(c, cast=True) for c in table.untouched(columns)}
        check_when_types(table.name, table.entries.values(), held.get)
        _check_aggregates(table, registry or get_default_registry())


def _unlisted(table: _SourceTable) -> set[str]:
    """The names that the transforms read and the config does not list, for a source whose columns
    are not known here. A CSV column is text whether it is listed or not."""
    if not table.lists_only_declared():
        return set()
    read: set[str] = set()
    for op in table.ops:
        if isinstance(op, (FilterOp, DeriveOp)):
            parsed = parse_expression(op.expression)
            read |= set() if parsed is None else set(parsed.names())
    return {n for n in read - table.entries.keys() - EVALUATOR_NAMES if n != "ilevel_0"}


def _fixed_columns(table: _SourceTable, registry: Any) -> Callable[[str], bool]:
    """Whether a column reaches the rules of its table as its source and declared type give it:
    no transform makes it, no rule of its own or of another column writes it, and no relationship
    names it."""
    made = {op.column for op in table.ops if isinstance(op, DeriveOp)}
    written = handler_written_columns(table.entries.values(), registry)
    related = {
        str(column)
        for relationship in table.config.get("relationships") or ()
        for end in (relationship.get("parent"), *(relationship.get("children") or ()))
        if end and end.get("table") == table.name
        for column in end.get("columns") or ()
    }

    def fixed(column: str) -> bool:
        entry = table.entries.get(column)
        ruled = entry is not None and entry.get("strategy") != "passthrough"
        if written is None or ruled:
            return False
        return column not in made | written | related

    return fixed


def _check_aggregates(table: _SourceTable, registry: Any) -> None:
    """Refuse before the run what the run would refuse for certain. Any other column is judged
    when the aggregate reads it."""
    fixed: Callable[[str], bool] | None = None
    for name, entry in table.entries.items():
        options = entry.get("provider_config")
        if entry.get("strategy") != _AGGREGATE or not isinstance(options, Mapping):
            continue
        source, op = options.get("column"), options.get("op")
        if not isinstance(source, str) or not isinstance(op, str):
            continue
        fixed = fixed or _fixed_columns(table, registry)
        if not fixed(source):
            continue
        kind = _KIND_OF_FAMILY.get(table.family(source, cast=True) or "")
        if kind and not aggregate_takes(op, frozenset({kind})):
            at = config_root_position(
                "tables", Name(table.name), "columns", Name(name), "provider_config", "column"
            )
            raise aggregate_refusal(config_refusal(at, Problem.WRONG_TYPE), source)


def _check_transforms(table: _SourceTable, columns: list[str]) -> None:
    """Judge each `filter` and `derive` on the columns its step reads."""
    if not table.ops:
        return
    typed = typed_source_columns({"columns": list(table.entries.values())}, columns, table.ops)
    held = {c: table.family(c, cast=c in typed) for c in {*columns, *_unlisted(table)}}
    for index, op in enumerate(table.ops):
        parsed = parse_expression(op.expression) if isinstance(op, (FilterOp, DeriveOp)) else None
        if parsed is not None:
            found = expression_type_mismatch(parsed, held.get)
            if found is not None:
                at = config_root_position(
                    "tables", Name(table.name), "transforms", index, "expression"
                )
                raise refusal_error(
                    reasons.plan.EXPRESSION_LITERAL_TYPE_MISMATCH,
                    config_refusal(at, Problem.WRONG_TYPE),
                    problem=found.problem,
                    reference=found.reference,
                )
        held = families_after(op, held)


__all__ = ["check_literal_types", "known_tables"]
