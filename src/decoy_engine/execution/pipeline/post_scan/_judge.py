"""One table, judged by the column checks while the route still holds what it masked.

The route hands over the table it masked (typed, after its own transforms and the rows the render
dropped) and what it returned. Nothing of the source is kept or written: the result holds counts,
rates and schemas, and the report is put together from results later (`run_post_mask_judged`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.config import post_scan_integrity_requested
from decoy_engine.declared_casting import source_texts, text_columns
from decoy_engine.execution.pipeline.post_scan._distribution import DistributionState
from decoy_engine.execution.pipeline.post_scan._kept import KeptState
from decoy_engine.execution.pipeline.post_scan._sources import batches_null_free
from decoy_engine.execution.pipeline.post_scan._suite import suite_frames, unmasked
from decoy_engine.profiling import passes_through
from decoy_engine.safe_output import safe_error_type
from decoy_engine.verification.postmask import TypedRun, from_table
from decoy_engine.verification.postmask._judge_frames import judge_frames
from decoy_engine.verification.postmask._table_facts import NOT_JUDGED, TableResult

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
            kept=rows.rows_of_table(name, view, removed, known, partial(batches_null_free, view)),
            typed=TypedRun({name: removed}, texts, {name: spelled.get(name, ())}),
            distribution=distribution(name, view),
            models=models,
        )
    except Exception as exc:
        if passes_through(exc):
            raise
        failed = safe_error_type(exc).value
        return TableResult.failure(failed)


class JudgedTables:
    """The results of the tables a route judged while it held their sources, and the walk over
    the tables of the executed plan that puts them into a report. A route calls `begin` before
    its first table: from then on every mask table needs a result, or the report fails by name."""

    def __init__(
        self,
        *,
        config: Mapping[str, Any],
        rows: KeptState,
        kinds: Mapping[str, str],
        detectors: Any,
        distribution: DistributionState | None,
        deferred: Callable[[], bool],
        scratch: Callable[[], Path],
        cast_run: Callable[[], Any],
    ) -> None:
        self._config, self._rows, self._kinds = config, rows, kinds
        self._detectors, self._distribution = detectors, distribution
        self._deferred, self._scratch, self._cast_run = deferred, scratch, cast_run
        self._integrity = post_scan_integrity_requested(config)
        self.results: dict[str, TableResult] = {}
        self.active = False

    def begin(self) -> bool:
        self.active = self._integrity and not self._deferred()
        return self.active

    def judge(
        self,
        table: str,
        src: pa.Table,
        out: pa.Table,
        kept: Sequence[int] | None,
        removed: Sequence[int],
    ) -> None:
        """`judge_one` for `table`, when a route is judging; the result is kept by name."""
        if not self.active:
            return
        cast_run = self._cast_run()
        self.results[table] = judge_one(
            table,
            src,
            out,
            kept=kept,
            removed=removed,
            config=self._config,
            rows=self._rows,
            cast_run=cast_run,
            known=[n for n, kind in self._kinds.items() if kind == "mask"],
            distribution=self._distribution_of,
            scratch=self._scratch(),
            models=self._detectors is not None,
        )
        if cast_run is not None:
            cast_run.release_table(table)  # the judged table's raw rows are not needed again

    def judge_resident(
        self,
        outputs: Mapping[str, pa.Table],
        sources: Mapping[str, Any],
        removed: Mapping[str, Collection[int]],
    ) -> None:
        """`judge` for each mask table of a route that holds every source and output resident:
        `sources` are the tables as masked, `removed` the output rows the run took out after
        masking. A table with no resident source gets no result, and blocks by name."""
        for name, kind in self._kinds.items():
            src, out = sources.get(name), outputs.get(name)
            if kind == "mask" and isinstance(src, pa.Table) and out is not None:
                self.judge(name, src, out, None, sorted(removed.get(name, ())))

    def walk(self, outputs: Collection[str]) -> dict[str, TableResult]:
        """One result for each mask table of the executed plan: its own, or a named failure when
        it has none or the run returned no output for it."""
        return {
            n: r if (r := self.results.get(n)) is not None and n in outputs else _NOT_JUDGED()
            for n, kind in self._kinds.items()
            if kind == "mask"
        }

    def _distribution_of(self, name: str, view: Any) -> Any:
        if self._distribution is None:
            return None
        return self._distribution.build(self._config, [name], lambda _n: view)


def _NOT_JUDGED() -> TableResult:  # noqa: N802 - reads as the constant it names
    return TableResult.failure(NOT_JUDGED)
