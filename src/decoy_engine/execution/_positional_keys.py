"""The dense uint64 key column for a position-keyed draw.

A position-keyed strategy draws for local row `i` the index kernel's draw for the canonical
integer `row_offset + i`. The offset domain is `[0, 2**64 - 1]`, which int64 cannot hold, so
the keys are a no-null `uint64` array. Categorical and Faker share this so the two cannot
disagree on the domain check or the dtype. The (table, column) draw identity lives here too.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.execution._errors import StrategyError
from decoy_engine.generation.pool import GenerationError

_UINT64_MAX = 2**64 - 1


def row_positions(
    row_offset: int, n: int, gate_positions: np.ndarray[Any, Any] | None, *, code: str
) -> np.ndarray[Any, Any]:
    """The full-table row number of each of this call's `n` rows, as a no-null `uint64` array.

    Without a `when:` gate the rows are contiguous: `row_offset .. row_offset + n - 1`. Under a
    gate the handler is given the selected subset, so the true row of local row `i` is
    `row_offset + gate_positions[i]` (the gate's frame-local positions, C8-iii-d). Keying on this
    instead of the match ordinal makes a selected row's draw independent of the predicate.
    """
    if gate_positions is not None:
        if len(gate_positions) != n:
            raise GenerationError(
                code=code,
                message=f"gate positions ({len(gate_positions)}) do not match row count ({n})",
            )
        base = np.asarray(gate_positions, dtype=np.uint64)
        hi = int(row_offset) + (int(base.max()) if n else 0)
        if row_offset < 0 or (n and hi > _UINT64_MAX):
            raise GenerationError(
                code=code,
                message=f"gated row {hi} leaves the uint64 position domain",
            )
        return np.uint64(row_offset) + base
    if row_offset < 0 or (n and row_offset + n - 1 > _UINT64_MAX):
        raise GenerationError(
            code=code,
            message=f"rows [{row_offset}, {row_offset + n}) leave the uint64 position domain",
        )
    return np.uint64(row_offset) + np.arange(n, dtype=np.uint64)


def positional_key_array(
    row_offset: int,
    n: int,
    *,
    code: str,
    gate_positions: np.ndarray[Any, Any] | None = None,
) -> pa.Array:
    """`uint64` key column for a positional draw, full-table-numbered (see `row_positions`)."""
    return pa.array(row_positions(row_offset, n, gate_positions, code=code), pa.uint64())


__all__ = ["positional_key_array", "row_positions"]


def column_draw_identity(table: str, column: str, rule: int | None = None) -> str:
    """`<len>:<table>/<len>:<column>`, the (table, column) identity a table-keyed draw binds.

    Names are unrestricted strings, so a plain `table/column` join would let table `a/b` +
    column `c` collide with table `a` + column `b/c`; the length prefixes rule that out. A nested
    rule adds a `/rule:<index>` suffix after the framed column. The framed column ends the
    identity of a plain column, so no column name can read as a rule suffix."""
    base = f"{len(table)}:{table}/{len(column)}:{column}"
    return base if rule is None else f"{base}/rule:{rule}"


def rule_bound_namespace(ctx: Any, namespace: str) -> str:
    """The namespace a position-keyed draw uses: the configured one, framed with the nested rule.

    Two rules of one nested column inherit the column's namespace and draw on the same leaf
    ordinals, so a position-keyed draw (shuffle, positional Faker, positional categorical) would
    run in lockstep. The rule index is a separate framed component, never joined into a name. The
    single form and a plain column (no rule) keep the namespace unchanged."""
    rule = getattr(ctx, "nested_rule_index", None)
    return namespace if rule is None else f"{len(namespace)}:{namespace}/rule:{rule}"


def draw_column(ctx: Any, column: str) -> str:
    """The column a draw is keyed on: the outer column when running as a nested child.

    `getattr` because a handler may be given a minimal context that predates the field."""
    return str(getattr(ctx, "nested_outer_column", "") or column)


def context_draw_identity(ctx: Any, column: str, *, strategy: str) -> str:
    """`column_draw_identity` of the context's table, `draw_column` and nested rule, failing closed.

    An unstamped table would key every same-named column of every table on one draw, so an
    empty `current_table` raises instead. The code predates the second caller and keeps its
    Faker-era name; `strategy` on the error says which handler hit it."""
    table = getattr(ctx, "current_table", "")
    if not table:
        raise StrategyError(
            code=reasons.runtime.FAKER_POSITIONAL_TABLE_UNKNOWN,
            strategy=strategy,
            message=(
                f"column {name_repr(column)}: {strategy} keys its draw on the table and column, but the "
                "strategy context carries no current table. Every dispatch path stamps it; a "
                "caller that does not must set it."
            ),
        )
    rule = getattr(ctx, "nested_rule_index", None)
    return column_draw_identity(table, draw_column(ctx, column), rule)
