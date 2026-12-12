"""Plan-time checks for `strategy: faker` columns on a computed provider (uuid, random_int_range,
random_choice): the draw arguments, the cardinality mode and the namespace.

A computed draw is a keyed function of the source value or the row number, so it has no pool and
no source-cardinality modes. The arguments are read by the same parser the run uses
(`generation.pool.parse_computed_draw`), so a config that compiles is a config that runs.
Messages name the table, column and field and never the supplied bounds or elements.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine.generation.pool import (
    COMPUTED_NAMESPACE_MARKER,
    DrawRefusal,
    draw_kwargs,
    parse_computed_draw,
)
from decoy_engine.plan._checks import check_non_poolable_provider_with_pool_backend
from decoy_engine.plan.checks._generate_columns import _located
from decoy_engine.plan.checks._strategy_sites import strategy_sites

__all__ = ["check_computed_draws", "check_edge_case_cardinality", "check_pool_routing"]


def _is_computed(provider: Any) -> bool:
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    return (
        isinstance(provider, str)
        and registry.has(provider)
        and registry.get_capabilities(provider).draw == "computed"
    )


def check_computed_draws(config: dict[str, Any]) -> None:
    """Refuse a faker column or nested faker rule whose computed draw cannot run: a reserved
    namespace (a faker column), a cardinality mode other than reuse (a faker column), or
    arguments outside the contract (either)."""
    for site in strategy_sites(config):
        if site.strategy != "faker":
            continue
        where = f"table {site.table!r}, column {site.column!r}" + (
            f", rule {site.rule}" if site.rule is not None else ""
        )
        col = site.entry
        if not site.nested:
            namespace = col.get("namespace")
            if isinstance(namespace, str) and COMPUTED_NAMESPACE_MARKER in namespace:
                path = f"tables.{site.table}.columns.{site.column}.namespace"
                raise _located(str(reasons.plan.COMPUTED_DRAW_NAMESPACE_RESERVED), path, where)
        if not _is_computed(site.provider):
            continue
        if site.cardinality_mode not in (None, "reuse"):
            path = f"tables.{site.table}.columns.{site.column}.cardinality_mode"
            raise _located(str(reasons.plan.COMPUTED_DRAW_MODE_UNSUPPORTED), path, where)
        provider_config = site.config
        if provider_config is not None and not isinstance(provider_config, dict):
            raise _located(
                str(reasons.plan.COMPUTED_DRAW_ELEMENTS_INVALID), site.config_path, where
            )
        found = parse_computed_draw("mask", str(site.provider), draw_kwargs(provider_config))
        if isinstance(found, DrawRefusal):
            code = (
                reasons.plan.COMPUTED_DRAW_RANGE_INVALID
                if found.kind == "range"
                else reasons.plan.COMPUTED_DRAW_ELEMENTS_INVALID
            )
            raise _located(str(code), site.config_path, where)


def check_edge_case_cardinality(config: dict[str, Any]) -> None:
    """Refuse match and scale cardinality on an edge-case provider.

    Its pool repeats a fixed catalogue, so a target drawn from pool slots can land on fewer distinct
    values than asked, and a target above the catalogue size can never be met. Deterministic columns
    skip the cardinality modes at run time, so they are not refused here.
    """
    from decoy_engine.contracts.value_keyed import resolve_deterministic
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.providers_v2.edge_cases import EdgeCaseAdapter

    registry = get_default_registry()
    for site in strategy_sites(config):
        provider = site.provider
        if site.strategy != "faker" or not (isinstance(provider, str) and registry.has(provider)):
            continue
        if not isinstance(registry.get_adapter(provider), EdgeCaseAdapter):
            continue
        if site.cardinality_mode in (
            "match_source_cardinality",
            "scale_source_cardinality",
        ) and not resolve_deterministic(site.entry):
            path = f"tables.{site.table}.columns.{site.column}.cardinality_mode"
            where = f"table {site.table!r}, column {site.column!r}" + (
                f", rule {site.rule}" if site.rule is not None else ""
            )
            raise _located(str(reasons.runtime.CARDINALITY_TARGET_EXCEEDS_POOL), path, where)


def check_pool_routing(config: dict[str, Any]) -> None:
    """The pool-routing refusals as one group, so both compile entry points run the same order."""
    check_non_poolable_provider_with_pool_backend(config)
    check_computed_draws(config)
    check_edge_case_cardinality(config)
