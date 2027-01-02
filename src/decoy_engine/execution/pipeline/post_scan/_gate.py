"""The post-scan gate: one check of a run's outputs before they become visible (plan 4.5).

Declared keys are measured over Arrow batches by `check_keys`. The column suite runs through
`run_post_mask` only when `post_scan.integrity` asks for it, so a run that only declares
relationships is never scanned for findings it did not opt in to. `post_scan_verdict` decides and a
block raises `PostScanBlockedError` after every `except` block has closed, so its chain is empty.
A coded engine error from a part propagates unchanged; any other keeps only its class name,
because a reader or DuckDB message can quote key values.

`execute_route` binds one gate per run (`bind_gate`); a route that holds its outputs resident
runs it before it commits, and `observed_commit` refuses a commit while a required gate has not
run. `settle` runs it over the returned outputs when no route did, and stamps its report on the
result.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import pyarrow as pa

from decoy_engine import fileaccess
from decoy_engine.config import (
    RelationshipConfig,
    parse_relationship_config,
    post_scan_gate_applies,
    post_scan_integrity_requested,
    post_scan_ner_findings,
    post_scan_output_readable,
    post_scan_sink_kind,
)
from decoy_engine.declared_casting import keep_source_texts
from decoy_engine.execution._chunked_input import SourceFacts
from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution.out_of_core import resolve_ooc_memory_limit
from decoy_engine.execution.pipeline._stream import relationships_within
from decoy_engine.execution.pipeline.post_scan._distribution import (
    DistributionState,
    refuse_transformed_integrity,
)
from decoy_engine.execution.pipeline.post_scan._judge import JudgedTables
from decoy_engine.execution.pipeline.post_scan._kept import KeptState
from decoy_engine.execution.pipeline.post_scan._sources import GateSources
from decoy_engine.execution.pipeline.post_scan._suite import (
    openers_of,
    suite_frames,
    suite_tables,
    unmasked,
)
from decoy_engine.execution.pipeline.post_scan._written import WrittenKeys, staged_copy
from decoy_engine.internal.memory_limit import require_megabytes
from decoy_engine.profile import LazySource
from decoy_engine.profiling import MEMORY_LIMIT, passes_through
from decoy_engine.safe_output import safe_error_type
from decoy_engine.verification.postmask import (
    SCHEMA_VERSION,
    KeyResult,
    PostScanBlockedError,
    PostScanVerdict,
    TypedRun,
    blocked_error,
    check_keys,
    from_staged,
    from_table,
    key_columns,
    keys_report,
    post_scan_verdict,
    raise_if_ner_blocked,
    run_post_mask,
    run_post_mask_tables,
    with_memory_marker,
)

if TYPE_CHECKING:
    from decoy_engine.fileaccess._scratch import StageScratch
    from decoy_engine.plan.column_access import TableWrites
    from decoy_engine.profiling.model_pack import DetectorSet
    from decoy_engine.verification.postmask import TableBatches
    from decoy_engine.verification.postmask.distribution import DistributionInput

__all__ = ["PostScanGate"]

# `pass_failed_with` when the commit is reached and a required gate never ran.
_NOT_RUN: Final = "PostScanGateNotRun"

# `pass_failed_with` when a mask table was output and nothing it could be compared with was held.
_NO_SOURCE: Final = "post_scan_table_without_a_source"


# Below this cap DuckDB's hash join fails to pin a block even at 100k keys.
_FLOOR_MB: Final = 128


class PostScanGate:
    """One run's gate. `ran` is set once a check completes; every later call is a no-op. After a
    run, `report` is the value-free report and `verdict` the decision on it."""

    def __init__(
        self,
        config: Mapping[str, Any],
        *,
        budget_bytes: int | None = None,
        source_facts: Mapping[str, SourceFacts] | None = None,
        deferred: bool = False,
        sources: Mapping[str, pa.Table | LazySource] | None = None,
        detectors: DetectorSet | None = None,
        writes: Mapping[str, TableWrites] | None = None,
        streamed: frozenset[str] | None = None,
        collected: bool | Callable[[], bool] = False,
        registry: Any = None,
        table_kinds: Mapping[str, str] | None = None,
    ) -> None:
        self._table_kinds = table_kinds or {}
        self._integrity = post_scan_integrity_requested(config)
        self._streamed = streamed  # a narrowed `stream` run checks only its own tables' keys
        self._collected = collected if callable(collected) else lambda: collected
        self.required = post_scan_gate_applies(config)
        # Post-scan models loaded strictly at run start; they read resident outputs only.
        self._detectors = detectors
        self._writes = writes  # the run's writer query; None makes the runner compute it
        # True on a route whose inputs or output the gate cannot read back yet: the run is then
        # checked report-only, as before the gate, and says so on its result.
        self.deferred = deferred and self.required
        # A commit to a sink the gate cannot read back: delivered unchecked, deferred, said so.
        self.output_unreadable = False
        self.ran = False
        self._blocked: PostScanBlockedError | None = None  # the verdict, when it blocked
        self.report: dict[str, Any] | None = None
        self.verdict: PostScanVerdict | None = None
        self._config = config
        self._budget_bytes = budget_bytes
        # Key columns of parent rows quarantine removed, in memory only: such a child is no orphan.
        self._quarantined: dict[tuple[str, tuple[str, ...]], list[pa.Table]] = {}
        # The caller's inputs, re-read by a commit with no resident output.
        self._sources = sources or {}
        # Writes that carry row values (the quarantine file), held until the verdict passes.
        self.held: list[Callable[[], None]] = []
        # Key and cast columns of each table only the route reads, copied once to scratch Parquet.
        self._teed: dict[str, LazySource] = {}
        # What every check compares an output with. The footer facts of each lazy input before
        # any read make a re-read refuse a changed file.
        self._source_side = GateSources(self._sources, self._teed, source_facts or {})
        self._scratch = ExitStack()
        self._stage: StageScratch | None = None  # the stage's one arena, opened on first use
        self._scratch_root: Path | None = None  # the tee's child of it
        self._children = 0
        self._written: WrittenKeys | None = None
        self._distribution = DistributionState.for_run(config)
        self._kept = KeptState(config, registry)
        # The tables a moved route judges while it holds their sources; once it says so, a mask
        # table without a result is a blocking reason, not a skipped table.
        self._tables = JudgedTables(
            config=config,
            rows=self._kept,
            kinds=self._table_kinds,
            detectors=detectors,
            distribution=self._distribution,
            deferred=lambda: self.deferred,
            scratch=lambda: self._child("columns"),
            cast_run=lambda: self._source_side.cast_run,
        )

    @property
    def suite_runs(self) -> bool:
        """A deferred gate that still checks, report-only, and so can still block."""
        return self.deferred and post_scan_integrity_requested(self._config)

    @property
    def memory_limit(self) -> str:
        """The key scan's DuckDB cap: its own fixed cap or the run's budget share, whichever is
        less, never below the working floor. The scan spills to its scratch directory past it."""
        budget = resolve_ooc_memory_limit(self._budget_bytes).memory_limit
        capped = min(MEMORY_LIMIT, budget, key=require_megabytes)
        return f"{max(_FLOOR_MB, require_megabytes(capped))}MB"

    def run_resident(
        self,
        outputs: Mapping[str, pa.Table],
        sources: Mapping[str, pa.Table | LazySource],
        table_kinds: Mapping[str, str],
    ) -> None:
        """Check resident outputs against their sources (resident or lazy, re-read in batches);
        raise if the verdict blocks."""
        if self._settled() or not self.required:
            return
        if self.deferred:
            self._report_only(outputs, sources, table_kinds)
            return
        written_as_it_went = not all(name in outputs for name in table_kinds)
        if written_as_it_went and not (self._tables.active and self._collected()):
            return  # the route wrote to a sink as it went; the commit reads the staged files
        suite = None
        if post_scan_integrity_requested(self._config):

            def suite(keys: tuple[KeyResult, ...]) -> dict[str, Any]:
                if self._tables.active:
                    return self._suite_from_results(outputs, keys)
                # The typed read runs here, under `_decide`'s handler: a failure's text can
                # hold a cell, so only its class leaves the gate.
                masked = suite_tables(outputs, sources, table_kinds)
                typed = self._source_side.resident(sources, masked)
                report = self._column_suite(outputs, typed, table_kinds, keys)
                if self._lacks_source(outputs, masked):
                    report["pass_failed_with"] = report.get("pass_failed_with") or _NO_SOURCE
                return report

        views = {name: from_table(name, table) for name, table in outputs.items()}
        self._decide(views, sources, suite)

    def _settled(self) -> bool:
        """Whether a verdict was taken. A second call gets the same answer: a block raises again,
        a pass is a no-op."""
        if self._blocked is not None:
            raise self._blocked
        return self.ran

    def verdict_before_seal(self, outputs: Mapping[str, pa.Table], sink: Any = None) -> None:
        """The verdict, taken before the run seals its quarantine file, so a block leaves nothing
        sealed: on resident `outputs`, or else on the tables the route staged in `sink`, which it
        has written by now. The commit reuses it."""
        if self._settled():
            return
        if outputs:
            self.run_resident(outputs, self._sources, self._table_kinds)
        elif sink is not None:
            self.before_commit(sink)

    def _decide(
        self,
        outputs: Mapping[str, TableBatches],
        sources: Mapping[str, pa.Table | LazySource],
        suite: Callable[[tuple[KeyResult, ...]], dict[str, Any]] | None,
    ) -> None:
        failed: str | None = None
        keys: tuple[KeyResult, ...] = ()
        try:
            keys = self._keys(outputs, sources)
        except Exception as exc:
            if passes_through(exc):
                raise
            failed = safe_error_type(exc).value
        report: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
        if suite is not None:
            try:
                report = suite(keys)
            except Exception as exc:
                if passes_through(exc):
                    raise
                failed = failed or safe_error_type(exc).value
        report["keys"] = keys_report(keys)
        with_memory_marker(report, keys)
        if failed:
            report["pass_failed_with"] = failed
        verdict = post_scan_verdict(report, ner_findings=post_scan_ner_findings(self._config))
        report["verdict"] = verdict.as_dict()
        self.report, self.verdict, self.ran = report, verdict, True
        self._blocked = blocked_error(report, verdict)
        if self._blocked is not None:
            raise self._blocked

    def tee_reader(self) -> Callable[[str, pa.Table], None] | None:
        """The callback the route's loader resolution tells each read it takes from a loader or
        through transforms. It copies the key and cast columns of each declared key table, as
        the route read them, into scratch, so the gate's baseline is what the route masked and
        no read is repeated. `None` when no check will use it."""
        if not self.required or self.deferred:
            return None
        wanted = key_columns(self._relationships())

        def tee(name: str, table: pa.Table) -> None:
            if name in wanted and name not in self._teed:
                self._tee(name, table, wanted[name])

        return tee

    def _tee(self, name: str, table: pa.Table, columns: tuple[str, ...]) -> None:
        cast = self._source_side.cast_run
        if cast is not None and name in cast.tables():
            columns = (*columns, *cast.declared_columns(name))
        if self._scratch_root is None:
            self._scratch_root = self._child("tee")
        path = self._scratch_root / f"t{len(self._teed):04d}.parquet"
        self._teed[name] = staged_copy(path, table, columns)

    def _child(self, name: str) -> Path:
        """A private directory for one producer, under the stage's arena. The arena is opened on
        the first call and closed with the gate, so a run that never needs scratch makes none."""
        if self._stage is None:
            self._stage = self._scratch.enter_context(fileaccess.stage_scratch(win32_stand_in=True))
        self._children += 1
        return fileaccess.stage_child(self._stage, f"{name}-{self._children:04d}")

    def close(self) -> None:
        """Remove the stage's scratch: the tee's files and every producer's directory."""
        self._scratch.close()

    def _lacks_source(self, outputs: Collection[str], masked: Collection[str]) -> bool:
        """Whether a mask table the run output has no source to be compared with. Only a gate that
        is deferred, and says so on the result, checks nothing by design."""
        if self.deferred:
            return False
        return any(n not in masked for n in outputs if self._table_kinds.get(n, "mask") == "mask")

    def judges_tables(self) -> bool:
        """A route that judges each table while it holds its source (`judge_collected`) says so
        before its first table: from then on every mask table needs a result. Whether it does."""
        return self._tables.begin()

    def judge_resident(
        self,
        outputs: Mapping[str, pa.Table],
        sources: Mapping[str, Any],
        removed: Mapping[str, Collection[int]],
    ) -> None:
        """`judge_collected` for each mask table of a route that holds every source resident."""
        self._tables.judge_resident(outputs, sources, removed)

    def judge_collected(
        self,
        table: str,
        src: pa.Table,
        out: pa.Table,
        kept: Sequence[int] | None,
        removed: Sequence[int],
    ) -> None:
        """Judge `table` now, while the route holds `src`: the table as it masked it (`kept`: its
        rows the render did not drop) and `out` (less the `removed` rows of it). The route drops
        `src` after this call; the gate keeps counts and rates only."""
        self._tables.judge(table, src, out, kept, removed)

    def _suite_from_results(
        self, outputs: Mapping[str, Any], keys: tuple[KeyResult, ...]
    ) -> dict[str, Any]:
        """The column suite of a run whose tables were judged one by one: the report is put
        together from the results, with a named failure for each table that has none."""
        walked = self._tables.walk(outputs)
        frames = None
        if self._detectors is not None:
            # The model passes read resident outputs; a staged output is never one of them.
            names = [
                n
                for n, r in walked.items()
                if r.failed is None and isinstance(outputs[n], pa.Table)
            ]
            frames = suite_frames(outputs, outputs, names, lambda held: held)[1]
        return run_post_mask(
            {},
            frames or {},
            config=dict(self._config),
            detectors=self._detectors,
            keys=keys,
            distribution=self._distribution_input([], {}),
            writes=self._writes,
            _scratch=self._child("columns"),
            _judged=walked,
        )

    def attach_cast_run(self, cast_run: Any) -> None:
        """The run's declared casting: it types a re-read and keeps the checks' source text."""
        self._source_side.cast_run = cast_run
        if post_scan_integrity_requested(self._config) and not self.deferred:
            keep_source_texts(cast_run, unmasked(self._config), chunks=self._collected)

    def _report_only(
        self,
        outputs: Mapping[str, pa.Table],
        sources: Mapping[str, pa.Table | LazySource],
        table_kinds: Mapping[str, str],
    ) -> None:
        """The check a deferred route gets: the column suite over the mask tables the run still
        holds, reported and blocking only through the NER predicate (`ner_findings: fail`, which
        is never report-only). Declared keys alone get no check yet. A suite that cannot run is
        reported by class name with a blocking verdict, never as a clean pass."""
        wanted = post_scan_integrity_requested(self._config)
        masked = suite_tables(outputs, sources, table_kinds) if wanted else []
        if not masked and not (wanted and self._lacks_source(outputs, masked)):
            self.ran = True
            return
        try:
            sources = self._source_side.resident(sources, masked)
            report = run_post_mask(
                *suite_frames(sources, outputs, masked, self._source_side.table),
                config=dict(self._config),
                detectors=self._detectors,
                writes=self._writes,
                _kept=self._kept.rows(masked, sources, self._source_side),
                **self._source_side.baseline(self._kept.removed(), unmasked(self._config)),
            )
        except Exception as exc:
            if passes_through(exc):
                raise
            failed = safe_error_type(exc).value
            report = {"schema_version": SCHEMA_VERSION, "pass_failed_with": failed}
        if self._lacks_source(outputs, masked):
            report["pass_failed_with"] = report.get("pass_failed_with") or _NO_SOURCE
        ner_findings = post_scan_ner_findings(self._config)
        verdict = post_scan_verdict(report, ner_findings=ner_findings)
        report["verdict"] = verdict.as_dict()
        self.report, self.verdict, self.ran = report, verdict, True
        raise_if_ner_blocked(report, ner_findings=ner_findings)

    def note_quarantined(self, table: str, rows: pa.Table, removed: Collection[int]) -> None:
        """Record the declared parent keys of `rows` (a table before quarantine filtered it) at
        the `removed` row indices."""
        self._kept.note_removed(table, removed)
        if self._distribution is not None and not self.deferred:
            self._distribution.note_quarantined(table, removed)
        if not self.required or self.deferred or not removed:
            return
        for rel in self._relationships():
            columns = tuple(rel.parent.columns)
            if rel.parent.table == table and set(columns) <= set(rows.column_names):
                taken = rows.select(list(columns)).take(sorted(removed))
                self._quarantined.setdefault((table, columns), []).append(taken)

    def _relationships(self) -> list[RelationshipConfig]:
        return relationships_within(
            [
                parse_relationship_config(raw, prefix=f"relationship {n} is invalid")
                for n, raw in enumerate(self._config.get("relationships") or ())
            ],
            self._streamed,
        )

    def watch_writes(self) -> WrittenKeys:
        """The observer that keeps the key columns the run writes, judged at commit."""
        self._written = WrittenKeys(key_columns(self._relationships()), self._child("written"))
        self._scratch.callback(self._written.close)  # runs before the directory is removed
        return self._written

    def before_commit(self, sink: Any) -> None:
        """A required gate that has not run judges the kept written keys, or reads the sink's
        staged files back, before anything is published. A sink that asks for the check and has
        no kept keys is refused. Any other sink it cannot read (a foreign class, never trusted)
        is deferred. With no sink (the post-condition after the route) it refuses."""
        if self._settled() or not self.required:
            return
        if self._written is not None:
            self._decide(self._written.views(), self._sources, None)
            return
        WrittenKeys.refuse_if_asked(sink)
        if sink is not None and not post_scan_output_readable(post_scan_sink_kind(sink)):
            # Flagged even when the route already deferred the gate, so the warning is not lost.
            self.output_unreadable = True
            self.ran = not self.deferred  # a deferred gate still owes its report-only check
            return
        if self.deferred:
            return
        openers = openers_of(sink)
        if openers is not None:
            if post_scan_integrity_requested(self._config) and transform_bearing_mask_tables(
                self._config
            ):
                # The suite compares output with the raw source, and a transformed table's rows
                # no longer line up with it. Refused before the commit, so nothing is published.
                refuse_transformed_integrity()
            staged = {name: from_staged(name, opener) for name, opener in openers.items()}
            suite = None
            if post_scan_integrity_requested(self._config):
                suite = (
                    self._judged_suite(staged)
                    if self._tables.active
                    else self._staged_suite(staged)
                )
            self._decide(staged, self._sources, suite)
            return
        report = {"schema_version": SCHEMA_VERSION, "pass_failed_with": _NOT_RUN}
        error = blocked_error(report, post_scan_verdict(report))
        if error is not None:
            raise error

    def _judged_suite(
        self, staged: Mapping[str, TableBatches]
    ) -> Callable[[tuple[KeyResult, ...]], dict[str, Any]]:
        """The column suite of a staged run whose route judged each table before it wrote it."""
        return lambda keys: self._suite_from_results(staged, keys)

    def _staged_suite(
        self, staged: Mapping[str, TableBatches]
    ) -> Callable[[tuple[KeyResult, ...]], dict[str, Any]]:
        """The column suite over staged output, in batches. A table the route transformed has no
        raw baseline to compare against, so `before_commit` refuses that case before it gets here."""
        masked = suite_tables(staged, self._sources)

        def suite(keys: tuple[KeyResult, ...]) -> dict[str, Any]:
            spelled = self._source_side.staged_spelled(unmasked(self._config), staged, masked)
            report = run_post_mask_tables(
                {
                    n: self._source_side.batches(n, self._sources[n], spelled=spelled[n])
                    for n in masked
                },
                {n: staged[n] for n in masked},
                _typed=TypedRun(removed=self._kept.removed(), spelled=spelled),
                config=self._config,
                keys=keys,
                scratch=self._child("columns"),
                memory_limit=self.memory_limit,
                distribution=self._distribution_input(masked, self._sources),
                writes=self._writes,
                _kept=self._kept.rows(masked, self._sources, self._source_side),
            )
            if self._lacks_source(staged, masked):
                report["pass_failed_with"] = report.get("pass_failed_with") or _NO_SOURCE
            return report

        return suite

    def _keys(
        self,
        outputs: Mapping[str, TableBatches],
        sources: Mapping[str, pa.Table | LazySource],
    ) -> tuple[KeyResult, ...]:
        rels = self._relationships()
        if not rels:
            return ()
        # The gate's connections go through the run's own recorder and thread cap, which
        # `execute_route` binds around the route and this check alike.
        return check_keys(
            rels,
            {
                name: self._source_side.batches(name, src)
                for name, src in {**sources, **self._teed}.items()
            },
            dict(outputs),
            scratch=self._child("keys"),
            memory_limit=self.memory_limit,
            quarantined=self._quarantined,
        )

    def _column_suite(
        self,
        outputs: Mapping[str, pa.Table],
        sources: Mapping[str, pa.Table | LazySource],
        table_kinds: Mapping[str, str],
        keys: tuple[KeyResult, ...],
    ) -> dict[str, Any]:
        # Generated tables have no source to compare against, as in the report-only suite.
        masked = suite_tables(outputs, sources, table_kinds)
        return run_post_mask(
            *suite_frames(sources, outputs, masked, self._source_side.table),
            config=dict(self._config),
            detectors=self._detectors,
            keys=keys,
            distribution=self._distribution_input(masked, sources),
            writes=self._writes,
            _scratch=self._child("columns"),
            _kept=self._kept.rows(masked, sources, self._source_side),
            **self._source_side.baseline(self._kept.removed(), unmasked(self._config)),
        )

    def _distribution_input(
        self, tables: list[str], sources: Mapping[str, pa.Table | LazySource]
    ) -> DistributionInput | None:
        """The distribution check's input, its source side read through `_source_side` like every
        other source side of the gate; `None` when the run did not ask for the check."""
        if self._distribution is None:
            return None
        return self._distribution.build(
            self._config,
            tables,
            lambda n: self._source_side.batches(n, sources[n]),
        )
