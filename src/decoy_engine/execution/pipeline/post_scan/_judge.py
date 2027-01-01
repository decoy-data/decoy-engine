"""One table, judged by the column checks while the route still holds what it masked.

The route hands over the table it masked (typed, after its own transforms and the rows the render
dropped) and what it returned. Nothing of the source is kept or written: the result holds counts,
rates and schemas, and the report is put together from results later (`run_post_mask_judged`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.declared_casting import source_texts, text_columns
from decoy_engine.execution.pipeline.post_scan._kept import KeptState
from decoy_engine.execution.pipeline.post_scan._suite import suite_frames, unmasked
from decoy_engine.profiling import passes_through
from decoy_engine.safe_output import safe_error_type
from decoy_engine.verification.postmask import TypedRun, from_table
from decoy_engine.verification.postmask._table_facts import TableResult
from decoy_engine.verification.postmask.runner import judge_frames

if TYPE_CHECKING:
    from decoy_engine.verification.postmask.distribution import DistributionInput


def judge_one(
    name: str,
    src: pa.Table,
    out: pa.Table,
    *,
    kept: Sequence[int] | None,
    removed: Sequence[int],
    config: Mapping[str, Any],
    rows: KeptState,
    cast_run: Any,
    known: Collection[str],
    distribution: Callable[[str, Any], DistributionInput | None],
    scratch: Path,
    models: bool,
) -> TableResult:
    """`src` (the table as it was cast and masked; `kept` the rows the render did not drop) beside
    `out` (what the route returned, less the `removed` rows of it, which are positions of `out`
    before that removal). A table that cannot be judged keeps the failure's class name, which
    fails the report, never a clean pass."""
    try:
        typed_rows = src if kept is None else src.take(pa.array(kept, pa.int64()))
        view = from_table(name, typed_rows)
        texts = {} if cast_run is None else source_texts(cast_run, name)
        spelled = {} if cast_run is None else text_columns(cast_run, unmasked(config))
        frames = suite_frames({name: typed_rows}, {name: out}, [name], lambda held: held)
        return judge_frames(
            name,
            frames[0][name],
            frames[1][name],
            dict(config),
            scratch=scratch,
            kept=rows.rows_of_table(name, view, removed, known),
            typed=TypedRun({name: removed}, texts, {name: spelled.get(name, ())}),
            distribution=distribution(name, view),
            models=models,
        )
    except Exception as exc:
        if passes_through(exc):
            raise
        failed = safe_error_type(exc).value
        return TableResult(failed=failed, problem=failed)
