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
leaking anything. They are compared row by row (owner decision 2026-12-11): output[i] equal to
source[i] is the leak, above the same 0.02 ratio validators/_leak_check.py uses (one shared helper). date_shift allows a zero shift (its range includes 0), so a kept date is not
a leak; only a column where no row moved at all (every compared row equal) fails.

The comparison mode of each strategy is one declared choice, `_LEAK_MODE` below.

passthrough is excluded entirely (its output equals the source by design). Every
warning carries only a COUNT, never the value, so the manifest never echoes PII.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.declared_casting._source_view import source_as_output
from decoy_engine.errors import ValidatorStateError
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.cell_identity import identity_facts
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.validation.post._row_identity import eligible_rows, filter_column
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


def _row_leaks(
    mode: _Mode,
    plan: Any,
    seed: ColumnSeed,
    table: str,
    column: str,
    out_table: pa.Table,
    src_table: pa.Table,
) -> int:
    """Count of leaking rows under a row-level mode, over the rows meant to change.

    Raises:
        ValidatorStateError: the aligned source and the output differ in length, which the
            alignment should have removed; the scan fails rather than read it as clean.
    """
    if column not in src_table.column_names or column not in out_table.column_names:
        return 0  # a column one side does not have is skipped, as the value-set check skips it
    if src_table.num_rows != out_table.num_rows:
        raise ValidatorStateError(
            code=reasons.runtime.VALIDATOR_SOURCE_PAIRING_MISMATCH,
            message=f"the source rows for table {table!r} do not line up with its output rows.",
        )
    cfg = dict(seed.provider_config)
    keep = eligible_rows(seed, src_table, column, cfg)
    out_col = out_table.column(column)
    src_col = source_as_output(
        plan, table, column, src_table.column(column), out_col.type, cfg.get("date_format")
    )
    src = filter_column(src_col, keep)
    out = filter_column(out_col, keep)
    facts = identity_facts(src, out)
    if mode is _Mode.ROW_EQUAL_ALLOW_ZERO:
        moved_none = facts.identical == facts.comparable >= _NO_MOVE_MIN_ROWS
        return facts.identical if moved_none else 0
    exceeds = identical_ratio_exceeds(
        facts.identical, facts.comparable, DEFAULT_MAX_IDENTICAL_RATIO
    )
    return facts.identical if exceeds else 0


def run_leakage(ctx: ScanContext) -> ScanOutcome:
    failed = False
    warnings: list[QualityWarning] = []
    seeds = {
        (t, c): seed
        for t, table_seed in ctx.plan.seed_envelope.per_table
        for c, seed in table_seed.per_column
    }
    # Row-level modes read the row-aligned source; the value-set check reads the full one.
    aligned = ctx.aligned_sources if ctx.aligned_sources is not None else ctx.sources
    for table_name, col_name, strategy in masked_columns(ctx.plan):
        if strategy == "passthrough":
            continue  # passthrough output == source by design; not a leak
        out_table = ctx.outputs.get(table_name)
        src_table = ctx.sources.get(table_name)
        if out_table is None or src_table is None:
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

        mode = _LEAK_MODE.get(strategy, _Mode.VALUE_SET)
        if mode is not _Mode.VALUE_SET:
            seed = seeds.get((table_name, col_name))
            aligned_src = aligned.get(table_name)
            if seed is None or aligned_src is None:
                continue
            leaked_rows = _row_leaks(
                mode, ctx.plan, seed, table_name, col_name, out_table, aligned_src
            )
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
