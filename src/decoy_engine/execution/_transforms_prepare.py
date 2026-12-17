"""Prepare resident transform-bearing tables before routing.

Admission has to price the data that will actually run, so a resident table's
transforms are applied once, up front, and the result replaces the raw table in
the sources every later stage reads (routing, the probe, the adapter, validators,
fidelity, quarantine). A lazy table (a `LazySource` or one supplied only through
`source_loader`) is not prepared here: that would materialize it before the
admission decision. It stays raw, is transformed once when its route loads it, and
is never admitted to full-frame under `auto`.

`PreparedSources` records which tables are prepared, so every consumer transforms
only the tables still raw and a prepared table is never transformed twice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import pyarrow as pa

from decoy_engine.execution import _transforms
from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution._transforms_table import apply_resident_table
from decoy_engine.execution.pipeline import ResidentFit, check_pre_transform, resident_spec
from decoy_engine.io.source_dates import check_source_dates
from decoy_engine.profile import PreparedDeclaredSources
from decoy_engine.profile._readers import LazySource

__all__ = ["PreparedSources", "prepare_resident_transforms", "prepare_transform_sources"]


@dataclass(frozen=True)
class PreparedSources:
    """`sources` with every resident transform-bearing table replaced by its
    transformed table; `prepared` names them; `lazy` names the transform-bearing
    tables that stay raw (lazy or loader-supplied). `pre_transform_fit` is the unverified
    verdict of the bound checked before the copies, or `None` (see `check_pre_transform`).
    `raw_ranges` are the `(address, size)` buffer ranges of the raw tables the transforms replaced:
    `run_pipeline` keeps its `sources` argument bound until dispatch, so those bytes stay resident
    beside the transformed copies. Ranges only: holding the table here would keep it alive."""

    sources: dict[str, pa.Table | LazySource]
    prepared: frozenset[str]
    lazy: frozenset[str]
    pre_transform_fit: ResidentFit | None = None
    raw_ranges: tuple[tuple[int, int], ...] = ()


def prepare_transform_sources(
    config: Mapping[str, Any],
    caller_sources: Mapping[str, pa.Table | LazySource],
    *,
    declared: PreparedDeclaredSources,
    profile: Any,
    graph: Any,
    execution_mode: str,
    has_generate_table: bool,
    has_mask_table: bool,
    fidelity_report: bool,
    vault_writer: Any,
    post_validation: bool,
    resolved_substrate: str,
    sink: object | None = None,
) -> PreparedSources:
    """`run_pipeline`'s one call before routing: refuse what routing would refuse from
    the profile, graph and source residency alone (so a rejected run never transforms
    anything), then prepare the resident transform-bearing tables."""
    from decoy_engine.execution._transforms_admission import check_rejections_before_preparation

    check_rejections_before_preparation(
        config,
        caller_sources,
        profile,
        graph,
        execution_mode=execution_mode,
        has_generate_table=has_generate_table,
        has_mask_table=has_mask_table,
        sink=sink,
        fidelity_report=fidelity_report,
        vault_writer=vault_writer,
        post_validation=post_validation,
        resolved_substrate=resolved_substrate,
    )
    # The one transform copy site: price it before the first whole-table pandas copy.
    pre_transform_fit = check_pre_transform(config, caller_sources, graph, execution_mode)
    return replace(
        prepare_resident_transforms(config, caller_sources, declared=declared),
        pre_transform_fit=pre_transform_fit,
    )


def prepare_resident_transforms(
    config: Mapping[str, Any],
    caller_sources: Mapping[str, pa.Table | LazySource],
    *,
    declared: PreparedDeclaredSources,
) -> PreparedSources:
    bearing = transform_bearing_mask_tables(config)
    sources: dict[str, pa.Table | LazySource] = dict(caller_sources)
    prepared: set[str] = set()
    raw_ranges: list[tuple[int, int]] = []
    for name in sorted(bearing):
        source = sources.get(name)
        if isinstance(source, pa.Table):
            _transforms.check_transform_source_schema(config, name, source.schema)
            # The raw table, before the pandas copy: a transform such as `dedupe` can turn
            # two distinct source ticks into one day and hide the bad one from the later door.
            check_source_dates(
                source, table=name, date_read=declared.date_read(name, source.schema)
            )
            raw_ranges.extend(resident_spec(source, charge_pandas=False).buffer_ranges)
            sources[name] = apply_resident_table(config, name, source)
            prepared.add(name)
        # The raw table is no longer referenced from `sources`; the caller's own
        # mapping still owns it, so `raw_ranges` keeps its bytes in the sequential floor.
    return PreparedSources(
        sources=sources,
        prepared=frozenset(prepared),
        lazy=frozenset(bearing - prepared),
        raw_ranges=tuple(raw_ranges),
    )
