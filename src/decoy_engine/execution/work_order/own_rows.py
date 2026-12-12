"""Own-row counting for the faker handlers: what the row-level leak check later reads.

Split from `_when_gate` to keep that module in budget. Counts only; no cell value is kept.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.internal.cell_identity import CellNotComparableError, identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import StrategyContext


def _book_own_rows(ctx: StrategyContext, column: str, compared: int, identical: int) -> None:
    """Add own-row counts to the context; a hand-built test double without the hook books none."""
    book = getattr(ctx, "record_own_row", None)
    if book is not None:
        book(column, compared, identical)


def _faker_source_cells(df: pd.DataFrame, column: str, ctx: StrategyContext) -> Any:
    """The column's source cells before a faker run: exact Arrow integers when the frame widened
    them, else a copy of the frame column. None when the column is not in the frame."""
    if column not in df.columns:
        return None
    exact = getattr(ctx, "exact_int_sources", {}).get((getattr(ctx, "current_table", ""), column))
    if exact is not None and len(exact) == len(df):
        return exact
    return df[column].copy()


def _record_faker_own_rows(
    ctx: StrategyContext,
    column: str,
    before: Any,
    after: pd.DataFrame,
    positions: np.ndarray[Any, Any] | None,
) -> None:
    """Book the faker rows whose masked cell equals their own source cell (counts only).

    Runs on the rows the strategy ran on (the `when:` selection), before any declared-cast
    rendering. A cell the identity rule cannot read books nothing, so the scan reports the column
    as not checked instead of passing it.
    """
    if before is None or column not in after.columns:
        return
    if positions is None:
        src, out = before, after[column]
    else:
        take = pa.array(positions) if isinstance(before, pa.ChunkedArray) else positions
        src = before.take(take) if isinstance(before, pa.ChunkedArray) else before.iloc[take]
        out = after[column].iloc[positions]
    try:
        facts = identity_facts(src, out)
    except (CellNotComparableError, UnreadableCellError, ValueError, pa.ArrowException):
        return
    _book_own_rows(ctx, column, facts.comparable, facts.identical)


def run_composite_booked(
    handler: Any, df: pd.DataFrame, node: Any, ctx: StrategyContext
) -> tuple[pd.DataFrame, list[Any]]:
    """Run a composite bundle and book own-row counts for each member column it delivers.

    The bundle writes its members in place, so each member's source cells are captured before
    the run. The leakage scan reads the counts as it does for a scalar faker.
    """
    before = {c: _faker_source_cells(df, c, ctx) for c in node.columns}
    out, warnings = handler.run(df, node, ctx)
    for column, cells in before.items():
        _record_faker_own_rows(ctx, column, cells, out, None)
    return out, warnings
