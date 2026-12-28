"""Compile-time checks for the per-column `when:` row gate.

`check_when` runs them all, in `compile_plan` (both profile modes) and in
`run_config_only_checks`. A column's `when` reaches the engine as a raw dict key that the
pydantic field validator never sees, so the closed-grammar check here is what keeps a
raw-dict caller on the same rule as a validated config. `expressions/_when_parser.parse_when`
stays the only definition of an acceptable predicate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._config_text import Expected, Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.value_kind import NUMBER, STRING
from decoy_engine.errors import ValidationError
from decoy_engine.expressions._when_parser import (
    WhenExpr,
    parse_when,
    parse_when_cached,
    when_refusal_codes,
)
from decoy_engine.expressions._when_types import when_type_mismatch
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._column_shapes import source_column_shape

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
_NEVER_MATCHES = {
    STRING: SafeText.const(
        "The when: condition compares a text column with a number, so it can never match. Put the "
        "number in quotes, or declare the column as a number with logical_type."
    ),
    NUMBER: SafeText.const(
        "The when: condition compares a number column with quoted text, so it can never match. "
        "Remove the quotes."
    ),
}


def check_when(
    config: dict[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> None:
    """Every compile check of the `when:` gate, in order. `profile` and `sources` give the types
    of the source columns, as far as the caller knows them."""
    check_when_with_coherent_with(config)
    check_when_grammar(config)
    check_when_types(config, profile=profile, sources=sources)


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
    if found is None:
        return
    refusal = config_refusal(
        config_root_position("tables", Name(table), "columns", Name(column), "when"),
        Problem.WRONG_TYPE,
        expected=Expected.STRING if found.family == STRING else Expected.NUMBER,
    )
    raise refusal_error(
        reasons.plan.WHEN_LITERAL_TYPE_MISMATCH,
        refusal,
        text=_NEVER_MATCHES[found.family],
        reference=found.reference,
    )


def check_when_types(
    config: Mapping[str, Any], *, profile: Profile | None = None, sources: SourceFacts
) -> None:
    """Refuse a `when:` that can never match because it compares a text column with a number, or a
    number column with quoted text.

    The type is that of the column the gate reads: after the declared cast and the table
    transforms, before any masking rule writes. A column that a transform derives, or whose type
    no fact gives, is left to the evaluator, which runs the same rule on the values. Call it after
    `check_when_grammar`, so every predicate here parses."""
    for table in config.get("tables", []) or []:
        if not isinstance(table, dict):
            continue
        entries = [c for c in table.get("columns", []) or [] if isinstance(c, dict)]
        gated = [c for c in entries if isinstance(c.get("when"), str) and c["when"].strip()]
        if not gated:
            continue
        family_of = _source_families(config, table, entries, profile, sources)
        for col in gated:
            refuse_when_type_mismatch(
                parse_when_cached(col["when"].strip()),
                family_of,
                table=table.get("name", "?"),
                column=col.get("name", "?"),
            )


def _source_families(
    config: Mapping[str, Any],
    table: Mapping[str, Any],
    entries: list[dict[str, Any]],
    profile: Profile | None,
    sources: SourceFacts,
) -> Callable[[str], str | None]:
    """The family of each column of `table` that a gate can read, None where no fact gives it."""
    by_name = {c.get("name"): c for c in entries}
    derived = {
        op.get("column")
        for op in table.get("transforms") or []
        if isinstance(op, Mapping) and op.get("op") == "derive"
    }

    def family_of(column: str) -> str | None:
        if column in derived:
            return None
        shape = source_column_shape(
            config,
            table.get("name", "?"),
            column,
            by_name.get(column),
            profile=profile,
            sources=sources,
        )
        return _FAMILY_OF_SHAPE.get(shape)

    return family_of
