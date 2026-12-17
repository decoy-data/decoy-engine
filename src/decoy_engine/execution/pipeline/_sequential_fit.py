"""The memory verdict for a linked `auto` job the router sends to `sequential`.

The sequential route holds every caller table for the whole run and converts one mask table at
a time to pandas, so its peak is at least the resident input (raw tables the transforms replaced
included, since the caller still holds them) plus the largest pandas copy the schema alone proves
(a lazy table adds its read bytes). The pricing table is a one-way floor: a column is charged
only the bytes the converter must allocate for its Arrow type, and an exact-integer column
(`exact_int_targets`) is charged its values plus a one-byte mask. Anything the schema cannot
bound (an extension type, a type the table does not name) is charged zero, because a false
refusal is a function break and a missed one only runs with the unverified notice. No data is read
and no row is counted: the guard sees the schema, row counts and buffer addresses only. So the
check can only refuse (bound over the kill ceiling `H`) or leave the fit unverified: never `FIT`.
`resident_fit_verdict` stays the one place the ceilings are compared; this module gathers facts.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine.execution._fk_keys import LosslessInts, lossless_int_columns
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline._resident_bytes import (
    TableBytesSpec,
    lazy_spec,
    resident_spec,
    serial_floor,
)
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision

_logger = logging.getLogger(__name__)


def in_scope(ctx: PipelineRunContext, decision: RouteDecision) -> bool:
    """A linked `auto` job on `sequential`; a forced mode is never priced."""
    return (
        ctx.execution_mode == "auto"
        and ctx.has_mask_table
        and bool(ctx.graph.edges)
        and decision.route == "sequential"
    )


def gather_sequential_fit(ctx: PipelineRunContext) -> rf.ResidentFit | None:
    """The verdict on the job, or `None` when no ceiling can be detected."""
    kill = rf.kill_ceiling()
    if kill is None:
        return None
    lossless = lossless_int_columns(ctx.plan, ctx.registry, ctx.graph)
    resident = {
        n: resident_spec(t, charge_pandas=False, exact_ints=lossless.for_table(n, t))
        for n, t in ctx.caller_sources.items()
        if isinstance(t, pa.Table)
    }
    targets: dict[str, TableBytesSpec | None] = {}
    for name in _targets(ctx):
        if name in resident:
            targets[name] = None
        elif (spec := _lazy_target_spec(ctx.caller_sources.get(name), lossless, name)) is not None:
            targets[name] = spec
    # No static estimate, so the ladder cannot answer `FIT`: the bound alone never proves a fit.
    facts = rf.ResidentFitFacts(
        table_count=len(targets),
        lower_bound_bytes=serial_floor(resident, targets, raw_ranges=ctx.prepared.raw_ranges),
        static_estimate_bytes=None,
        risk_columns=False,
        kill_ceiling_bytes=kill,
        complete=False,
        codes=rf.SEQUENTIAL_CODES,
    )
    return rf.resident_fit_verdict(facts)


def _targets(ctx: PipelineRunContext) -> tuple[str, ...]:
    """The mask tables whose pandas copy is a known term, in config order.

    A loader job prices only prepared tables. A table left lazy by its transforms, or one with a
    declared cast, has a shape at conversion that the source facts cannot give (a cast can
    quarantine rows first), so only its resident input counts.
    """
    declared = getattr(ctx.plan, "declared_casting", None)
    cast = {c.table for c in declared.columns} if declared is not None else set()
    prepared = ctx.prepared
    return tuple(
        n
        for n, kind in ctx.table_kinds.items()
        if kind == "mask"
        and n not in prepared.lazy
        and n not in cast
        and (ctx.source_loader is None or n in prepared.prepared)
    )


def _lazy_target_spec(source: object, lossless: LosslessInts, table: str) -> TableBytesSpec | None:
    """A lazy table's spec from facts already known, or `None`; nothing is read or counted.

    A CSV or fixed-width source answers from its cached snapshot (the method is found by name,
    so this module imports no profile identity code); a Parquet source reads its footer. The
    selected key set comes from `LosslessInts.for_schema` with the footer's null counts, the
    rule execution applies to the table in hand. The counts pick which integer columns are
    exact; they price nothing else.
    """
    cached = getattr(source, "cached_facts", None)
    if callable(cached):
        facts = cached()
    elif isinstance(source, LazySource):
        facts = rf.footer_facts_or_none(source)
    else:
        facts = None
    if facts is None:
        return None
    counts = dict(facts.null_counts)
    return lazy_spec(
        facts.num_rows,
        facts.schema,
        exact_ints=lossless.for_schema(table, facts.schema, counts),
    )


def price(ctx: PipelineRunContext, decision: RouteDecision) -> None:
    """Refuse before the first mask phase, or announce that the fit is unverified."""
    from decoy_engine.execution._errors import PricedCapacity, fk_capacity_refusal
    from decoy_engine.execution.out_of_core import resolve_budget
    from decoy_engine.progress import get_active_channel
    from decoy_engine.reasons import Phase, ReasonContext, ReasonRecord

    fit = gather_sequential_fit(ctx)
    if fit is None:
        return
    bound, kill = fit.lower_bound_bytes, fit.kill_ceiling_bytes
    # Shown to the reader only: the verdict compares the bound with the kill ceiling.
    budget = resolve_budget(ctx.out_of_core_budget_bytes).budget_bytes
    if fit.verdict == rf.INSUFFICIENT:
        raise fk_capacity_refusal(
            PricedCapacity(bound, bound, budget, kill, "sequential"),
            sequential_reason=decision.route_reason,
            ooc_code=None,
        )
    counts = {"lower_bound_bytes": bound, "budget_bytes": budget, "host_limit_bytes": kill}
    get_active_channel().warning(
        fit.code,
        reason=ReasonRecord.for_reason(
            ("route", fit.code), phase=Phase.RESOLVE, context=ReasonContext.build(counts=counts)
        ),
    )
    _logger.info("sequential fit unverified: %s %s", fit.code, counts)
