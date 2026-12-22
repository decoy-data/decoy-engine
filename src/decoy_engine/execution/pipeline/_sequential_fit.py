"""The memory verdict for a linked `auto` job the router sends to `sequential`.

The sequential route holds every caller table for the whole run and converts one mask table at
a time to pandas, so its peak is at least the resident input (raw tables the transforms replaced
included, since the caller still holds them) plus the largest pandas copy the schema alone proves
(a lazy table adds its read bytes). The pricing table is a one-way floor: a column is charged
only the bytes the converter must allocate for its Arrow type, and an exact-integer column
(`exact_int_targets`, the converter's own selector) is charged its values plus a one-byte mask,
on a resident table only. Anything the schema cannot
bound (an extension type, a type the table does not name) is charged zero, because a false
refusal is a function break and a missed one only runs with the unverified notice. No data is read
and no row is counted: the guard sees the schema, row counts and buffer addresses only. So the
check can only refuse (bound over the kill ceiling `H`) or leave the fit unverified: never `FIT`.
`resident_fit_verdict` stays the one place the ceilings are compared; this module gathers facts.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline._resident_bytes import (
    TableBytesSpec,
    caller_table_spec,
    fit_bound_bytes,
    lazy_spec,
    lower_bound_bytes,
    serial_floor,
)
from decoy_engine.profile import LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._errors import ExecutionError
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution._pipeline_routing import BoundedAdmission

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
    from decoy_engine.execution._fk_keys import exact_read_columns

    lossless = rf.ctx_lossless(ctx)
    resident = {
        n: caller_table_spec(
            t, charge_pandas=False, exact_ints=exact_read_columns(t, lossless.for_table(n, t))
        )
        for n, t in ctx.caller_sources.items()
        if isinstance(t, pa.Table)
    }
    targets: dict[str, TableBytesSpec | None] = {}
    for name in _targets(ctx):
        if name in resident:
            targets[name] = None
        elif (spec := _lazy_target_spec(ctx.caller_sources.get(name))) is not None:
            targets[name] = spec
    return _verdict(
        serial_floor(resident, targets),
        serial_floor(resident, targets, bound=fit_bound_bytes),
        kill,
        len(targets),
    )


def _verdict(lower: int, fit_bound: int, kill: int, count: int) -> rf.ResidentFit:
    # No static estimate, so the ladder cannot answer `FIT`: the bound alone never proves a fit.
    facts = rf.ResidentFitFacts(
        table_count=count,
        lower_bound_bytes=lower,
        fit_bound_bytes=fit_bound,
        static_estimate_bytes=None,
        risk_columns=False,
        kill_ceiling_bytes=kill,
        complete=False,
        codes=rf.SEQUENTIAL_CODES,
    )
    return rf.resident_fit_verdict(facts)


def _targets(ctx: PipelineRunContext) -> tuple[str, ...]:
    """The mask tables whose pandas copy is a known term, in config order.

    `rf.conversion_shape_proven` decides: a table whose shape at conversion the source facts
    cannot give (a pending cast, transform or subset) counts only its resident input.
    """
    return tuple(n for n in ctx.table_kinds if rf.conversion_shape_proven(ctx, n))


def known_footer(source: object) -> tuple[int, pa.Schema] | None:
    """A lazy table's rows and schema from facts already known, or `None`; nothing is counted.

    A CSV or fixed-width source answers from its cached snapshot (the method is found by name,
    so this module imports no profile identity code); a Parquet source reads its footer.
    """
    cached = getattr(source, "cached_facts", None)
    if callable(cached):
        facts = cached()
        return None if facts is None else (facts.num_rows, facts.schema)
    if isinstance(source, LazySource):
        return rf.footer_or_none(source)
    return None


def _lazy_target_spec(source: object) -> TableBytesSpec | None:
    """A lazy table's spec from `known_footer`, or `None`.

    A lazy table is priced with no exact-integer reread: the reread is a floor only where the
    selector runs on the actual Arrow table (`LosslessInts.for_table`), and footer or snapshot
    counts can disagree with that table. A lower price can only miss a refusal.
    """
    footer = known_footer(source)
    return None if footer is None else lazy_spec(*footer)


def _refusal(fit: rf.ResidentFit, budget: int, *, sequential_reason: str) -> ExecutionError:
    from decoy_engine.execution._errors import PricedCapacity, fk_capacity_refusal

    bound, kill = fit.lower_bound_bytes, fit.kill_ceiling_bytes
    return fk_capacity_refusal(
        PricedCapacity(bound, bound, budget, kill, "sequential"),
        sequential_reason=sequential_reason,
        ooc_code=None,
    )


def check_before_whole_read(
    sources: Mapping[str, object],
    tables: Collection[str],
    admission: BoundedAdmission | None,
    *,
    budget_bytes: int | None,
) -> None:
    """Refuse a linked job the fallback would read whole for `sequential`, before the read.

    Only the footers of the selected lazy tables are proven bytes; a caller table is held by
    someone else and enters the fit figure only. A table with no known facts adds nothing.
    """
    if admission is None or not admission.sequential_only:
        return
    specs: list[TableBytesSpec] = []
    for name in tables:
        footer = known_footer(sources.get(name))
        if footer is not None:
            specs.append(lazy_spec(*footer, charge_pandas=False))
    specs.extend(
        caller_table_spec(t, charge_pandas=False)
        for t in sources.values()
        if isinstance(t, pa.Table)
    )
    kill = rf.kill_ceiling() if specs else None
    if kill is None:
        return
    fit = _verdict(lower_bound_bytes(specs), fit_bound_bytes(specs), kill, len(specs))
    if fit.verdict != rf.INSUFFICIENT:
        return
    from decoy_engine.execution.out_of_core import resolve_budget

    budget = resolve_budget(budget_bytes).budget_bytes
    raise _refusal(fit, budget, sequential_reason=reasons.route.PURE_MASK_FK)


def price(ctx: PipelineRunContext, decision: RouteDecision) -> None:
    """Refuse before the first mask phase, or announce that the fit is unverified."""
    from decoy_engine.execution._errors import sequential_fit_counts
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
        raise _refusal(fit, budget, sequential_reason=decision.route_reason)
    counts = sequential_fit_counts(bound, budget, kill)
    get_active_channel().warning(
        fit.code,
        reason=ReasonRecord.for_reason(
            ("route", fit.code), phase=Phase.RESOLVE, context=ReasonContext.build(counts=counts)
        ),
    )
    _logger.info("sequential fit unverified: %s %s", fit.code, counts)
