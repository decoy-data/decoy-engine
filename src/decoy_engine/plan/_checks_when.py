"""Compile-time checks for the per-column `when:` row gate.

`check_when` and `check_when_types` run in `compile_plan` (both profile modes) and in
`run_config_only_checks`. A column's `when` reaches the engine as a raw dict key that the
pydantic field validator never sees, so the closed-grammar check here is what keeps a
raw-dict caller on the same rule as a validated config. `expressions/_when_parser.parse_when`
stays the only definition of an acceptable predicate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

import pydantic

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.config import SOURCE_ORIGIN, final_bindings, parse_ops
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.value_kind import (
    BOOL,
    DATE,
    NUMBER,
    STRING,
    TIMESTAMP,
    TIMESTAMP_TZ,
    compared_family_of_type,
)
from decoy_engine.errors import ValidationError
from decoy_engine.expressions._when_parser import (
    WhenExpr,
    parse_when,
    parse_when_cached,
    when_refusal_codes,
)
from decoy_engine.expressions._when_types import WhenTypeProblem, when_type_mismatch
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._column_shapes import source_column_shape
from decoy_engine.plan.column_access import creates_own_target
from decoy_engine.profile import declared_columns

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts
    from decoy_engine.profile._types import Profile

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
_REPAIR = {
    WhenTypeProblem.TEXT_WITH_NUMBER: SafeText.const(
        "The when: condition compares a text column with a number. Put the number in quotes, or "
        "declare the column as a number with logical_type."
    ),
    WhenTypeProblem.TEXT_WITH_BOOLEAN: SafeText.const(
        "The when: condition compares a text column with True or False. Write the word in quotes, "
        "as the column holds it."
    ),
    WhenTypeProblem.NUMBER_WITH_TEXT: SafeText.const(
        "The when: condition compares a number column with quoted text. Remove the quotes."
    ),
    WhenTypeProblem.BOOLEAN_WITH_TEXT: SafeText.const(
        "The when: condition compares a true/false column with quoted text. Write True or False "
        "without quotes."
    ),
    WhenTypeProblem.NOT_A_DATE: SafeText.const(
        "The when: condition compares a date column with something that is not a date. Write the "
        "day in quotes as YYYY-MM-DD."
    ),
    WhenTypeProblem.NOT_A_TIMESTAMP: SafeText.const(
        "The when: condition compares a timestamp column with something that is not a date or time. "
        "Write it in quotes as YYYY-MM-DD or YYYY-MM-DD HH:MM:SS."
    ),
    WhenTypeProblem.OFFSET_NOT_WANTED: SafeText.const(
        "The when: condition compares a timestamp column that has no time zone with a time that has "
        "an offset. Remove the offset."
    ),
    WhenTypeProblem.OFFSET_MISSING: SafeText.const(
        "The when: condition compares a timestamp column that has a time zone with a time that has "
        "no offset. Add the offset, as in YYYY-MM-DD HH:MM:SS+00:00."
    ),
    WhenTypeProblem.NO_LITERAL: SafeText.const(
        "The when: condition reads a time or binary column, which no literal can match. Use "
        "another column."
    ),
}


def check_when(config: dict[str, Any]) -> None:
    """The checks of the `when:` gate that need the config alone. `check_when_types` runs last."""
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
    """Refuse `ast` when it compares a column with a literal of another type. The one refusal of that rule: the compile
    check below and the evaluator (`execution._when_gate`) both call it. The error names the
    condition's place in `path` and the compared column in `reference`, and its text holds no part
    of the condition."""
    found = when_type_mismatch(ast, family_of)
    if found is None:
        return
    refusal = config_refusal(
        config_root_position("tables", Name(table), "columns", Name(column), "when"),
        Problem.WRONG_TYPE,
    )
    raise refusal_error(
        reasons.plan.WHEN_LITERAL_TYPE_MISMATCH,
        refusal,
        text=_REPAIR[found.problem],
        reference=found.reference,
    )


def check_when_types(
    config: Mapping[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> None:
    """Refuse a `when:` that compares a column with a literal of another type
    (`expressions._when_types`).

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


def _source_names(
    config: Mapping[str, Any],
    table: str,
    entries: list[dict[str, Any]],
    profile: Profile | None,
    sources: SourceFacts,
) -> list[str]:
    """The columns of the source: from its schema, else its profile, else the declared ones that
    no rule may create."""
    schema = sources.schemas.get(table)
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
    origins = dict(final_bindings(_source_names(config, name, entries, profile, sources), ops))
    schema = sources.schemas.get(name)

    def family_of(column: str) -> str | None:
        if origins.get(column) != SOURCE_ORIGIN:
            return None
        entry = by_name.get(column)
        if schema is not None and (entry is None or entry.get("logical_type") is None):
            position = schema.get_field_index(column)  # -1 for a repeated name
            return compared_family_of_type(schema.field(position).type) if position >= 0 else None
        shape = source_column_shape(config, name, column, entry, profile=profile, sources=sources)
        return _FAMILY_OF_SHAPE.get(shape)

    return family_of
