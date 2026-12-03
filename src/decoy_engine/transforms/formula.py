import ast
import hashlib
import random
from collections.abc import Sequence
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.expressions import make_mask_globals, parse_formula, safe_eval
from decoy_engine.transforms.derived import failure_reason, failure_text


class FormulaStrategy:
    """Transform existing column values via a Python expression.

    Single-mode evaluator (F0 of the formula consolidation): every formula
    is a Python expression. Users who want template-style ``"Hello {x}""
    substitution write ``f"Hello {x}"`` themselves -- that's already Python.

    Per-row scope (built via
    :func:`decoy_engine.expressions.make_mask_globals` per formula):
      - ``value`` -- the current cell's original content.
      - ``re``, ``str``, ``int``, ``float``, ``bool``, ``len``, ``round``,
        ``abs``, ``min``, ``max`` -- common utilities.
      - ``randint``, ``choice``, ``random`` -- bound to a per-formula
        ``random.Random`` instance (QA-1 M21 closure, 2026-06-01). Two
        formula strategies in the same mask job no longer share
        module-global RNG state; column B's output is a pure function
        of (formula text, the column's deterministic seed) and no
        longer depends on column A's execution order.

    Cross-column ``references: [...]`` is NOT supported on the mask side
    yet; that lands in the F1 tier of plans/2026-05-08-formula-expansion.md.
    Generate's formula already supports references via the post-pass
    evaluator.

    All eval() calls route through
    :func:`decoy_engine.expressions.safe_eval`.

    A missing, blank or unusable formula raises before any row is read; the column is never
    passed through. A failing row raises ``mask_formula_evaluation_failed`` naming the table,
    column and global row number and a fixed reason word, never the cell or the formula text.
    """

    @staticmethod
    def prepare(rule: dict[str, Any]) -> tuple[str, ast.Expression]:
        """The formula text and its parsed tree, or a refusal before any row is read.

        ``apply`` and the handler's ``preflight`` both call this, so a missing or unusable
        formula is refused whatever a ``when:`` gate selects.
        """
        col_name = rule.get("column", "unnamed")
        expr = rule.get("formula")
        if not isinstance(expr, str) or not expr.strip():
            raise ExecutionError(
                code=reasons.runtime.MASK_FORMULA_MISSING,
                message=f"mask column {col_name!r} has no formula; nothing was masked.",
            )
        tree = parse_formula(expr)
        if tree is None:
            raise ExecutionError(
                code=reasons.runtime.MASK_FORMULA_INVALID,
                message=(
                    f"the formula of mask column {col_name!r} does not parse or uses syntax "
                    "the evaluator cannot run; nothing was masked."
                ),
            )
        return expr, tree

    def apply(
        self,
        column: pd.Series,
        rule: dict[str, Any],
        *,
        table: str | None = None,
        row_numbers: Sequence[int] | None = None,
    ) -> pd.Series:
        """Run the rule's formula on each non-null cell.

        ``row_numbers`` holds the full-table row number of each cell, in order, for the error
        text; without it the position in *column* is named.
        """
        col_name = rule.get("column", "unnamed")
        expr, tree = self.prepare(rule)
        # QA-1-followup M21 (2026-06-01): per-formula Random instance.
        # Seed comes from the formula text + column name so the same
        # formula on the same column produces byte-identical output
        # across runs (deterministic), but two different formulas in
        # the same job no longer share module-global RNG state.
        seed_material = f"{col_name}|{expr}".encode()
        formula_seed = int(hashlib.sha256(seed_material).hexdigest()[:16], 16)
        rng = random.Random(formula_seed)
        scope = make_mask_globals(rng)
        position = -1

        def run_cell(v: Any) -> Any:
            nonlocal position
            position += 1
            if pd.isna(v):
                return v
            reason: str | None = None
            try:
                return safe_eval(expr, scope, {"value": v}, previously_parsed=tree.body)
            except Exception as exc:
                # The exception can carry the cell (`int("abc")`): keep only its fixed reason word.
                reason = failure_reason(exc)
            # Raised after the `except` block closes, so nothing is chained.
            row = position if row_numbers is None else int(row_numbers[position])
            raise ExecutionError(
                code=reasons.runtime.MASK_FORMULA_EVALUATION_FAILED,
                message=failure_text(
                    "mask formula", table=table, column=col_name, row_index=row, reason=reason
                ),
            )

        return column.apply(run_cell)
