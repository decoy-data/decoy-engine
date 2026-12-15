"""What one kernel step returns, and the helpers that name the backend it ran.

`StepResult.backend` is the witness: the step that ran a kernel names its own backend here and
every caller copies it, so nothing derives a backend from a plan, an admission or a parameter
type. `_operator_step` builds every `StepResult` (a sentry pins that); this module only holds
the type and the small backend rules so the step module stays under its size goal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine.execution._operator_registry import (
    ARROW_PYTHON,
    RUST_COMPANION,
    RUST_POOL_SELECT,
)

if TYPE_CHECKING:
    from decoy_engine.execution.native._crypto_ext import FpeRowError


__all__ = ["StepResult", "arrow_backend", "companion_if_rows", "derive_result", "text_backend"]


@dataclass(frozen=True)
class StepResult:
    # A text strategy may hand back several pieces (a ChunkedArray) when its output would not fit
    # one 32-bit-offset array; every consumer takes either.
    out: pa.Array | pa.ChunkedArray
    # The backend this step itself ran, named here and copied by every caller; nothing derives
    # one from a plan, an admission or a parameter type. None: nothing was observed (zero rows,
    # no row selected, or an unkeyed transform that makes no claim).
    backend: str | None
    # Batch-local positions of non-null date_shift or bucket_perturb values that did not parse.
    format_error_positions: tuple[int, ...] = ()
    # text_mask's per-detector sub-floor counts for THIS batch/chunk, built by the handler
    # OUTSIDE `mask_cell`. The unified route sums them across a column's batches into one warning;
    # the chunked route builds one warning per chunk. `None` for every other operator.
    text_mask_notices: dict[str, int] | None = None
    # The compiled FF1 kernel's per-row failures, DISTINCT from `format_error_positions`:
    # date_shift survives-and-reports a format error, fpe fail-closed KILLS on the first one
    # (C6a plan §3d). Each route maps a non-empty set to a `StrategyError` via `_fpe_route`.
    fpe_errors: tuple[FpeRowError, ...] = ()
    # D1c: rows this batch emitted unchanged because they matched `preserve_values` (a count,
    # never a value). Zero for every column that does not opt in.
    preserved_rows: int = 0
    top_code_counts: tuple[int, int] | None = None  # (over, under) of this batch or chunk
    selected: bool = True  # False: a `when:` selected no row, so the kernel was never asked
    # A keyed step that made no compiled call (zero rows, nothing selected, nothing parseable).
    idle: bool = False
    # A pool selection ran, which the route's `pool_select_calls` counts apart from the backend.
    pool_selected: bool = False

    @property
    def ran(self) -> bool:
        """Whether a compiled kernel did the work."""
        return self.backend in (RUST_COMPANION, RUST_POOL_SELECT)


def arrow_backend(source: pa.Array | pa.ChunkedArray) -> str | None:
    """Arrow work in Python ran over the rows it was given; no rows, nothing ran."""
    return ARROW_PYTHON if len(source) > 0 else None


def text_backend(source: pa.Array | pa.ChunkedArray, spliced: bool) -> str | None:
    """The span kernel when it spliced a cell; otherwise the oracle's cell path in Python."""
    return RUST_COMPANION if spliced else arrow_backend(source)


def companion_if_rows(out: pa.Array, source: pa.Array | pa.ChunkedArray) -> StepResult:
    if len(source) > 0:
        return StepResult(out, RUST_COMPANION)
    return StepResult(out, None, idle=True)


def derive_result(
    out: pa.Array,
    derive_calls: list[int],
    positions: tuple[int, ...] = (),
    *,
    preserved_rows: int = 0,
) -> StepResult:
    """A kernel that reports its own compiled calls: none means it ran idle in Python."""
    if sum(derive_calls) > 0:
        return StepResult(out, RUST_COMPANION, positions, preserved_rows=preserved_rows)
    return StepResult(out, arrow_backend(out), positions, preserved_rows=preserved_rows, idle=True)
