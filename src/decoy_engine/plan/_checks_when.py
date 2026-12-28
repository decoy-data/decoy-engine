"""Compile-time checks for the per-column `when:` row gate.

`check_when` and `check_condition_types` run in `compile_plan` (both profile modes) and in
`run_config_only_checks`. A column's `when` reaches the engine as a raw dict key that the
pydantic field validator never sees, so the closed-grammar check here is what keeps a
raw-dict caller on the same rule as a validated config. `expressions/_when_parser.parse_when`
stays the only definition of an acceptable predicate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import cache, partial
from typing import TYPE_CHECKING, Any

import pydantic

from decoy_engine import reasons
from decoy_engine._config_text import Expected, Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.config import (
    SOURCE_ORIGIN,
    final_bindings,
    generate_columns_of,
    generated_arrow_type,
    parse_ops,
)
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.value_kind import NUMBER, STRING, family, kind_of_arrow_type
from decoy_engine.errors import ValidationError
from decoy_engine.expressions import CompiledExpression, compile_expr
from decoy_engine.expressions._derived_types import derived_type_mismatch
from decoy_engine.expressions._when_parser import (
    WhenExpr,
    parse_when,
    parse_when_cached,
    when_refusal_codes,
)
from decoy_engine.expressions._when_types import WhenTypeMismatch, when_type_mismatch
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._column_shapes import source_column_shape
from decoy_engine.plan.column_access import (
    TableWrites,
    config_child_keys,
    creates_own_target,
    may_write,
    written_columns_by_table,
)
from decoy_engine.profile import declared_columns
from decoy_engine.profile._fixed_width_reader import declared_layout_schema

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts
    from decoy_engine.profile._types import Profile

_FAMILY_OF_SHAPE: dict[ColumnShape, str] = {
    ColumnShape.TEXT: STRING,
    ColumnShape.INTEGER: NUMBER,
    ColumnShape.FLOAT: NUMBER,
    ColumnShape.DECIMAL: NUMBER,
    ColumnShape.DECIMAL_WIDE: NUMBER,
}
_REPAIR = {
    STRING: SafeText.const(
        "The when: condition compares a text column with a number. Put the number in "
        "quotes, or declare the column as a number with logical_type."
    ),
    NUMBER: SafeText.const(
        "The when: condition compares a number column with quoted text. Remove the quotes."
    ),
}


def check_when(config: dict[str, Any]) -> None:
    """The checks of the `when:` gate that need the config alone. `check_condition_types` runs last."""
    check_when_with_coherent_with(config)
    check_when_grammar(config)


def check_when_with_coherent_with(config: dict[str, Any]) -> None:
    """MG-3 / M3 (2026-05-31): reject `when` + `coherent_with` combo
    at compile time with a typed error code.

    The composite generator writes the bundle, not the column. A
    per-column row gate on a coherent_with column is ill-defined:
    skipping the row on one column but not its siblings would
    desynchronize the bundle. The operator sees the typed error and
    can either drop `when` or move the column off the coherent set.
    """
    tables = config.get("tables", []) or []
    for table in tables:
        table_name = table.get("name", "?") if isinstance(table, dict) else "?"
        columns = (table or {}).get("columns", []) if isinstance(table, dict) else []
        for col in columns or []:
            if not isinstance(col, dict):
                continue
            col_name = col.get("name", "?")
            when = col.get("when")
            coherent_with = col.get("coherent_with") or []
            if (
                isinstance(when, str)
                and when.strip()
                and isinstance(coherent_with, (list, tuple))
                and len(coherent_with) > 0
            ):
                raise PlanCompileError(
                    code=reasons.plan.WHEN_WITH_COHERENT_WITH_UNSUPPORTED,
                    path=f"tables.{table_name}.columns.{col_name}.when",
                    message=(
                        f"Column {table_name}.{col_name}: `when:` is not "
                        "supported on columns participating in "
                        "`coherent_with`; the composite generator writes "
                        "the bundle, not the column. Drop `when:` here or "
                        "move the column off the coherent set."
                    ),
                )


def check_when_grammar(config: dict[str, Any]) -> None:
    """Reject a column `when` outside the closed grammar, with the column path.

    A blank or whitespace-only string still means "no gate". A non-string, non-None value
    is rejected too: the seed envelope would otherwise drop it and silently remove a gate
    the caller asked for. The message carries the parser's reason, never the predicate.
    Nested children are not walked: a child's seed is built with `when=None`
    (`nested/_handler.py`), so a `when` key in a child's `strategy_config` is inert provider config.
    """
    for table in config.get("tables", []) or []:
        if not isinstance(table, dict):
            continue
        table_name = table.get("name", "?")
        for col in table.get("columns", []) or []:
            if not isinstance(col, dict):
                continue
            when = col.get("when")
            if when is None:
                continue
            col_name = col.get("name", "?")
            path = f"tables.{table_name}.columns.{col_name}.when"
            if not isinstance(when, str):
                raise PlanCompileError(
                    code=reasons.plan.WHEN_OUTSIDE_CLOSED_GRAMMAR,
                    path=path,
                    message=(
                        f"Column {table_name}.{col_name}: `when:` must be a string "
                        f"predicate in the closed grammar, got {type(when).__name__}."
                    ),
                )
            if not when.strip():
                continue
            try:
                parse_when(when.strip())
                continue
            except ValidationError as exc:
                refusal = exc
            # Raised outside the handler so `__context__` stays empty.
            raise _when_refusal_error(refusal, table_name, col_name, path)


def _when_refusal_error(
    refusal: ValidationError, table_name: object, col_name: object, path: str
) -> PlanCompileError:
    """The plan error for a parser refusal; the code is the refusal's row in `WHEN_REFUSALS`."""
    codes = when_refusal_codes(refusal)
    reason = refusal.raw_message
    if codes.masked:
        return PlanCompileError(
            code=codes.plan,
            path=path,
            message=f"Column {table_name}.{col_name}: {reason}.",
        )
    return PlanCompileError(
        code=codes.plan,
        path=path,
        message=(
            f"Column {table_name}.{col_name}: {reason}. See the "
            "`when:` section of docs/strategies.md for the accepted forms."
        ),
    )


def refuse_when_type_mismatch(
    ast: WhenExpr, family_of: Callable[[str], str | None], *, table: object, column: object
) -> None:
    """Refuse `ast` when it compares text with a number. The one refusal of that rule: the compile
    check below and the evaluator (`execution._when_gate`) both call it. The error names the
    condition's place in `path` and the compared column in `reference`, and its text holds no part
    of the condition."""
    found = when_type_mismatch(ast, family_of)
    if found is not None:
        _refuse_mismatch(found, ("tables", Name(table), "columns", Name(column), "when"), _REPAIR)


def _refuse_mismatch(
    found: WhenTypeMismatch, place: tuple[str | Name, ...], repair: Mapping[str, SafeText]
) -> None:
    """The one refusal of the type rule, at `place`, with the edit `repair` gives its family."""
    refusal = config_refusal(
        config_root_position(*place),
        Problem.WRONG_TYPE,
        expected=Expected.STRING if found.family == STRING else Expected.NUMBER,
    )
    raise refusal_error(
        reasons.plan.WHEN_LITERAL_TYPE_MISMATCH,
        refusal,
        text=repair[found.family],
        reference=found.reference,
    )


_DERIVED_REPAIR = {
    STRING: SafeText.const(
        "The derived expression compares a text column with a number. Put the number in double "
        "quotes, or make the column hold numbers (logical_type declares a CSV column as one)."
    ),
    NUMBER: SafeText.const(
        "The derived expression compares a number column with quoted text. Remove the quotes."
    ),
}


def refuse_derived_type_mismatch(
    compiled: CompiledExpression,
    family_of: Callable[[str], str | None],
    null_propagation: str,
    *,
    table: object,
    column: object,
    generate: bool = False,
) -> None:
    """`refuse_when_type_mismatch` for a `derived` expression: the check below and both
    evaluators call it."""
    found = derived_type_mismatch(compiled, family_of, null_propagation)
    if found is None:
        return
    place: tuple[str | Name, ...] = ("generate_columns", Name(column), "expression")
    if not generate:
        place = ("columns", Name(column), "provider_config", "expression")
    _refuse_mismatch(found, ("tables", Name(table), *place), _DERIVED_REPAIR)


def check_condition_types(
    config: Mapping[str, Any],
    *,
    profile: Profile | None = None,
    sources: SourceFacts,
    registry: Any,
) -> None:
    """The type rule of every condition the config alone can judge: `when:`, then `derived`."""
    check_when_types(config, profile=profile, sources=sources)
    check_derived_types(config, profile=profile, sources=sources, registry=registry)


def check_when_types(
    config: Mapping[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> None:
    """Refuse a `when:` that compares a text column with a number, or a number column with quoted
    text.

    The type is that of the column the gate reads: after the declared cast and the table
    transforms, before any masking rule writes. What no fact gives here is left to the evaluator,
    which runs the same rule on the values: a column that a transform derives, one that the source
    may lack because a rule creates it, and one of unknown type. With a `profile` (a compile), a
    table that is in neither it nor `sources` is not judged: a per-table entry knows only the
    table it masks. The last check of a compile, so each older refusal keeps its place."""
    profiled = None if profile is None else {t.name for t in profile.tables}
    for table in config.get("tables", []) or []:
        if not isinstance(table, dict):
            continue
        name = table.get("name")
        if not isinstance(name, str):  # a raw config the schema refuses
            continue
        if profiled is not None and name not in profiled and name not in sources.resident:
            continue
        entries = [
            c
            for c in table.get("columns", []) or []
            if isinstance(c, dict) and isinstance(c.get("name"), str)
        ]
        gated = [c for c in entries if isinstance(c.get("when"), str) and c["when"].strip()]
        if not gated:
            continue
        family_of = _source_families(config, table, entries, profile, sources)
        for col in gated:
            refuse_when_type_mismatch(
                parse_when_cached(col["when"].strip()),
                family_of,
                table=name,
                column=col["name"],
            )


def _source_schema(config: Mapping[str, Any], table: str, sources: SourceFacts) -> Any:
    """The Arrow schema of the source, when it is known without a read: the one the caller holds,
    else the one a fixed-width layout declares."""
    schema = sources.schemas.get(table)
    if schema is not None or table in sources.resident:
        return schema
    source = (config.get("sources") or {}).get(table)
    if not isinstance(source, Mapping) or source.get("format") != "fixed_width":
        return None
    return declared_layout_schema(source.get("layout"))


def _source_names(
    config: Mapping[str, Any],
    table: str,
    entries: list[dict[str, Any]],
    profile: Profile | None,
    schema: Any,
) -> list[str]:
    """The columns of the source: from its schema, else its profile, else the declared ones that
    no rule may create."""
    if schema is not None:
        return list(schema.names)
    for profiled in () if profile is None else profile.tables:
        if profiled.name == table:
            return [c.name for c in profiled.columns]
    created = {c["name"] for c in entries if creates_own_target(c)}
    return [c for c in declared_columns(config, table) if c not in created]


def _source_families(
    config: Mapping[str, Any],
    table: Mapping[str, Any],
    entries: list[dict[str, Any]],
    profile: Profile | None,
    sources: SourceFacts,
) -> Callable[[str], str | None]:
    """The family of each source column of `table` that a gate can read, None where no fact
    gives it."""
    name = table["name"]
    by_name = {c["name"]: c for c in entries}
    try:
        ops = parse_ops(table.get("transforms") or [])
    except pydantic.ValidationError:  # a raw config the schema refuses: nothing is known here
        return lambda _column: None
    schema = _source_schema(config, name, sources)
    origins = dict(final_bindings(_source_names(config, name, entries, profile, schema), ops))

    def family_of(column: str) -> str | None:
        if origins.get(column) != SOURCE_ORIGIN:
            return None
        entry = by_name.get(column)
        if schema is not None and (entry is None or entry.get("logical_type") is None):
            position = schema.get_field_index(column)  # -1 for a repeated name
            return (
                family(kind_of_arrow_type(schema.field(position).type)) if position >= 0 else None
            )
        shape = source_column_shape(config, name, column, entry, profile=profile, sources=sources)
        return _FAMILY_OF_SHAPE.get(shape)

    return family_of


def _declared_family(column: Mapping[str, Any]) -> str | None:
    """The family a generated column holds, where its own config fixes it. A `sequence` or
    `faker` column is typed by what reads it, so the run judges it."""
    kind = column.get("type")
    if kind == "provider":
        return STRING
    if kind not in ("constant", "categorical", "distribution"):
        return None
    if kind == "constant" and not isinstance(column.get("value"), str | int | float):
        return None
    arrow_type = generated_arrow_type(column)
    return None if arrow_type is None else family(kind_of_arrow_type(arrow_type))


def check_derived_types(
    config: Mapping[str, Any],
    *,
    profile: Profile | None = None,
    sources: SourceFacts,
    registry: Any,
) -> None:
    """Refuse a `derived` expression that compares text with a number, where the config alone
    shows the type: a driver of a masked table that no rule writes, and a generated driver of a
    declared type. Everything else is judged by the values when the expression runs."""
    writes = _writes_on_demand(config, registry)
    profiled = None if profile is None else {t.name for t in profile.tables}
    for table in config.get("tables", []) or []:
        if not isinstance(table, dict) or not isinstance(name := table.get("name"), str):
            continue
        entries = [c for c in table.get("columns") or [] if isinstance(c, dict)]
        generated = [c for c in generate_columns_of(table) if isinstance(c, dict)]
        masked: list[tuple[dict[str, Any], Mapping[str, Any]]] = []
        if profiled is None or name in profiled or name in sources.resident:
            masked = [
                (c, c.get("provider_config") or {})
                for c in entries
                if c.get("strategy") == "derived"
            ]
        made = [(c, c) for c in generated if c.get("type") == "derived"]
        if not masked and not made:
            continue
        # Also on demand: it compiles expressions to learn which columns a rule creates.
        from_source = cache(partial(_source_families, config, table, entries, profile, sources))
        declared = {c.get("name"): _declared_family(c) for c in generated}
        for entry, options in masked + made:
            try:
                compiled = compile_expr(str(options.get("expression") or ""))
            except ValidationError:  # the grammar's own refusal reports it
                continue
            refuse_derived_type_mismatch(
                compiled,
                declared.get if entry is options else _unwritten(from_source, writes, name),
                str(options.get("null_propagation", "explicit_null")),
                table=name,
                column=entry.get("name"),
                generate=entry is options,
            )


def _writes_on_demand(
    config: Mapping[str, Any], registry: Any
) -> Callable[[], Mapping[str, TableWrites]]:
    """The write states of `config`, read at the first comparison that needs them, since naming
    the writers compiles their expressions. Empty, so every column may be written, when the
    relationships do not parse."""

    @cache
    def writes() -> Mapping[str, TableWrites]:
        from decoy_engine.providers_v2 import get_default_registry

        edges = config_child_keys(config)
        if edges is None:
            return {}
        held = registry or get_default_registry()  # as `config_bindings` resolves it
        return written_columns_by_table(config, schemas={}, edges=edges, registry=held)

    return writes


def _unwritten(
    from_source: Callable[[], Callable[[str], str | None]],
    writes: Callable[[], Mapping[str, TableWrites]],
    table: str,
) -> Callable[[str], str | None]:
    return lambda column: None if may_write(writes(), table, column) else from_source()(column)
