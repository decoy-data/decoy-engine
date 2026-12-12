"""Own-row counts for the row-level leak check, taken once from the delivered cells.

The leak check asks, per faker and date_shift column, how many rows kept their own source cell.
A handler cannot answer that: a later writer (a joint_mask, another composite) may overwrite the
column after it ran. So the counts are taken here, after the last writer, by comparing each
column's delivered cells with its own source cells by row position. A handler only narrows the
rows to compare (`StrategyContext.record_own_rows`: a `when:` selection, a date column's usable
rows). Counts only; no cell value is kept.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.internal.cell_identity import CellNotComparableError, identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError

# The strategies whose columns the leakage scan checks row by row (its `_LEAK_MODE` row modes).
OWN_ROW_STRATEGIES = frozenset({"faker", "date_shift"})


def final_own_row_counts(
    plan: Any,
    selection: Mapping[tuple[str, str], Any],
    sources: Mapping[str, pa.Table],
    outputs: Mapping[str, pa.Table],
) -> dict[tuple[str, str], tuple[int, int]]:
    """`(compared, identical)` per declared faker or date_shift column, from the final outputs.

    A column the identity rule cannot read books nothing, so the scan reports it as not checked
    instead of passing it. `selection` holds each column's compared rows (absent = every row).
    """
    counts: dict[tuple[str, str], tuple[int, int]] = {}
    for table, table_seed in plan.seed_envelope.per_table:
        src, out = sources.get(table), outputs.get(table)
        if src is None or out is None:
            continue
        for column, seed in table_seed.per_column:
            if seed.strategy not in OWN_ROW_STRATEGIES:
                continue
            if column not in src.column_names or column not in out.column_names:
                continue
            before, after = src.column(column), out.column(column)
            rows = selection.get((table, column))
            if rows is not None:
                take = pa.array(np.flatnonzero(rows))
                before, after = before.take(take), after.take(take)
            try:
                facts = identity_facts(before, after)
            except (CellNotComparableError, UnreadableCellError, ValueError, pa.ArrowException):
                continue
            counts[(table, column)] = (facts.comparable, facts.identical)
    return counts
