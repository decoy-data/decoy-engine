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
leaking anything. They are judged row by row (owner decision 2026-12-11) on counts this scan takes
itself, from the delivered rows and their own source rows. Which rows count is decided here, from
the plan and the aligned source (`_row_scope`):

- a column with a `when` gate is "not checked" (reason `when_gated`): a warning, never a failure,
  as the shipped `leak_check_skip_when` policy treats it;
- a `date_shift` column's declared `preserve_values` rows are left out (they are kept on purpose);
- every other column compares all its rows.


- faker: own-row matches above the same 0.02 ratio `validators/_leak_check.py` uses fail.
- date_shift: a zero shift is allowed (its range includes 0); only a column where no eligible row
  moved (at least 3 eligible rows, none shifted) fails.
- A row-level column the scan cannot compare (not an unreadable gate) fails as "not checked",
  never as clean.

The comparison mode of each strategy is one declared choice, `ROW_LEVEL` (`internal/row_level_leak.py`).

passthrough is excluded entirely (its output equals the source by design). Every
warning carries only a COUNT, never the value, so the manifest never echoes PII.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.declared_casting._output_view import render_like_output
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.cell_identity import CellNotComparableError, identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.row_level_leak import ROW_LEVEL, LeakMode
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.transforms.date_preserve import date_domain_from_config, has_preserve_values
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


def _row_leaks(mode: LeakMode, compared: int, identical: int) -> int:
    """Leaking rows under a row-level mode, from the counts of the compared rows."""
    if mode is LeakMode.ROW_EQUAL_ALLOW_ZERO:
        return identical if identical == compared >= _NO_MOVE_MIN_ROWS else 0
    exceeds = identical_ratio_exceeds(identical, compared, DEFAULT_MAX_IDENTICAL_RATIO)
    return identical if exceeds else 0


@dataclass(frozen=True)
class _NotChecked:
    """A row-level column this scan does not judge, with the reason it reports."""

    reason: str


def _sentinel_rows(strategy: str, config: dict[str, Any], col: Any) -> np.ndarray[Any, Any]:
    """Which rows of the source column sit on a declared `preserve_values` date."""
    arr = col.combine_chunks() if isinstance(col, pa.ChunkedArray) else col
    if len(arr) == arr.null_count:
        return np.zeros(len(arr), dtype=bool)
    typed = pa.types.is_date(arr.type) or pa.types.is_timestamp(arr.type)
    domain = date_domain_from_config(
        config, strategy=strategy, shape=ColumnShape.DATE if typed else None
    )
    return domain.sentinel_mask(pd.Series(arr.to_pylist(), dtype=object))


def _row_scope(
    strategy: str, seed: ColumnSeed | None, src_col: Any
) -> np.ndarray[Any, Any] | _NotChecked | None:
    """Which rows of a row-level column the scan compares.

    None means every row; a bool array keeps the rows to compare; `_NotChecked` skips the column.
    """
    if seed is None:
        return None
    if seed.when:
        return _NotChecked("when_gated")
    if strategy != "date_shift":
        return None
    config = dict(seed.provider_config)
    try:
        if not has_preserve_values(config):
            return None
        return ~_sentinel_rows(strategy, config, src_col)
    except (ValueError, TypeError, pa.ArrowException):
        return _NotChecked("sentinels_unreadable")


def _positional_counts(
    plan: Any,
    src_table: pa.Table,
    out_table: pa.Table,
    table: str,
    column: str,
    *,
    keep: Any = None,
    same_type: bool = False,
) -> tuple[int, int] | None:
    """`(comparable, identical)` of one column read by position, or None when it cannot be.

    `keep` is a bool mask of the rows to compare, read from the raw source column (None: every
    row). A mask of another length than the output is refused.
    """
    if column not in src_table.column_names or column not in out_table.column_names:
        return None
    # The published cell is the source cell written by the column's declared output format.
    raw = src_table.column(column)
    src = render_like_output(plan, table, column, raw)
    out = out_table.column(column)
    if (same_type and src.type != out.type) or len(src) != len(out):
        return None
    if keep is not None:
        if len(keep) != len(out):
            return None
        take = pa.array(np.flatnonzero(keep))
        src, out = src.take(take), out.take(take)
    try:
        facts = identity_facts(src, out)
    except (CellNotComparableError, UnreadableCellError, ValueError, pa.ArrowException):
        return None
    return facts.comparable, facts.identical


def _not_checked(strategy: str, table: str, column: str, reason: str) -> QualityWarning:
    return QualityWarning(
        code=reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED,
        provider=strategy,
        column=column,
        detail={"table": table, "reason": reason},
    )


def run_leakage(ctx: ScanContext) -> ScanOutcome:
    failed = False
    warnings: list[QualityWarning] = []
    fk_children = {
        (edge.child_table, col)
        for edge in ctx.relationship_graph.edges
        for col in edge.child_columns
    }
    seeds = {
        (table_name, col_name): seed
        for table_name, table_seed in ctx.plan.seed_envelope.per_table
        for col_name, seed in table_seed.per_column
    }
    for table_name, col_name, strategy in masked_columns(ctx.plan):
        if strategy == "passthrough":
            continue  # passthrough output == source by design; not a leak
        out_table = ctx.outputs.get(table_name)
        src_table = ctx.sources.get(table_name)
        if out_table is None or src_table is None:
            continue
        mode = ROW_LEVEL.get(strategy, LeakMode.VALUE_SET)
        if mode is not LeakMode.VALUE_SET:
            is_fk_child = (table_name, col_name) in fk_children
            # The output and its row-aligned source are the same rows.
            aligned = (ctx.aligned_sources or {}).get(table_name, src_table)
            scope = None
            if not is_fk_child and col_name in aligned.column_names:
                scope = _row_scope(
                    strategy, seeds.get((table_name, col_name)), aligned.column(col_name)
                )
            if isinstance(scope, _NotChecked):
                warnings.append(_not_checked(strategy, table_name, col_name, scope.reason))
                continue
            counts = _positional_counts(
                ctx.plan,
                aligned,
                out_table,
                table_name,
                col_name,
                keep=scope,
                same_type=is_fk_child,
            )
            if counts is None:
                failed = True
                reason = "fk_child_not_comparable" if is_fk_child else "not_comparable"
                warnings.append(_not_checked(strategy, table_name, col_name, reason))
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
