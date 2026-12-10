"""Provider and `ner` availability checks for the strategies a nested column runs.

The top-level checks (`check_unknown_provider`, `check_non_poolable_provider_with_pool_backend`,
`check_*_ner_available`) read a column's own strategy. A nested child (the single form or a rule)
runs a strategy of its own, so this module holds each child to the same refusals. Messages are the
registry summary plus the location, so no config value is echoed.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine.plan.checks._generate_columns import _located
from decoy_engine.plan.checks._strategy_sites import strategy_sites

__all__ = ["check_nested_faker_sites", "check_nested_ner_sites"]


def check_nested_faker_sites(config: dict[str, Any]) -> None:
    """Hold each nested faker child (single form or rule) to the two provider checks.

    A nested faker child always builds a pool, from its own provider or the column's. Text is the
    registry summary plus the location, so no config value is echoed.
    """
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    known = registry.known_providers()
    for site in strategy_sites(config):
        if not site.nested or site.strategy != "faker" or not isinstance(site.provider, str):
            continue  # a missing or non-string provider is `check_nested_rules`'s refusal
        where = f"table {site.table!r}, column {site.column!r}" + (
            "" if site.rule is None else f", rule {site.rule}"
        )
        if site.provider not in known:
            raise _located(str(reasons.plan.UNKNOWN_PROVIDER), site.provider_path, where)
        caps = registry.get_capabilities(site.provider)
        # A computed draw builds no pool; `check_computed_draws` owns its refusals.
        if not caps.poolable and caps.draw != "computed":
            code = str(reasons.plan.NON_POOLABLE_PROVIDER_WITH_POOL_BACKEND)
            raise _located(code, site.provider_path, where)


def check_nested_ner_sites(config: dict[str, Any]) -> None:
    """The `ner` availability checks (text_redact, text_mask) for nested children that opt in."""
    from decoy_engine.detection import ner

    for site in strategy_sites(config):
        strategy = site.strategy
        if (
            not site.nested
            or strategy not in ("text_redact", "text_mask")
            or not isinstance(site.config, dict)
        ):
            continue
        ner_cfg = site.config.get("ner")
        if not ner_cfg:
            continue
        refusal = None
        try:
            model = str(ner.resolve_column_ner(ner_cfg)[0])
            ner.ensure_ner_available(model, ner.NerSurface(strategy))
        except ner.NerUnavailableError as exc:
            refusal = exc
        if refusal is not None:  # raised outside the handler: no cause, no context
            where = f"table {site.table!r}, column {site.column!r}"
            raise _located(str(refusal.code), f"{site.config_path}.ner", where)
