"""When the post-scan gate applies: the gate bound to a run, and the calls a route makes on it.

`bind_gate` makes one gate per run around the route (`execute_route`); `active_gate` finds it. A
route that holds its outputs resident gets its verdict before it seals (`judge_then_seal`); a run
no route judged is judged by `settle`, which also publishes what waited on the verdict and stamps
the report on the result. Whether the run is judged at all, deferred, or teed is decided here.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.config import post_scan_gate_applies
from decoy_engine.execution._chunked_input import capture_source_facts
from decoy_engine.execution._chunked_output_sink import decide_output_mode
from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution.pipeline.post_scan._distribution import refuse_unchecked_distribution
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.profile import LazySource
from decoy_engine.reasons import reason_ref_payload

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext

__all__ = [
    "active_gate",
    "bind_gate",
    "note_quarantined",
    "open_gated_cast_run",
    "publish_after_gate",
    "settle",
    "tee_reader",
    "unreadable_inputs",
]


_ACTIVE: ContextVar[PostScanGate | None] = ContextVar("decoy_post_scan_gate", default=None)


def active_gate() -> PostScanGate | None:
    """The gate bound to this run, or `None` outside `bind_gate`."""
    return _ACTIVE.get()


def tee_supported() -> bool:
    """Whether the scratch writer the tee uses can run here: it opens files and directories with
    POSIX descriptor flags. Where it cannot, a loader or transformed run stays deferred. The one
    place that decides, for `_deferred` (and so `tee_reader`, which returns nothing when deferred)."""
    return all(hasattr(os, flag) for flag in ("O_NOFOLLOW", "O_CLOEXEC", "O_DIRECTORY"))


def unreadable_inputs(ctx: PipelineRunContext) -> bool:
    """Whether the gate cannot read this run's inputs as they are: a loader supplies tables
    nothing can re-read, and a lazy table that declares transforms is transformed in the route."""
    return ctx.source_loader is not None or any(
        isinstance(ctx.caller_sources.get(name), LazySource)
        for name in transform_bearing_mask_tables(ctx.config)
    )


def _deferred(ctx: PipelineRunContext, route: str | None = None) -> bool:
    """Whether this run's inputs cannot be read back by the gate before the route runs (see
    `unreadable_inputs`). The sequential route loads each such table once through a loader
    resolution the gate tees (`tee_reader`), so it is the one route that is not deferred, and only
    where `tee_supported` says the scratch writer can run. Outputs that are not resident are read
    at commit."""
    teed = route == "sequential" and tee_supported()
    return unreadable_inputs(ctx) and not teed


def _collects(ctx: PipelineRunContext) -> bool:
    """Whether the run holds its output: no sink, or a sink that its own consumers (fidelity,
    quarantine, validation) keep from streaming. Decided by the rule that decides the route's
    output mode, so the source spellings are kept exactly when the judge will ask for them."""
    mode, _why = decide_output_mode(
        sink=ctx.sink,
        dispatcher_enabled=ctx.chunked_dispatcher_enabled,
        config=ctx.config,
        fidelity_report=ctx.fidelity_report,
        post_validation=ctx.post_validation,
    )
    return mode != "streamed"


@contextmanager
def bind_gate(ctx: PipelineRunContext, route: str | None = None) -> Iterator[PostScanGate]:
    """Bind one gate for the run. Its lazy-input snapshot is taken here, before any route reads."""
    deferred = _deferred(ctx, route)
    refuse_unchecked_distribution(ctx, deferred=deferred)
    facts = (
        capture_source_facts(ctx.caller_sources, ctx.table_kinds)
        if post_scan_gate_applies(ctx.config) and not deferred
        else {}
    )
    gate = PostScanGate(
        ctx.config,
        budget_bytes=ctx.out_of_core_budget_bytes,
        source_facts=facts,
        deferred=deferred,
        sources=ctx.caller_sources,
        detectors=ctx.post_scan_detectors,
        writes=ctx.writes,
        streamed=ctx.stream_tables,
        collected=_collects(ctx),
        registry=ctx.registry,
        table_kinds=ctx.table_kinds,
    )
    token = _ACTIVE.set(gate)
    try:
        yield gate
    finally:
        _ACTIVE.reset(token)
        gate.close()


def tee_reader() -> Callable[[str, pa.Table], None] | None:
    """The run's gate baseline tee, for the route's loader resolution. Outside `bind_gate` there
    is no gate and nothing to tee."""
    gate = active_gate()
    return None if gate is None else gate.tee_reader()


def open_gated_cast_run(plan: Any, runtime: Any) -> Any:
    """Open a route's declared casting and hand it to the run's gate, which re-reads raw
    sources and must type them as the route did. The one way a route opens a cast run."""
    from decoy_engine.declared_casting import open_cast_run

    cast_run = open_cast_run(plan, runtime)
    if cast_run is not None and (gate := active_gate()) is not None:
        gate.attach_cast_run(cast_run)
    return cast_run


def note_quarantined(
    tables: Mapping[str, pa.Table], removed: Mapping[str, Collection[int]]
) -> None:
    """Tell the run's gate which rows quarantine is about to remove from `tables` (still
    unfiltered). Outside `bind_gate` there is no gate and nothing to tell."""
    if (gate := active_gate()) is None:
        return
    for name, rows in removed.items():
        if name in tables:
            gate.note_quarantined(name, tables[name], rows)


def publish_after_gate(write: Callable[[], None]) -> None:
    """Run `write`, a publish that carries row values, once nothing can block the run: now when
    no gate will judge it, else in `settle` after the verdict passes. A blocked run drops it."""
    gate = active_gate()
    # A deferred gate judges nothing unless its report-only check runs: that one can still block.
    if gate is None or not gate.required or gate.ran or (gate.deferred and not gate.suite_runs):
        write()
    else:
        gate.held.append(write)


def settle(gate: PostScanGate, ctx: PipelineRunContext, result: ExecutionResult) -> ExecutionResult:
    """After a route returns: run the gate over the outputs when no route did, refuse a required
    gate that still has not run, publish what waited on the verdict, and stamp the report."""
    if not gate.ran:
        gate.run_resident(result.outputs, ctx.caller_sources, ctx.table_kinds)
    if gate.required and not gate.ran:
        gate.before_commit(None)
    held, gate.held = gate.held, []
    for write in held:
        write()
    if gate.report is not None:
        result.quality_metrics["post_scan_integrity"] = gate.report
    if gate.deferred or gate.output_unreadable:
        result.quality_metrics["post_scan_gate_deferred"] = reason_ref_payload(
            reasons.post_scan.GATE_DEFERRED_ROUTE.spec.ref
        )
    if gate.output_unreadable:
        return replace(
            result,
            warnings=(
                *result.warnings,
                QualityWarning(
                    code=reasons.warning.POST_SCAN_OUTPUT_UNREADABLE, provider="post_scan"
                ),
            ),
        )
    return result
