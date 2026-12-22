"""formula strategy (engine-v2 S9): user-defined safe-eval transform.

V1 carryover (S9 spec §4 row 10: "out-of-scope for S9 to expand"). The
safe-eval logic is REUSED from V1 `transforms/formula.FormulaStrategy` rather
than reimplemented (reimplementing a security-sensitive eval is exactly the
risk the reuse rule avoids). A formula with no draw function is a pure function of the cell and
reads no key. One that names `randint`, `choice`, `random` or `gauss` is keyed: each cell seeds
from the mask key, the namespace (the written one, else `mask.formula`) and the bytes of its source
value, so one value gets one draw in every row, order, chunk and table. The expression
comes from `provider_config["formula"]`;
nulls pass through (V1 contract). A missing, blank or unusable formula is refused before any row
is read, as the plan check refuses it at compile; the column is never passed through.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine.execution._adapter import StrategyContext, StrategyOption, provider_config_to_dict
from decoy_engine.execution._positional_keys import row_positions
from decoy_engine.expressions import formula_draws
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.exact_values import column_array
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.transforms.formula import FormulaStrategy, formula_namespace

_V1_FORMULA = FormulaStrategy()


class FormulaStrategyHandler:
    """Apply a user-defined expression to each value (V1 safe-eval reused)."""

    name: str = "formula"
    namespace_required: bool = False
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = ()
    offer_in_wizard: bool = False

    def preflight(self, plan: ColumnSeed, ctx: StrategyContext) -> None:
        """Refuse a missing or unusable formula before the `when:` gate, so a gate that selects
        no row cannot let the column through unmasked."""
        cfg = provider_config_to_dict(plan.provider_config)
        _V1_FORMULA.prepare({"formula": cfg.get("formula"), "column": "unnamed"})

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        cfg = provider_config_to_dict(plan.provider_config)
        rule = {"formula": cfg.get("formula"), "column": column}
        # The global row number of each row only names a failing row (gate and chunk offset applied).
        numbers = row_positions(
            ctx.row_offset,
            len(df),
            ctx.gate_positions,
            code=reasons.runtime.CHUNKED_ROW_OFFSET_OUT_OF_DOMAIN,
        )
        prepared = _V1_FORMULA.prepare(rule)
        tree = prepared[1]
        keyed: dict[str, Any] = {}
        if formula_draws(tree):
            keyed = {"draw_key": ctx.mask_key, "namespace": formula_namespace(plan.namespace)}
        # Stored positionally from the built column: a Series would align on the label and the
        # expression's integers could be re-inferred as floats beside a null.
        df[column] = column_array(
            _V1_FORMULA.apply(
                df[column],
                rule,
                table=ctx.current_table,
                row_numbers=numbers.tolist(),
                prepared=prepared,
                **keyed,
            )
        )
        return df, []
