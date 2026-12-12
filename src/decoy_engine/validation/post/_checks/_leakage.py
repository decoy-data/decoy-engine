"""leakage scan (engine-v2 S10): the masked output does not expose the source.

The leak contract differs by strategy class (Dennis S10 B1 fix):

- SUBSTITUTION strategies (hash, faker, fpe, redact, truncate, date_shift,
  bucketize, formula, composite, FK-resolved) replace a value with a NEW one, so
  any source value reappearing in the output is genuine leakage -> set-membership
  check, HARD fail.
- VALUE-REUSE strategies (shuffle, categorical) legitimately re-emit source values
  (a shuffle is a permutation; categorical re-emits a category), so set-membership
  is meaningless for them. The meaningful privacy property is POSITIONAL: a row
  that did not move (output[i] == source[i]) is a fixed point. Fixed points are
  expected to be rare and are a WARNING, never a hard fail (a documented
  fixed-point allowance).

ROW-LEVEL strategies (faker, date_shift) draw from a small shared domain (names, cities,
zips, a +-30 day window), so a masked value often equals some OTHER row's source value without
leaking anything. They are judged row by row (owner decision 2026-12-11) on counts the execution
recorded where the strategy ran (`ExecutionResult.own_row_counts`), over the rows it was meant to
change, so this scan never re-derives which rows those were or how a cell was rendered:

- faker: own-row matches above the same 0.02 ratio `validators/_leak_check.py` uses fail.
- date_shift: a zero shift is allowed (its range includes 0); only a column where no eligible row
  moved (at least 3 eligible rows, none shifted) fails.
- A row-level column with no recorded counts fails as "not checked", never as clean.

The comparison mode of each strategy is one declared choice, `_LEAK_MODE` below.

passthrough is excluded entirely (its output equals the source by design). Every
warning carries only a COUNT, never the value, so the manifest never echoes PII.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.declared_casting._output_view import render_like_output
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.cell_identity import CellNotComparableError, identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.validation.post._scan import (
    ScanContext,
    ScanOutcome,
    column_values,
    masked_columns,
)
from decoy_engine.validators._leak_check import (
    DEFAULT_MAX_IDENTICAL_RATIO,
    identical_ratio_exceeds,
)

_NAME = "leakage"
# Strategies whose output re-emits source values by design; set-membership leakage
# is wrong for them (it would flag every row), so they get a positional check.
_VALUE_REUSE_STRATEGIES = frozenset({"shuffle", "categorical"})
# Fewest compared rows before "no row moved" counts as a failure; below it, equality is chance.
_NO_MOVE_MIN_ROWS = 3


class _Mode(Enum):
    VALUE_SET = "value_set"  # any source value in the output is a leak
    ROW_EQUAL = "row_equal"  # own-row matches above the shared ratio are a leak
    ROW_EQUAL_ALLOW_ZERO = "row_equal_allow_zero"  # equal rows fine; fail only if none moved


# Strategy -> comparison mode. A strategy not listed uses the value-set check.
_LEAK_MODE: dict[str, _Mode] = {
    "faker": _Mode.ROW_EQUAL,
    "date_shift": _Mode.ROW_EQUAL_ALLOW_ZERO,
}


def _row_leaks(mode: _Mode, compared: int, identical: int) -> int:
    """Leaking rows under a row-level mode, from the counts recorded at execution."""
    if mode is _Mode.ROW_EQUAL_ALLOW_ZERO:
        return identical if identical == compared >= _NO_MOVE_MIN_ROWS else 0
    exceeds = identical_ratio_exceeds(identical, compared, DEFAULT_MAX_IDENTICAL_RATIO)
    return identical if exceeds else 0


def _positional_counts(
    plan: Any, src_table: pa.Table, out_table: pa.Table, table: str, column: str
) -> tuple[int, int] | None:
    """`(comparable, identical)` of one column read by position, or None when it cannot be."""
    if column not in src_table.column_names or column not in out_table.column_names:
        return None
    # The published cell is the source cell written by the column's declared output format.
    src = render_like_output(plan, table, column, src_table.column(column))
    out = out_table.column(column)
    if src.type != out.type or len(src) != len(out):
        return None
    try:
        facts = identity_facts(src, out)
    except (CellNotComparableError, UnreadableCellError, ValueError, pa.ArrowException):
        return None
    return facts.comparable, facts.identical


def run_leakage(ctx: ScanContext) -> ScanOutcome:
    failed = False
    warnings: list[QualityWarning] = []
    fk_children = {
        (edge.child_table, col)
        for edge in ctx.relationship_graph.edges
        for col in edge.child_columns
    }
    for table_name, col_name, strategy in masked_columns(ctx.plan):
        if strategy == "passthrough":
            continue  # passthrough output == source by design; not a leak
        out_table = ctx.outputs.get(table_name)
        src_table = ctx.sources.get(table_name)
        if out_table is None or src_table is None:
            continue
        mode = _LEAK_MODE.get(strategy, _Mode.VALUE_SET)
        if mode is not _Mode.VALUE_SET:
            if (table_name, col_name) in fk_children:
                # Its values come from the parent's masked key map, so no handler counted it:
                # compare it position by position against the row-aligned source.
                aligned = (ctx.aligned_sources or {}).get(table_name, src_table)
                counts = _positional_counts(ctx.plan, aligned, out_table, table_name, col_name)
                if counts is None:
                    failed = True
                    warnings.append(
                        QualityWarning(
                            code=reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED,
                            provider=strategy,
                            column=col_name,
                            detail={"table": table_name, "reason": "fk_child_not_comparable"},
                        )
                    )
                    continue
            else:
                counts = ctx.own_row_counts.get((table_name, col_name))
            if counts is None:
                failed = True
                warnings.append(
                    QualityWarning(
                        code=reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED,
                        provider=strategy,
                        column=col_name,
                        detail={"table": table_name, "reason": "no_own_row_counts"},
                    )
                )
                continue
            leaked_rows = _row_leaks(mode, *counts)
            if leaked_rows:
                failed = True
                warnings.append(
                    QualityWarning(
                        code=reasons.warning.SOURCE_VALUE_LEAK,
                        provider=strategy,
                        column=col_name,
                        detail={"table": table_name, "leaked_count": leaked_rows},
                    )
                )
            continue
        out_vals = column_values(out_table, col_name)
        src_vals = column_values(src_table, col_name)

        if strategy in _VALUE_REUSE_STRATEGIES:
            # Positional fixed-point check: a value-reuse strategy is expected to
            # re-emit source values, so only a row that did NOT move is notable.
            # Rare self-maps warn (documented allowance); never a hard fail.
            if len(out_vals) != len(src_vals):
                continue
            fixed_points = sum(
                1
                for out_v, src_v in zip(out_vals, src_vals, strict=True)
                if out_v is not None and src_v is not None and out_v == src_v
            )
            if fixed_points:
                warnings.append(
                    QualityWarning(
                        code=reasons.warning.VALUE_REUSE_FIXED_POINT,
                        provider=strategy,
                        column=col_name,
                        detail={"table": table_name, "fixed_point_count": fixed_points},
                    )
                )
            continue

        # Value-set strategy: any source value in the output is genuine leakage.
        source_values = {v for v in src_vals if v is not None}
        if not source_values:
            continue
        leaked = {v for v in out_vals if v is not None and v in source_values}
        if leaked:
            failed = True
            warnings.append(
                QualityWarning(
                    code=reasons.warning.SOURCE_VALUE_LEAK,
                    provider=strategy,
                    column=col_name,
                    detail={"table": table_name, "leaked_count": len(leaked)},
                )
            )
    return ScanOutcome(name=_NAME, failed=failed, warnings=tuple(warnings))
