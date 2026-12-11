"""Row-level identity for the leakage scan: which rows count, and how a cell is read.

A faker or date_shift column is compared row by row. Three rules keep that honest:

- Only rows the strategy was meant to change are compared. A row the `when:` predicate leaves
  out, or a date on a declared `preserve_values` sentinel, stays unchanged on purpose. The
  predicate and the sentinel decision are the ones the run used (`execution._when_gate`,
  `verification.postmask._date_sentinels`), not copies.
- A typed source against rendered output text is read the way the output was rendered
  (`declared_casting._source_view.source_as_output`), so a kept date is not hidden by its
  rendering. The sampled evidence filter uses the same function.

Messages built from this module carry counts only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.plan._types import ColumnSeed


def eligible_rows(
    seed: ColumnSeed, source: pa.Table, column: str, cfg: Mapping[str, Any]
) -> np.ndarray[Any, Any]:
    """Which source rows the strategy was meant to change (True = compared)."""
    keep = np.ones(source.num_rows, dtype=bool)
    if seed.when is not None and source.num_rows:
        keep &= _when_mask(seed, source, column)
    if seed.strategy == "date_shift" and source.num_rows:
        from decoy_engine.transforms.date_preserve import has_preserve_values
        from decoy_engine.verification.postmask._date_sentinels import DeclaredSentinels

        if has_preserve_values(cfg):
            keep &= ~DeclaredSentinels("date_shift", cfg).mask(source.column(column))
    return keep


def _when_mask(seed: ColumnSeed, source: pa.Table, column: str) -> np.ndarray[Any, Any]:
    from decoy_engine.execution._when_gate import _eval_predicate
    from decoy_engine.expressions._when_parser import parse_when_cached, when_column_refs

    expression = seed.when or ""
    reads = [r.column for r in when_column_refs(parse_when_cached(expression))]
    names = [c for c in dict.fromkeys(reads) if c in source.column_names]
    frame = source.select(names).to_pandas()
    mask = _eval_predicate(frame, expression, seed.strategy, column=column)
    return np.asarray(mask.fillna(False).to_numpy(dtype=bool))


def filter_column(col: Any, keep: np.ndarray[Any, Any]) -> Any:
    return col.filter(pa.array(keep))
