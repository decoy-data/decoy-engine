"""Incremental output sink for the auto-chunk lane (Rust engine program slice B6a).

B2 and B7 run a routed table on B1's chunked dispatcher but still gather every masked chunk
into one resident table. When the caller passes a `TransactionalSink` (and nothing needs the
whole output afterwards), this module streams the chunks into it one Parquet row group at a
time instead, and owns the publish session that commits once or aborts on any failure.

The design follows the established writers rather than inventing one:

- Arrow's `ParquetWriter` buffers one row group, not the file, and takes a fixed schema up
  front; `ParquetTransactionalSink.write_batches` is that pattern.
- DuckDB `COPY ... TO` and Polars `sink_parquet` flush a row group at a row (or byte) cap
  and bind the output schema before the first byte is written.
- Spark's `FileOutputCommitter` stages output privately and makes it visible with one
  rename at job commit, deleting the staging tree on abort.

Decoy's oracle route cannot give every column's type up front (B1's schema rule pins hash,
truncate, string redact and passthrough columns only), so chunks that arrive before every column
has a non-null type are held back, and held-back chunks beyond one row group spill to disk as
Arrow IPC. Plan: docs/plans/2026-10-02-b6a-incremental-output-sink.md.

Memory bound: the caps (`ROW_GROUP_ROWS`, `ROW_GROUP_BYTES`) are checked after a chunk is added:
at most one row group's cap plus one chunk, plus the copy of the group being written.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.declared_casting import declared_needs_resident
from decoy_engine.execution._adapter import ExecutionResult
from decoy_engine.execution._chunked_aggregate import fold_warnings
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._publication_observer import observed_abort, observed_commit
from decoy_engine.execution._transactional_sink import TransactionalSink
from decoy_engine.execution._transforms_gate import post_scan_resident_for
from decoy_engine.execution.native._chunked_evidence import (
    check_decline_records_consistent,
    copy_strategy_branch_calls,
    finalize_route_evidence,
    merge_executed_backend,
)
from decoy_engine.execution.out_of_core import resolve_temp_disk_budget
from decoy_engine.fileaccess import ScratchArena
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.safe_output import output_schema

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_multi_table import MultiTableSplit
    from decoy_engine.publication import CommitReceipt

__all__ = [
    "ROW_GROUP_BYTES",
    "ROW_GROUP_ROWS",
    "OutputEvidenceAccumulator",
    "OutputPublish",
    "StreamStats",
    "decide_output_mode",
    "resident_block",
    "stream_precheck",
    "stream_table",
]

# pyarrow's documented `ParquetWriter` default row-group cap; a test fails if a pyarrow
# upgrade changes it, because byte identity with `pq.write_table` rests on it.
ROW_GROUP_ROWS = 1024 * 1024
# Protects wide rows, where 1,048,576 rows could be gigabytes. Frozen with the plan's bars.
ROW_GROUP_BYTES = 256 * 1024 * 1024

REASON_ELIGIBLE = reasons.route.ELIGIBLE


def resident_block(reason: str) -> dict[str, Any]:
    return {"mode": "resident", "reason": reason}


def stream_precheck(config: dict[str, Any]) -> str | None:
    """The reason the config alone keeps a run's output resident, or `None`. Reads no data, so a
    caller can refuse a `stream` run before it profiles or reads a source.

    A declared column that can fail on a late row keeps it resident (F06,
    `declared_needs_resident`); text columns cannot."""
    if declared_needs_resident(config):
        return reasons.route.DECLARED_CASTING
    return None


def decide_output_mode(
    *,
    sink: Any,
    dispatcher_enabled: bool,
    config: dict[str, Any],
    fidelity_report: bool,
    post_validation: bool,
    split: MultiTableSplit | None = None,
    resident_names: Iterable[str] = (),
) -> tuple[str, str]:
    """`(mode, reason)`, decided once before the first chunk is masked.

    The first failing condition names the reason and the run stays resident. The
    consumers declined last (quarantine, fidelity, post-validation,
    post_scan_integrity) read the whole output after the mask step, so a run that has one cannot
    stream."""
    if sink is None:
        return "resident", reasons.route.NO_SINK
    if not isinstance(sink, TransactionalSink):
        return "resident", reasons.route.SINK_NOT_STREAMING
    if not dispatcher_enabled:
        return "resident", reasons.route.DISPATCHER_OFF
    if split is not None:
        if split.full_frame:
            return "resident", reasons.route.SPLIT_FULL_FRAME_PRESENT
        if any(name not in split.dispatched for name in resident_names):
            return "resident", reasons.route.SPLIT_EXTRA_SOURCES_PRESENT
    if (declined := stream_precheck(config)) is not None:
        return "resident", declined
    if (config.get("quarantine") or {}).get("enabled"):
        return "resident", reasons.route.QUARANTINE_ENABLED
    if fidelity_report:
        return "resident", reasons.route.FIDELITY_REPORT
    if post_validation:
        return "resident", reasons.route.POST_VALIDATION
    # The post-scan gate reads `result.outputs`, which a streamed run leaves empty.
    if post_scan_resident_for(config) is not None:
        return "resident", reasons.route.POST_SCAN_INTEGRITY
    return "streamed", REASON_ELIGIBLE


class OutputPublish:
    """The publish session: inert until the run decides to stream, then commit-or-abort.

    Used as a context manager around everything from the mask step to the return. An exception
    leaving the block aborts an open, uncommitted session once and propagates unchanged. Abort
    is best effort as on the sequential route (`_sequential.py`): an `Exception` raised by
    `abort()` is suppressed, a `BaseException` such as `KeyboardInterrupt` is not. `commit()` is
    the run's last action and returns the sink's receipt (F22); its failure leaves the session
    uncommitted, so the same exit aborts it. Leaving normally uncommitted is a wiring bug."""

    def __init__(self, sink: Any, post_validation: bool) -> None:
        self.sink = sink
        self.post_validation = post_validation
        self.is_open = False
        self._finished = False

    @property
    def active_sink(self) -> Any:
        """The sink when this run streams into it, else `None`."""
        return self.sink if self.is_open else None

    def start_streaming(self) -> None:
        """This run writes to the sink as it goes, so nothing will keep its written keys: a sink
        that asks for that check is refused before the first write."""
        from decoy_engine.execution.pipeline.post_scan import WrittenKeys, active_gate

        if (gate := active_gate()) is not None and gate.required:
            WrittenKeys.refuse_if_asked(self.sink)
        self.is_open = True

    def staged_components(self) -> list[str]:
        """The streamed sink's own staged set, which its commit describes in full (F22)."""
        return list(self.sink.staged_components()) if self.is_open else []

    def commit(self) -> CommitReceipt | None:
        if not self.is_open or self._finished:
            return None
        receipt = observed_commit(self.sink)
        self._finished = True
        return receipt

    def __enter__(self) -> OutputPublish:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.is_open and not self._finished:
            self._finished = True
            observed_abort(self.sink, exc)
            if exc_type is None:
                # `commit()` is the run's last action, so an open session leaving the block
                # normally without committing is a wiring bug; never return unpublished.
                raise ExecutionError(
                    code=reasons.runtime.INTERNAL_PUBLISH_NOT_COMMITTED,
                    message="a streamed run ended without committing its output.",
                )


def fold_timings(
    elapsed: dict[tuple[str, str], float], peak: dict[tuple[str, str], int], result: Any
) -> None:
    """One chunk's timing records into the running rollup, as `aggregate_chunk_timings`
    folds them: elapsed times sum, memory deltas take the max, first-seen order is kept
    (dict insertion order)."""
    for record in result.timings:
        key = (record.strategy_type, record.column)
        elapsed[key] = elapsed.get(key, 0.0) + record.elapsed_ms
        peak[key] = max(peak.get(key, 0), record.peak_memory_delta_kb)


def fold_corpora(seen: dict[tuple[Any, Any], dict[str, Any]], result: Any) -> None:
    """`masked_any` semantics: the first record per (table, column) is kept."""
    for entry in result.quality_metrics.get("code_set_corpora") or ():
        seen.setdefault((entry.get("table"), entry.get("column")), entry)


@dataclasses.dataclass
class _RouteFold:
    head: dict[str, Any] | None = None
    read_head: list[str] | None = None
    branch_calls: dict[str, int] = dataclasses.field(default_factory=dict)
    sums: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)


def fold_route_evidence(state: _RouteFold, result: Any) -> None:
    """One chunk's `chunked_route` evidence into the per-column sums, with the same
    consistency checks `aggregate_chunked_route_evidence` applies across a call."""
    evidence = result.quality_metrics.get("chunked_route")
    if evidence is None:
        return
    if state.head is None:
        state.head = evidence
        state.read_head = evidence.get("pandas_read_passthrough")
    else:
        if evidence["table"] != state.head["table"]:
            raise ExecutionError(
                code=reasons.runtime.CHUNKED_ROUTE_EVIDENCE_MIXED_TABLES,
                message=(
                    "chunk evidence takes the results of one table; got "
                    f"{name_repr(state.head['table'])} and {name_repr(evidence['table'])}."
                ),
            )
        listed = evidence.get("pandas_read_passthrough")
        if listed != state.read_head:
            raise ExecutionError(
                code=reasons.runtime.CHUNKED_ROUTE_EVIDENCE_INCONSISTENT,
                message=(
                    "chunk evidence takes the results of one call; it disagrees on "
                    f"pandas_read_passthrough ({state.read_head!r} then {listed!r})."
                ),
            )
        check_decline_records_consistent(state.head, evidence, who="chunk evidence")
    # Cumulative snapshot: the last folded chunk's is the final total (never summed).
    state.branch_calls = copy_strategy_branch_calls(evidence)
    for col in evidence["columns"]:
        acc = state.sums.get(col["column"])
        if acc is None:
            state.sums[col["column"]] = dict(col)
        else:
            acc["calls"] += col["calls"]
            acc["elapsed_ms"] += col["elapsed_ms"]
            if "preserved_rows" in col:
                acc["preserved_rows"] = acc.get("preserved_rows", 0) + col["preserved_rows"]
            merge_executed_backend(acc, col)


class OutputEvidenceAccumulator:
    """B1's `chunk_result_sink` for a streamed run: folds each chunk's evidence into running
    totals and keeps nothing per chunk.

    The state is O(columns + distinct warnings and corpora), not O(chunks): a streaming
    `GROUP BY` partial state. `append` updates the timing rollup, the conversion total, the
    stable warning union, the code-set corpora and the per-column route evidence, then drops
    the `ExecutionResult`. The accessors return exactly what B2's list aggregators return
    for the same results (`aggregate_chunk_timings`, `aggregate_chunk_warnings`,
    `aggregate_chunk_code_set_corpora`, `aggregate_chunked_route_evidence`)."""

    def __init__(self) -> None:
        self.chunks = 0
        self.boundary_conversion_ms = 0.0
        self._elapsed: dict[tuple[str, str], float] = {}
        self._peak: dict[tuple[str, str], int] = {}
        self._warnings: list[Any] = []
        self._corpora: dict[tuple[Any, Any], dict[str, Any]] = {}
        self._route = _RouteFold()

    def __len__(self) -> int:
        return self.chunks

    def append(self, result: ExecutionResult) -> None:
        self.chunks += 1
        self.boundary_conversion_ms += result.boundary_conversion_ms
        fold_timings(self._elapsed, self._peak, result)
        fold_warnings(self._warnings, result)
        fold_corpora(self._corpora, result)
        fold_route_evidence(self._route, result)

    def retained(self) -> tuple[int, int, int, int]:
        """Entry counts of the four folded structures: timing keys, warnings, corpora and
        route-evidence columns."""
        return len(self._elapsed), len(self._warnings), len(self._corpora), len(self._route.sums)

    def timings(self) -> tuple[Any, ...]:
        from decoy_engine.instrumentation.timing import StrategyTimingRecord

        return tuple(
            StrategyTimingRecord(
                strategy_type=strategy,
                column=column,
                elapsed_ms=elapsed,
                peak_memory_delta_kb=self._peak[(strategy, column)],
            )
            for (strategy, column), elapsed in self._elapsed.items()
        )

    def warnings(self) -> tuple[Any, ...]:
        return tuple(self._warnings)

    def code_set_corpora(self) -> dict[str, Any]:
        return {"code_set_corpora": list(self._corpora.values())} if self._corpora else {}

    def route_evidence(self) -> dict[str, Any]:
        route = self._route
        return finalize_route_evidence(route.head, route.read_head, route.branch_calls, route.sums)


@dataclasses.dataclass
class StreamStats:
    row_groups: int = 0
    byte_cut_row_groups: int = 0
    held_back_chunks: int = 0
    spilled_chunks: int = 0

    def block(self) -> dict[str, Any]:
        return {"mode": "streamed", "reason": REASON_ELIGIBLE, **dataclasses.asdict(self)}


def _mismatch(table: str, detail: str) -> ExecutionError:
    return ExecutionError(
        code=reasons.runtime.CHUNKED_SCHEMA_MISMATCH,
        message=f"cannot join the chunks of table {name_repr(table)}: {detail}.",
    )


class _Resolver:
    """B2's join rule applied incrementally: a column's target field is the field of the
    first chunk whose type is not `null`, else the first chunk's field. Columns the schema
    rule fixes count as resolved from the first chunk."""

    def __init__(self, table: str, fixed: frozenset[str]) -> None:
        self.table = table
        self.fixed = fixed
        self.names: list[str] | None = None
        self.first: list[pa.Field] = []
        self.fields: list[pa.Field | None] = []

    @property
    def resolved(self) -> bool:
        return self.names is not None and all(f is not None for f in self.fields)

    def observe(self, chunk: pa.Table) -> None:
        if self.names is None:
            self.names = chunk.column_names
            self.first = list(chunk.schema)
            self.fields = [None] * len(self.names)
        elif chunk.column_names != self.names:
            raise _mismatch(
                self.table,
                f"column names differ across chunks: {self.names} vs {chunk.column_names}",
            )
        for index, field in enumerate(chunk.schema):
            known = self.fields[index]
            if known is None:
                if not pa.types.is_null(field.type) or field.name in self.fixed:
                    self.fields[index] = field
            elif not pa.types.is_null(field.type) and field.type != known.type:
                types = sorted({str(known.type), str(field.type)})
                raise _mismatch(self.table, f"column {field.name!r} has disagreeing types {types}")

    def schema(self) -> pa.Schema:
        return pa.schema([f if f is not None else self.first[i] for i, f in enumerate(self.fields)])


@dataclasses.dataclass
class _Buffer:
    tables: list[pa.Table] = dataclasses.field(default_factory=list)
    rows: int = 0
    nbytes: int = 0


def _combine(parts: list[pa.Table]) -> pa.Table:
    return pa.concat_tables(parts).combine_chunks().replace_schema_metadata(None)


def _take_rows(buf: _Buffer, count: int) -> pa.Table:
    """Remove the first `count` rows from the buffer and return them as one table."""
    taken: list[pa.Table] = []
    need = count
    while need > 0:
        head = buf.tables[0]
        if head.num_rows <= need:
            taken.append(buf.tables.pop(0))
            need -= head.num_rows
        else:
            taken.append(head.slice(0, need))
            buf.tables[0] = head.slice(need)
            need = 0
    buf.rows -= count
    buf.nbytes = sum(t.nbytes for t in buf.tables)
    return _combine(taken)


def _feed(
    buf: _Buffer, chunk: pa.Table, stats: StreamStats, *, aligned: bool = False
) -> Iterator[pa.RecordBatch]:
    """Add one cast chunk; yield a record batch per completed row group.

    `aligned` (a run that requires streaming) keeps one row group per chunk, split only at
    pyarrow's writer cap, the grouping `ParquetWriter.write_table` gives a chunk written on
    its own. Nothing is buffered across chunks and the byte cut does not apply."""
    if aligned:
        for start in range(0, chunk.num_rows, ROW_GROUP_ROWS):
            stats.row_groups += 1
            piece = chunk.slice(start, ROW_GROUP_ROWS)
            yield from piece.combine_chunks().replace_schema_metadata(None).to_batches()
        return
    buf.tables.append(chunk)
    buf.rows += chunk.num_rows
    buf.nbytes += chunk.nbytes
    while buf.rows >= ROW_GROUP_ROWS:
        stats.row_groups += 1
        yield from _take_rows(buf, ROW_GROUP_ROWS).to_batches()
    if buf.rows > 0 and buf.nbytes >= ROW_GROUP_BYTES:
        stats.row_groups += 1
        stats.byte_cut_row_groups += 1
        yield from _take_rows(buf, buf.rows).to_batches()


def _cast(chunk: pa.Table, schema: pa.Schema) -> pa.Table:
    return chunk if chunk.schema.equals(schema, check_metadata=True) else chunk.cast(schema)


class _Spill:
    """Held-back chunks beyond one row group, one Arrow IPC file each in a private child of the
    sink's scratch arena (`open_spill_scratch`, under the one scratch root). The sink owns the
    arena until commit or abort; each spill owns its child and removes it on close. Read back
    through the stage, not a memory map. A sink without the hook, or a spill past the scratch disk
    budget, refuses with `hold_back_spill_unavailable`."""

    def __init__(self, stats: StreamStats, sink: Any, table: str) -> None:
        self.stats = stats
        self.sink = sink
        self.table = table
        self.txn: ScratchArena | None = None
        self.parent: ScratchArena | None = None
        self.child = ""
        self.names: list[str] = []
        self.budget: int | None = None
        self.spilled_bytes = 0

    @property
    def active(self) -> bool:
        return self.txn is not None

    def add(self, chunk: pa.Table) -> None:
        if self.txn is None:
            self.txn = self._make_stage()
        self.spilled_bytes += chunk.nbytes
        if self.budget is not None and self.spilled_bytes > self.budget:
            raise self._unavailable("would pass the scratch disk budget; set TMPDIR elsewhere")
        name = f"{len(self.names):08d}.arrow"
        with arrow_adapter.ipc_new_file(self.txn, name, chunk.schema) as writer:
            writer.write_table(chunk)
        self.names.append(name)
        self.stats.spilled_chunks += 1

    def _unavailable(self, why: str) -> ExecutionError:
        return ExecutionError(
            code=reasons.runtime.HOLD_BACK_SPILL_UNAVAILABLE,
            message=f"table {name_repr(self.table)} holds back more than one row group; the spill {why}.",
        )

    def _make_stage(self) -> ScratchArena:
        if (opener := getattr(self.sink, "open_spill_scratch", None)) is None:
            raise self._unavailable("needs a sink that names `open_spill_scratch`")
        self.budget = resolve_temp_disk_budget(fileaccess.scratch_root())
        self.parent, self.child = opener(), f"hold-{uuid.uuid4().hex}"
        return self.parent.create_dir(self.child)

    def replay(self) -> Iterator[pa.Table]:
        for name in self.names:
            if self.txn is None:  # pragma: no cover - names only exist after a spill stage
                return
            table = arrow_adapter.ipc_read_file(self.txn, name)
            self.txn.remove(name)
            yield table

    def close(self) -> None:
        txn, self.txn = self.txn, None
        if txn is not None and self.parent is not None:
            self.parent.remove_tree(self.child)


def _hold_back(
    chunks: Iterator[pa.Table], resolver: _Resolver, spill: _Spill, stats: StreamStats
) -> list[pa.Table]:
    """Read chunks until every column has a type; return the in-memory ones (uncast).

    The resolving chunk is kept but not counted as held back. Once the in-memory chunks
    reach a row-group cap before resolution, they and every later unresolved chunk go to
    disk."""
    pending: list[pa.Table] = []
    rows = nbytes = 0
    for chunk in chunks:
        resolver.observe(chunk)
        if resolver.resolved:
            pending.append(chunk)
            break
        stats.held_back_chunks += 1
        if spill.active:
            spill.add(chunk)
            continue
        pending.append(chunk)
        rows += chunk.num_rows
        nbytes += chunk.nbytes
        if rows >= ROW_GROUP_ROWS or nbytes >= ROW_GROUP_BYTES:
            while pending:
                spill.add(pending.pop(0))
            rows = nbytes = 0
    return pending


def _row_group_batches(
    spill: _Spill,
    pending: list[pa.Table],
    chunks: Iterator[pa.Table],
    resolver: _Resolver,
    schema: pa.Schema,
    stats: StreamStats,
    aligned: bool = False,
) -> Iterator[pa.RecordBatch]:
    """Replay spilled chunks, then the in-memory ones, then the live stream, as row groups."""
    buf = _Buffer()
    for chunk in spill.replay():
        yield from _feed(buf, _cast(chunk, schema), stats, aligned=aligned)
    while pending:
        yield from _feed(buf, _cast(pending.pop(0), schema), stats, aligned=aligned)
    for chunk in chunks:
        resolver.observe(chunk)
        yield from _feed(buf, _cast(chunk, schema), stats, aligned=aligned)
    if buf.rows > 0:
        stats.row_groups += 1
        yield from _take_rows(buf, buf.rows).to_batches()


def stream_table(
    sink: Any,
    table: str,
    chunks: Iterable[pa.Table],
    *,
    fixed_columns: frozenset[str],
    align_row_groups: bool = False,
    empty_schema: pa.Schema | None = None,
) -> StreamStats:
    """Stream one routed table's masked chunks into `sink.write_batches`.

    Masking runs inside the sink's batch loop, so an error in chunk k propagates through
    `write_batches`. Raises `chunked_schema_mismatch` as `join_dispatcher_chunks` does,
    but at the offending chunk.

    `align_row_groups` keeps one row group per chunk (see `_feed`). `empty_schema` is the
    source schema of a zero-row table: with no chunk to join, an empty table of that schema
    is written, as base `--chunked` writes it. Without it a table with no chunks is an error."""
    stats = StreamStats()
    resolver = _Resolver(table, fixed_columns)
    spill = _Spill(stats, sink, table)
    live = iter(chunks)
    try:
        pending = _hold_back(live, resolver, spill, stats)
        if resolver.names is None:
            if empty_schema is None:
                raise _mismatch(table, "no chunks to join")
            sink.write_batches(table, iter(()), schema=output_schema(empty_schema))
            return stats
        schema = resolver.schema()
        batches = _row_group_batches(
            spill, pending, live, resolver, schema, stats, aligned=align_row_groups
        )
        sink.write_batches(table, batches, schema=schema)
    finally:
        spill.close()
    return stats
