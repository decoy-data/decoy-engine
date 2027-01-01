"""The source of the frame checks, lined up with the output: without the rows the run removed
after masking, and with the text a typed column was written as."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.internal.cell_identity import IdentityFacts, IdentityFailure
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.verification.postmask._column_facts import compare_or_failure


def _stayed(rows: int, removed: Collection[int]) -> np.ndarray:
    keep = np.ones(rows, dtype=bool)
    keep[list(removed)] = False
    return keep


def kept_rows(
    frames: Mapping[str, Any], removed: Mapping[str, Collection[int]], outputs: Mapping[str, Any]
) -> dict[str, Any]:
    """`frames` without the removed rows, so each source row stands beside its output row. A
    table whose count the removals do not explain is left as it is: it is then reported as one
    that cannot be paired."""
    lined_up = dict(frames)
    for name, rows in removed.items():
        frame = frames.get(name)
        if frame is not None and rows and name in outputs:
            if len(frame) - len(rows) == len(outputs[name]):
                lined_up[name] = frame[_stayed(len(frame), rows)]
    return lined_up


def kept_text(
    texts: Mapping[str, pa.Table],
    removed: Mapping[str, Collection[int]],
    table: str,
    column: str,
    rows: int,
) -> pa.Array | None:
    """The source text of `column` for the `rows` that stayed, or None where none was kept."""
    held = texts.get(table)
    if held is None or column not in held.column_names:
        return None
    gone = removed.get(table)
    if gone and held.num_rows - len(gone) == rows:
        held = held.filter(pa.array(_stayed(held.num_rows, gone)))
    return held.column(column).combine_chunks() if held.num_rows == rows else None


def with_text(
    facts: IdentityFacts | IdentityFailure, text: pa.Array | None, out: Any
) -> IdentityFacts | IdentityFailure:
    """`facts`, or the comparison with the source text where that finds more of the column
    unchanged: a mask that does not fire can also leave it as it was written."""
    first = (
        next((cell for cell in out if not is_null_cell(cell)), None) if text is not None else None
    )
    if not isinstance(first, str) or isinstance(facts, IdentityFailure):
        return facts
    as_text = compare_or_failure(text, out)
    if isinstance(as_text, IdentityFailure):
        return facts
    return max(facts, as_text, key=lambda found: (found.all_same, found.identical))
