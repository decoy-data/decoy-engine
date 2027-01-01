"""derived_aggregate column-level strategy (SP-10b / P5.S.derived_aggregate).

Computes an aggregate (sum / mean / min / max / count) over a named source
column and fills every row of the target column with the resulting scalar.
This is the intra-table variant: source and target are in the same table.
The FK-driven cross-table variant (`from_table` and `via`) is built too; see docs/strategies.md.

Pattern: SQL aggregate functions (SUM/AVG/MIN/MAX/COUNT) with pandas Series
(ISO/IEC 9075-1; pandas 2.x Apache-2.0). See: https://pandas.pydata.org/docs

Methodology:
  Aggregate semantics follow the SQL standard (ISO/IEC 9075-1, General
  Concepts, clause on set functions). Null handling follows the SQL rule:
  NULLs are excluded from SUM / AVG / MIN / MAX; COUNT counts non-null
  rows only. pandas Series.sum / .mean / .min / .max / .count with default
  skipna=True implements this exactly.

Security design:
  The operator set is a CLOSED enumeration (AGGREGATE_OPS). Only the five
  listed op names can construct a valid DerivedAggregateConfig.  Any other
  value raises PlanCompileError at config-parse time, before any DataFrame
  is touched. There is no eval() or exec() in this module.

Determinism:
  Same input column -> same scalar aggregate on every run. No RNG involved.
  The strategy is fully deterministic.

Privacy note on min / max:
  sum, mean, and count produce aggregate scalars with no individual-row
  signal. min and max return an actual extremal value from the source
  column, broadcast to every row. That broadcast value is a real data
  point from the source column; an operator must not assume that min or
  max hides individual data. _technique_class.py classifies
  derived_aggregate as pseudonymisation for this reason (the conservative
  assumption per Art 4(5) GDPR). Only sum, mean, and count are
  unambiguously non-individual-level aggregates.

Validation timing:
  op + column: config-parse time (DerivedAggregateConfig.from_dict).
  column-ref existence: plan-compile time (check_derived_aggregate_refs
  in plan/_checks.py, called in compile_plan + run_config_only_checks).
  Validation never mutates (per engine rule).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine._config_text import Problem, Refusal, config_refusal, config_root_position
from decoy_engine.contracts.value_kind import (
    BOOL,
    DECIMAL,
    FLOAT,
    INTEGER,
    NULL,
    TEMPORAL,
    decoded,
    kind_of_values,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.safe_output import SafeText
from decoy_engine.transforms.option_lists import refuse_wrong_options

# Type alias for the already-generated column snapshot passed through the
# synthesize layer. Keys are column names; values are the generated value lists.
_GeneratedSnapshot = dict[str, list[Any]]

# Closed enumeration of allowed aggregate operations.
# Any op name outside this set raises PlanCompileError at config-parse time.
AGGREGATE_OPS: frozenset[str] = frozenset({"sum", "mean", "min", "max", "count"})

# What each operation takes, by the kinds of the values it is handed. Over text a sum joins the
# values and a minimum compares their characters. `count` takes every kind.
_NUMBERS = frozenset({INTEGER, FLOAT, DECIMAL, BOOL, NULL})
_KINDS_TAKEN: dict[str, frozenset[str]] = {
    "sum": _NUMBERS,
    "mean": _NUMBERS,
    "min": _NUMBERS | {TEMPORAL},
    "max": _NUMBERS | {TEMPORAL},
}


class DeclaredDates(list[Any]):
    """The values of a generated column whose declared result is a date. They may be text; `min`
    and `max` take them as they are, and `sum` and `mean` refuse them."""


def aggregate_takes(op: str, kinds: frozenset[str]) -> bool:
    """Whether `op` calculates over a column that holds `kinds` (`value_kind.kind_of_values`)."""
    taken = _KINDS_TAKEN.get(op)
    return taken is None or kinds <= taken


def aggregate_refusal(refusal: Refusal, column: str) -> PlanCompileError:
    """The refusal of an aggregate over `column`, at the place `refusal` names. No value."""
    return refusal_error(
        reasons.plan.DERIVED_AGGREGATE_NEEDS_TYPE,
        refusal,
        text=SafeText.const(
            "sum and mean need a column of numbers, and min and max also take dates. Declare the "
            "type of the source column: `logical_type: integer` with `parse_format: {id: "
            "integer/ascii/v1}` (in .decoy `as integer`), or `as decimal`, for min and max also "
            "`as date`. A generated column has to come from a number generator, such as "
            "`sequence` or `pyint`, or declare `output_type: int` or `decimal(n)`."
        ),
        reference=column,
    )


@dataclass(frozen=True)
class DerivedAggregateConfig:
    """Configuration for a derived_aggregate column.

    Attributes:
        op:     The aggregate function to apply. One of sum / mean / min /
                max / count.
        column: Name of the source column in the same table to aggregate.
                Must exist at plan-compile time (check_derived_aggregate_refs).
    """

    op: str
    column: str

    @classmethod
    def from_dict(cls, cfg: dict[str, Any]) -> DerivedAggregateConfig:
        """Parse and validate a derived_aggregate config dict.

        op and column are validated at parse time. Column-ref existence is
        validated at plan-compile time via check_derived_aggregate_refs.

        Args:
            cfg: Config dict with required keys ``op`` and ``column``.

        Raises:
            PlanCompileError: ``op`` is missing or not in AGGREGATE_OPS.
            PlanCompileError: ``column`` is missing or empty.
        """
        op = cfg.get("op")
        if not op:
            raise PlanCompileError(
                code=reasons.plan.DERIVED_AGGREGATE_OP_MISSING,
                path="provider_config.op",
                message=(
                    "'op' is required for the derived_aggregate strategy. "
                    f"Allowed values: {sorted(AGGREGATE_OPS)!r}."
                ),
            )
        op = str(op)
        if op not in AGGREGATE_OPS:
            raise PlanCompileError(
                code=reasons.plan.DERIVED_AGGREGATE_OP_INVALID,
                path="provider_config.op",
                message=(f"'op' must be one of {sorted(AGGREGATE_OPS)!r}; got {op!r}."),
            )

        refuse_wrong_options("derived_aggregate", cfg, "column")
        return cls(op=op, column=cfg["column"])


def generate_derived_aggregate_column(
    col: dict[str, Any],
    n: int,
    generated: _GeneratedSnapshot,
) -> list[Any]:
    """Compute an aggregate over an already-generated sibling and fill n rows.

    Pattern: SQL aggregate functions (SUM/AVG/MIN/MAX/COUNT) with pandas Series
    (ISO/IEC 9075-1; pandas 2.x Apache-2.0). See: https://pandas.pydata.org/docs

    Called from ``generation.synthesize._generate_column`` for generate-kind
    ``derived_aggregate`` columns. Reads the source column values from
    ``generated`` (sibling columns declared before this one) and returns a
    list of ``n`` copies of the aggregate scalar.

    Args:
        col:       Column config dict with ``op`` and ``column`` keys.
        n:         Number of rows to generate.
        generated: Mapping of already-generated sibling column values.

    Returns:
        A list of ``n`` copies of the aggregate scalar.
    """
    config = DerivedAggregateConfig.from_dict(
        {"op": col.get("op", ""), "column": col.get("column", "")}
    )
    source_values = generated.get(config.column, [])
    series = pd.Series(source_values, dtype=object)
    scalar = apply_derived_aggregate(config, series, dates=isinstance(source_values, DeclaredDates))
    return [scalar] * n


def apply_derived_aggregate(
    config: DerivedAggregateConfig, series: pd.Series, *, dates: bool = False
) -> Any:
    """Compute the aggregate scalar from *series* per config.op.

    Pattern: SQL aggregate functions (ISO/IEC 9075-1) via pandas Series
    (pandas 2.x, Apache-2.0; https://pandas.pydata.org/docs).

    NULLs are excluded from all aggregates (skipna=True, matching the SQL
    rule that NULLs are ignored by set functions). count returns an int;
    sum / mean / min / max return float or the native dtype of the series.

    Args:
        config: Parsed DerivedAggregateConfig with the op and source column.
        series: The source column as a pandas Series.
        dates: The column is declared to hold dates, whatever form its values have.

    Returns:
        The aggregate scalar (float, int, or native dtype).
    """
    op = config.op
    kinds_of_column = frozenset({TEMPORAL}) if dates else kind_of_values(series)
    if op != "count" and not aggregate_takes(op, kinds_of_column):
        at = config_root_position("provider_config", "column")
        raise aggregate_refusal(config_refusal(at, Problem.WRONG_TYPE), config.column)
    if op == "count":  # non-null values, as SQL COUNT(col)
        return int(series.count())
    # The values that are there, decoded. A column with none gives what pandas gives for it.
    values = decoded(series)
    present = values.dropna()
    if len(present):
        values = present
        if op == "sum" and kinds_of_column <= {INTEGER, BOOL}:
            return _exact_total(values, config.column)
    if op == "sum":
        return values.sum(skipna=True)
    if op == "mean":
        return values.mean(skipna=True)
    return values.min(skipna=True) if op == "min" else values.max(skipna=True)


def _exact_total(values: pd.Series, column: str) -> int:
    """The sum of whole numbers, exact. A total no 64-bit integer holds is refused: an unsigned
    source may fill the unsigned range, any other the signed one."""
    total = sum(int(value) for value in values.tolist())
    unsigned = getattr(values.dtype, "kind", "O") == "u"
    low, high = (0, 2**64 - 1) if unsigned else (-(2**63), 2**63 - 1)
    if low <= total <= high:
        return total
    at = config_root_position("provider_config", "column")
    raise refusal_error(
        reasons.plan.DERIVED_AGGREGATE_TOTAL_OUT_OF_RANGE,
        config_refusal(at, Problem.TOO_LARGE),
        text=SafeText.const(
            "The sum of the column is past the range of a 64-bit integer. Declare the source "
            "column as a decimal, or sum fewer rows."
        ),
        reference=column,
    )
