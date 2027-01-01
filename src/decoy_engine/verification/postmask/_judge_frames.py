"""One table judged while its source is alive: `judge_frames`, the per-table step of
`run_post_mask`. Its result holds counts, rates and schemas, never a cell."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from decoy_engine.profiling import MEMORY_LIMIT, passes_through
from decoy_engine.verification.postmask import runner
from decoy_engine.verification.postmask._contracts import output_contracts
from decoy_engine.verification.postmask._date_sentinels import declared_sentinels
from decoy_engine.verification.postmask._kept import Column, KeptRows
from decoy_engine.verification.postmask._lineup import TypedRun, as_written
from decoy_engine.verification.postmask._table_facts import (
    NOT_JUDGED,
    TableResult,
    distribution_rows,
    table_facts,
    without_rows_to_read,
)
from decoy_engine.verification.postmask.distribution import DistributionInput


def judge_frames(
    name: str,
    source: pd.DataFrame,
    output: pd.DataFrame,
    config: Mapping[str, Any],
    *,
    scratch: Path,
    kept: Mapping[Column, KeptRows],
    typed: TypedRun,
    distribution: DistributionInput | None = None,
    models: bool = False,
) -> TableResult:
    """One typed table judged while its source is alive, as `run_post_mask` would judge it."""
    declared = declared_sentinels(config)
    contracts = output_contracts(config)
    outputs = {name: output}
    compared, lined, problem = as_written({name: source}, outputs, typed, declared)
    sources, published, failed = runner._frame_tables(dict(lined), outputs, declared, contracts)
    table = published.get(name)
    if table is None:
        return TableResult.failure(failed.get(name) or problem or NOT_JUDGED)
    result = table_facts(
        name,
        sources.get(name),
        table,
        config,
        kept=kept,
        subset=runner._frame_subset(compared, outputs, declared, contracts),
        scratch=scratch,
        memory_limit=MEMORY_LIMIT,
        distribution=distribution,
        column_facts=runner.column_facts,
    )
    found = {} if result.facts is None else {name: result.facts}
    rows = distribution_rows(
        distribution,
        published,
        found,
        {name: result.failed} if result.failed else {},
        {},
        scratch=scratch,
        memory_limit=MEMORY_LIMIT,
    )
    if result.facts is None or result.failed is not None:
        return TableResult.failure(result.failed or NOT_JUDGED)
    return TableResult.complete(
        result.facts,
        output=without_rows_to_read(table) or table,
        source=without_rows_to_read(sources.get(name)),
        left=result.left,
        distribution=rows or (),
        masks=_output_masks(kept) if models else {},
        problem=problem,
    )


def _output_masks(kept: Mapping[Column, KeptRows]) -> dict[Column, KeptRows]:
    """The rows each column leaves, as masks over the output alone, made while the source is
    alive. A column whose masks cannot be made is judged in full by the model pass."""
    made: dict[Column, KeptRows] = {}
    for column, rows in kept.items():
        if rows.masks is None:
            continue
        try:
            made[column] = KeptRows.of(*rows.masks())
        except Exception as exc:
            if passes_through(exc):
                raise
    return made
