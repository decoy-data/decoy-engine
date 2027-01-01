"""The caller `LazySource` inputs a run reads whole before routing (`resident_fallback`).

`run_pipeline(resident_fallback=True)` turns this pre-pass on for a plain `auto` run.
`build_run_context` calls it after every config-only check and key admission, on the run's own
post-subset routing facts, so a bad config fails before any whole read. Every rule is an existing owner
answering, never a copy: the bounded profiler, the exact plan compiler, the relationship graph,
the router's own `bounded_admission` (sequential eligibility, cycle test, out-of-core admission
and its dtype hazard check), the declared-casting contract and `post_scan_gate_applies`. The
pre-pass is a step inside the run: it is not exported and not an entry point.

Why a relationship job needs the whole bounded-eligible answer: a lazy table gives the size
estimator no sample, so a relationship job with no bounded route would be rejected before read
where the resident run fits and runs full frame.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.config import classify_table_kinds
from decoy_engine.execution._pipeline_sources import materialize_source
from decoy_engine.execution.pipeline._memory_notice import (
    consider_fallback,
    held_reason,
    price_bytes,
)
from decoy_engine.execution.pipeline._resident_fit import check_pre_read
from decoy_engine.execution.pipeline._routing_facts import RoutingFacts, build_routing_facts
from decoy_engine.execution.pipeline._sequential_fit import check_before_whole_read
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_routing import BoundedAdmission
    from decoy_engine.execution.pipeline._subset_stage import SubsetStageScope
    from decoy_engine.providers_v2 import ProviderRegistry


@dataclass(frozen=True)
class FallbackTables:
    """The lazy tables read whole, and the bounded admission they came from (`None` when the
    job has no relationship answer)."""

    names: frozenset[str]
    admission: BoundedAdmission | None


def read_resident_fallback(
    config: dict[str, Any],
    facts: RoutingFacts,
    *,
    rebuild: Callable[[Mapping[str, pa.Table | LazySource], SubsetStageScope | None], RoutingFacts]
    | None,
    out_of_core_budget_bytes: int | None = None,
    use_byte_estimate_routing: bool = True,
    **run_values: Any,
) -> RoutingFacts:
    """`facts` with each lazy table the run cannot keep lazy read whole.

    `facts.caller_sources` is the map the run executes, after any subset selection, so a whole
    read covers only the rows the run keeps. A subset run keeps its facts and swaps the tables in,
    because the selection already staged them. Without a subset, `rebuild` makes the facts again
    over the resident tables, as a run handed those tables would.
    """
    from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables

    sources = facts.caller_sources
    selection = resident_fallback_tables(config, sources, facts=facts, **run_values)
    if not selection.names:
        return facts
    # Before the whole read: a footer lower bound beyond the kill ceiling refuses with nothing read.
    check_pre_read(config, sources, selection.names, graph=facts.graph)
    check_before_whole_read(
        sources, selection.names, selection.admission, budget_bytes=out_of_core_budget_bytes
    )
    # Before the whole read: the one memory notice, from the facts already in hand.
    sequential = selection.admission is not None and selection.admission.sequential_only
    kinds = classify_table_kinds(config)
    need = price_bytes(facts.profile, kinds, sources, "sequential" if sequential else "full_frame")
    # Only a job the router judges by its byte estimate can be refused or admitted on it.
    reason = None
    if use_byte_estimate_routing and "generate" not in kinds.values():
        reason = held_reason(
            selection.admission,
            fidelity_report=run_values["fidelity_report"],
            post_validation=run_values["post_validation"],
        )
    consider_fallback(
        need,
        sources,
        reason=reason,
        budget_bytes=out_of_core_budget_bytes,
        input_shrinks=bool(transform_bearing_mask_tables(config)),
    )
    resident = {n: materialize_source(v) if n in selection.names else v for n, v in sources.items()}
    if rebuild is None:
        return replace(facts, caller_sources=resident)
    return rebuild(resident, None)


def resident_fallback_tables(
    config: dict[str, Any],
    sources: Mapping[str, pa.Table | LazySource],
    *,
    engine_version: str,
    base_dir: str | Path | None,
    instance_default_locale: Any,
    fidelity_report: bool,
    post_validation: bool,
    vault_writer: Any,
    sink: object | None = None,
    registry: ProviderRegistry | None = None,
    source_loader_schemas: Mapping[str, Any] | None = None,
    facts: RoutingFacts | None = None,
) -> FallbackTables:
    """The caller `LazySource` names the run cannot keep lazy; a subset of the lazy `sources`.

    Reads no data row beyond the bounded profile. The arguments are the run's own values and the
    routing facts come from the one function the run context calls, over every caller source, so
    the job profiled and compiled here is the job the run executes.
    """
    from decoy_engine.config import classify_table_kinds, post_scan_gate_applies
    from decoy_engine.declared_casting import declared_needs_resident
    from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract

    candidates = {name: src for name, src in sources.items() if isinstance(src, LazySource)}
    if not candidates:
        return FallbackTables(frozenset(), None)
    if vault_writer is not None:
        # A vault run reads every lazy candidate whole: a lazy table gives routing no fit
        # estimate, so the fallback charges input bytes only. The full-frame executor may still
        # choose auto-chunk afterwards.
        return FallbackTables(frozenset(candidates), None)
    kinds = classify_table_kinds(config)
    keep = {name for name in candidates if kinds.get(name) == "mask"}
    declared = compile_declared_casting_contract(config)
    if declared is not None and declared_needs_resident(config):
        keep -= {column.table for column in declared.columns}
    if post_scan_gate_applies(config):
        # A lazy transform-bearing table defers the gate to report-only.
        keep -= transform_bearing_mask_tables(config)
    if keep and config.get("relationships"):
        from decoy_engine.providers_v2 import get_default_registry

        resolved_registry = registry if registry is not None else get_default_registry()
        facts = facts or build_routing_facts(
            config,
            sources,
            registry=resolved_registry,
            source_loader_schemas=source_loader_schemas,
            engine_version=engine_version,
            base_dir=base_dir,
            instance_default_locale=instance_default_locale,
        )
        admission = _relationship_admission(
            config,
            facts,
            sources,
            registry=resolved_registry,
            fidelity_report=fidelity_report,
            post_validation=post_validation,
            sink=sink,
            table_kinds=kinds,
            source_loader_schemas=source_loader_schemas,
        )
        if admission is not None and not admission.admitted:
            return FallbackTables(frozenset(candidates), admission)
        return FallbackTables(frozenset(candidates) - keep, admission)
    return FallbackTables(frozenset(candidates) - keep, None)


def _relationship_admission(
    config: dict[str, Any],
    facts: RoutingFacts,
    sources: Mapping[str, pa.Table | LazySource],
    *,
    registry: ProviderRegistry,
    fidelity_report: bool,
    post_validation: bool,
    table_kinds: dict[str, str],
    sink: object | None = None,
    source_loader_schemas: Mapping[str, Any] | None = None,
) -> BoundedAdmission | None:
    """The router's own bounded admission for this job, or `None` when it has no relationships."""
    from decoy_engine.execution import _pipeline_routing as routing

    if not facts.profile.relationships:
        return None
    return routing.bounded_admission(
        facts.profile,
        plan=facts.plan,
        registry=registry,
        graph=facts.graph,
        caller_sources=dict(sources),
        config=config,
        table_kinds=table_kinds,
        has_generate_table="generate" in table_kinds.values(),
        has_mask_table=True,
        sink=sink,
        fidelity_report=fidelity_report,
        post_validation=post_validation,
        vault_writer=None,
        source_loader_schemas=source_loader_schemas,
    )
