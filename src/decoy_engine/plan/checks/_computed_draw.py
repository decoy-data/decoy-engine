"""Plan-time checks for `strategy: faker` columns on a computed provider (uuid, random_int_range,
random_choice): the draw arguments, the cardinality mode and the namespace.

A computed draw is a keyed function of the source value or the row number, so it has no pool and
no source-cardinality modes. The arguments are read by the same parser the run uses
(`generation.pool.parse_computed_draw`), so a config that compiles is a config that runs.
Messages name the table, column and field and never the supplied bounds or elements.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from decoy_engine import reasons
from decoy_engine.config._namespaces import engine_namespace
from decoy_engine.generation.pool import (
    COMPUTED_NAMESPACE_MARKER,
    DrawRefusal,
    draw_kwargs,
    parse_computed_draw,
)
from decoy_engine.plan._checks import check_non_poolable_provider_with_pool_backend
from decoy_engine.plan.checks._generate_columns import _located
from decoy_engine.plan.checks._letter_case import check_letter_case
from decoy_engine.plan.checks._strategy_sites import strategy_sites

__all__ = ["check_computed_draws", "check_pool_routing"]


def _is_computed(provider: Any) -> bool:
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    return (
        isinstance(provider, str)
        and registry.has(provider)
        and registry.get_capabilities(provider).draw == "computed"
    )


def _written_namespaces(config: dict[str, Any]) -> Iterator[tuple[str, str, Any]]:
    """Every namespace the config writes, as ``(where, path, name)``; neither text holds it."""
    for site in strategy_sites(config):
        where = f"table {site.table!r}, column {site.column!r}"
        if site.rule is not None:
            where += f", rule {site.rule}"
        base = site.config_path.rsplit(".", 1)[0]
        yield where, f"{base}.namespace", site.namespace
    block = config.get("namespaces")
    for position, name in enumerate(block if isinstance(block, dict) else ()):
        yield f"namespaces entry {position}", "namespaces", name
    for index, edge in enumerate(config.get("relationships") or []):
        if isinstance(edge, dict):
            path = f"relationships.{index}.namespace"
            yield f"relationship {index}", path, edge.get("namespace")


def check_engine_namespaces(config: dict[str, Any]) -> None:
    """Refuse a namespace reserved for the engine on every path that a config writes one."""
    for where, path, name in _written_namespaces(config):
        if not isinstance(name, str) or not engine_namespace(name):
            continue
        code = (
            reasons.plan.COMPUTED_DRAW_NAMESPACE_RESERVED
            if COMPUTED_NAMESPACE_MARKER in name
            else reasons.plan.NAMESPACE_RESERVED
        )
        raise _located(str(code), path, where)


def check_computed_draws(config: dict[str, Any]) -> None:
    """Refuse an engine namespace on any path, then a faker column or nested faker rule whose
    computed draw cannot run: a cardinality mode other than reuse (a faker column), or arguments
    outside the contract (either)."""
    check_engine_namespaces(config)
    for site in strategy_sites(config):
        if site.strategy != "faker":
            continue
        where = f"table {site.table!r}, column {site.column!r}" + (
            f", rule {site.rule}" if site.rule is not None else ""
        )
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


def check_pool_routing(config: dict[str, Any]) -> None:
    """The pool-routing refusals as one group, so both compile entry points run the same order."""
    check_letter_case(config)  # before the computed and pool codes: the narrower refusal
    check_non_poolable_provider_with_pool_backend(config)
    check_computed_draws(config)
