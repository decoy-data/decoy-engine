"""The mixed chunked route: native kernels for the columns that admit, the pandas oracle for the rest.

`plan_mixed_route` turns a whole-table decline into a split when every decline is about one column.
The native half sees the table with the Python columns taken out of the config, so they ride along
as unconfigured passthrough columns. `MixedHalf` runs the Python half of each chunk through the one
per-chunk oracle step and assembles both halves.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine._pandas_meta import stored_index_fields
from decoy_engine.execution._chunked_carry import frame_columns
from decoy_engine.execution._output_projection import known_output_columns
from decoy_engine.execution.chunked import OracleChunkStep, oracle_chunk_step
from decoy_engine.execution.native._capabilities import capabilities_for
from decoy_engine.execution.native._chunked_evidence import ObservedBackends, record_observed
from decoy_engine.execution.native._chunked_oracle_rows import _oracle_preserved_rows
from decoy_engine.execution.native._dispatch import (
    NativePreflight,
    NativeRouteEvidence,
    NodeRouteRecord,
    plan_native_route,
)
from decoy_engine.execution.pipeline import (
    ColumnPartition,
    assemble_mixed,
    merge_half_warnings,
    partition_columns,
    plan_for_nodes,
)
from decoy_engine.execution.work_order import WorkOrder


def _avoiding(columns: set[str]) -> Callable[[Any], bool]:
    """A node check that accepts the nodes touching none of `columns`."""
    return lambda node: not set(node.columns) & columns


def _without(names: set[str]) -> Callable[[str], bool]:
    return lambda name: name not in names


def _config_with_columns(
    config: dict[str, Any], table: str, keep: Callable[[str], bool]
) -> dict[str, Any]:
    """`config` with the table's column entries cut to the names `keep` accepts."""
    tables = [
        {**t, "columns": [c for c in t.get("columns") or [] if keep(c.get("name"))]}
        if isinstance(t, dict) and t.get("name") == table
        else t
        for t in config.get("tables") or []
    ]
    return {**config, "tables": tables}


def _table_order(order: WorkOrder, table: str) -> WorkOrder:
    """The table's slice of the plan's compiled order: its nodes in order, and their operations."""
    nodes = tuple(n for n in order.ordered if n.table == table)
    return WorkOrder(nodes, {n.key: order.ops[n.key] for n in nodes})


@dataclass
class MixedHalf:
    """Runs the Python half of one table, chunk after chunk."""

    partition: ColumnPartition
    state: Any
    step: OracleChunkStep
    frame_names: tuple[str, ...]
    rank: dict[str, int]
    registry: Any
    last: list[Any]
    # The Python half's own result for a chunk that raised row errors, filled by the oracle step.
    failed: list[Any] = dataclasses.field(default_factory=list)

    def failed_warnings(self, native_warnings: tuple[Any, ...]) -> tuple[Any, ...]:
        """The warnings of a chunk whose Python half raised: both halves' warnings in work order.

        The raise skips `assemble`'s merge, so without this the sink would lose the Python half's
        warnings (a `top_code_generalized`, say) that the whole oracle reports for the chunk. A
        chunk with no recorded Python result keeps the native warnings."""
        if not self.failed:
            return native_warnings
        result = self.failed.pop()
        return merge_half_warnings(native_warnings, result.warnings, self.rank)

    def sink_failed_chunk(
        self,
        sink: list[Any] | None,
        report: Callable[..., Any],
        out: Any,
        native_warnings: tuple[Any, ...],
        records: Any,
    ) -> None:
        """Report a failed chunk to the sink, if there is one, with both halves' warnings."""
        warnings = self.failed_warnings(native_warnings)
        if sink is not None:
            sink.append(report(out=out, warnings=warnings, row_errors=records))

    def _keep(self, result: Any, _chunk: pa.Table) -> pa.Table:
        self.last.append(result)
        return result.outputs[self.partition.table]

    def assemble(
        self,
        raw_chunk: pa.Table,
        native_out: pa.Table,
        native_warnings: tuple[Any, ...],
        *,
        chunk_index: int,
        row_offset: int,
    ) -> tuple[pa.Table, tuple[Any, ...], Any]:
        """The assembled chunk, the merged warnings and the Python half's own result (its
        timings and metrics). The guards see the full chunk and the adapter only the columns the
        Python nodes read or write."""
        python_out = oracle_chunk_step(
            self.state,
            self.step,
            source_chunk=raw_chunk,
            adapter_chunk=raw_chunk.select(list(self.frame_names)),
            chunk_index=chunk_index,
            row_offset=row_offset,
        )
        result = self.last.pop()
        out = assemble_mixed(
            raw_chunk, self.partition, native_out, python_out, registry=self.registry
        )
        return out, merge_half_warnings(native_warnings, result.warnings, self.rank), result


@dataclass(frozen=True)
class MixedRoute:
    preflight: NativePreflight
    half: MixedHalf
    python_routes: tuple[NodeRouteRecord, ...]
    declines: tuple[Any, ...] = ()

    def with_python_routes(self, decision: NativeRouteEvidence) -> NativeRouteEvidence:
        """The mixed decision: Python nodes join the routes and the whole-table decline causes
        stay on the record, so a column that moved to Python still says why."""
        return dataclasses.replace(
            decision,
            node_routes=(*decision.node_routes, *self.python_routes),
            decline_records=tuple(dict.fromkeys((*decision.decline_records, *self.declines))),
        )


def diagnostic_chunk(table: pa.Table) -> pa.Table:
    """A table with `table`'s schema and no data, for a failing chunk's result.

    A zero-length slice would still own the source buffers and the dictionary of a
    dictionary-encoded column, so the labels would stay readable. An empty table owns neither."""
    return pa.Table.from_batches([], schema=table.schema)


def merge_python_result(native: Any, python: Any | None) -> Any:
    """`native`, the assembled chunk's result, with the Python half's timings, conversion time and
    metrics (code-set corpora, date-preservation evidence) added. The route evidence stays the
    native result's own, except that each Python column reports its own elapsed time and the
    rows it preserved, as the whole-oracle route does, and the backend the oracle observed for it. A table with no Python half is `native`."""
    if python is None:
        return native
    metrics = dict(native.quality_metrics)
    for key, value in python.quality_metrics.items():
        if key == "chunked_route":
            continue
        have = metrics.get(key)
        if isinstance(have, list) and isinstance(value, list):
            metrics[key] = [*have, *value]
        elif isinstance(have, dict) and isinstance(value, dict):
            metrics[key] = {**have, **value}  # per column, and the halves share no column
        else:
            metrics[key] = value
    route = metrics.get("chunked_route")
    if route is not None:
        elapsed: dict[str, float] = {}
        for rec in python.timings:
            elapsed[rec.column] = elapsed.get(rec.column, 0.0) + rec.elapsed_ms
        kept = _oracle_preserved_rows(python.quality_metrics)
        table = route["table"]
        observed = ObservedBackends.from_result(python, table)
        columns: list[dict[str, Any]] = []
        for c in route["columns"]:
            entry = {
                **c,
                **({"elapsed_ms": elapsed[c["column"]]} if c["column"] in elapsed else {}),
                **({"preserved_rows": kept[c["column"]]} if c["column"] in kept else {}),
            }
            # Only an oracle column lacks a backend here (a native one already has its own).
            if "executed_backend" not in entry:
                record_observed(entry, observed.get(c["column"]))
            columns.append(entry)
        metrics["chunked_route"] = {**route, "columns": columns}
    return dataclasses.replace(
        native,
        timings=(*native.timings, *python.timings),
        boundary_conversion_ms=native.boundary_conversion_ms + python.boundary_conversion_ms,
        quality_metrics=metrics,
    )


def _native_row_error_would_hide_python_records(part: ColumnPartition) -> bool:
    """True when the native half holds a `bucketize` column and a Python column can raise a row
    error. The native half raises before the Python half runs, so the split would lose the Python
    half's records; the whole oracle returns every record of the failing chunk in work order."""
    if not any(n.strategy == "bucketize" for n in part.native):
        return False
    for node in part.python:
        try:
            if capabilities_for(node.strategy).row_error_modes:
                return True
        except KeyError:
            return True
    return False


def plan_mixed_route(
    state: Any,
    *,
    config: dict[str, Any],
    table: str,
    engine_version: str,
    siblings: Any,
    c5c_ii_admission: Any,
    whole: NativeRouteEvidence,
) -> MixedRoute | None:
    """The split of a table the whole-table decision declined, or None to keep today's route.

    Every decline must name a column: a table-wide cause keeps the table whole. Each pass takes
    the declined columns as Python, moves their drivers with them, and asks the native route
    about the rest; a new column-level decline from that pass joins Python and the loop runs again."""
    first_schema = state.first.schema
    if stored_index_fields(first_schema) or state.carry is None:
        return None
    declared = known_output_columns(state.plan, table)
    if state.projection_policy == "error" and set(first_schema.names) - declared:
        return None
    declined = {r.column for r in whole.decline_records if r.column is not None}
    if not declined or any(r.table_wide for r in whole.decline_records):
        return None
    if state.work_order is None:
        return None
    order = _table_order(state.work_order, table)
    nodes = order.ordered
    if any(n.kind != "scalar" for n in nodes):
        return None
    declines = list(dict.fromkeys(whole.decline_records))
    for _ in range(len(nodes) + 1):
        part = partition_columns(table, _avoiding(declined), order)
        if not isinstance(part, ColumnPartition) or not part.is_mixed:
            return None
        python_names = {c for n in part.python for c in n.columns}
        pre = plan_native_route(
            _config_with_columns(config, table, _without(python_names)),
            state.profile,
            table=table,
            engine_version=engine_version,
            first_schema=first_schema,
            adapter=state.adapter,
            unconfigured_policy="warn",
            registry=state.registry,
            c5c_ii_admission=c5c_ii_admission,
            siblings=siblings,
        )
        if pre.evidence.native_admitted:
            break
        more = {r.column for r in pre.evidence.decline_records if r.column is not None}
        if not more - declined or any(r.table_wide for r in pre.evidence.decline_records):
            return None
        declined |= more
        declines.extend(pre.evidence.decline_records)
    else:
        return None
    wanted = set(first_schema.names) - declared | (python_names & set(first_schema.names))
    if set(pre.unconfigured_passthrough) != wanted:
        return None
    if _native_row_error_would_hide_python_records(part):
        return None
    return MixedRoute(
        preflight=pre,
        half=_half(state, config, table, part, order),
        python_routes=tuple(
            NodeRouteRecord(column=n.columns[0], strategy=n.strategy, route="oracle")
            for n in part.python
        ),
        declines=tuple(dict.fromkeys(declines)),
    )


def try_mixed(
    preflight: NativePreflight,
    state: Any,
    config: dict[str, Any],
    table: str,
    engine_version: str,
    siblings: Any,
    c5c_ii_admission: Any,
) -> tuple[NativePreflight, MixedRoute | None]:
    """`preflight` itself when the table admits whole or cannot split; else the split's."""
    if preflight.evidence.native_admitted:
        return preflight, None
    mixed = plan_mixed_route(
        state,
        config=config,
        table=table,
        engine_version=engine_version,
        siblings=siblings,
        c5c_ii_admission=c5c_ii_admission,
        whole=preflight.evidence,
    )
    return (preflight, None) if mixed is None else (mixed.preflight, mixed)


def _half(
    state: Any, config: dict[str, Any], table: str, part: ColumnPartition, order: WorkOrder
) -> MixedHalf:
    python_names = {c for n in part.python for c in n.columns}
    frame = frame_columns(
        _config_with_columns(config, table, lambda n: n in python_names),
        table,
        state.first.schema.names,
        state.registry,
    )
    rank = {c: i for i, n in enumerate(order.ordered) for c in n.columns}
    half_state = dataclasses.replace(state, projection_policy="warn")
    failed: list[Any] = []
    step = OracleChunkStep(
        plan=plan_for_nodes(state.plan, table, part.python),
        table=table,
        lossless_plan=state.plan,
        chunk_result_sink=failed,
    )
    mixed = MixedHalf(part, half_state, step, tuple(frame), rank, state.registry, [], failed)
    return dataclasses.replace(mixed, step=dataclasses.replace(step, on_chunk=mixed._keep))


__all__ = [
    "MixedHalf",
    "MixedRoute",
    "diagnostic_chunk",
    "merge_python_result",
    "plan_mixed_route",
    "try_mixed",
]
