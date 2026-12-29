"""The Faker functions of the caller that a job draws from.

A function registered in this process does not exist in the child of an isolated run, which would
draw the built-in values in its place.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.config import generate_columns_of
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._strategy_sites import StrategySite, site_segments, strategy_sites

__all__ = ["refuse_functions_of_the_caller", "registered_functions_of"]

_Place = tuple[Any, ...]


def _mask_draws(site: StrategySite) -> Iterator[tuple[_Place, Any, Any]]:
    """Where a masked column or a nested child names a provider, the provider and its options."""
    if site.nested and site.strategy != "faker":
        return
    own = site_segments(site)
    column = ("tables", Name(site.table), "columns", Name(site.column), "provider")
    yield (*own, "provider") if site.rule is not None else column, site.provider, site.config
    bundle = site.config.get("bundle") if isinstance(site.config, Mapping) else None
    if site.provider == "composite_custom" and isinstance(bundle, list):
        for index, item in enumerate(bundle):
            if isinstance(item, Mapping):
                place = (*own, "bundle", index, "provider")
                yield place, item.get("provider"), item.get("config")


def _registered(provider: Any, options: Any) -> Iterator[str]:
    """`provider`, or the providers a composite draws from, when a registered function draws it."""
    from decoy_engine.providers_v2 import faker_callback_reachable, get_default_registry

    registry = get_default_registry()
    composite = COMPOSITES.get(provider) if isinstance(provider, str) else None
    given = options if isinstance(options, Mapping) and composite is None else {}
    for name in (provider,) if composite is None else composite.draws:
        if registry.has(name) and faker_callback_reachable(
            name, registry.get_adapter(name), given.get("locale"), given
        ):
            yield name


def _generate_draws(table: Mapping[str, Any]) -> Iterator[tuple[_Place, str]]:
    from decoy_engine.generation._admission import faker_column_is_built_in
    from decoy_engine.internal.faker_setup import has_custom_faker_override

    for column in generate_columns_of(table):
        place = ("tables", Name(table.get("name")), "generate_columns", Name(column.get("name")))
        if column.get("type") == "provider":
            for name in _registered(column.get("provider"), {"locale": column.get("locale")}):
                yield (*place, "provider"), name
        elif column.get("type") == "faker" and not faker_column_is_built_in(column, None):
            # A name that Faker does not have draws `word`.
            name = str(column.get("faker_type", "word"))
            yield (*place, "faker_type"), name if has_custom_faker_override(name) else "word"


def registered_functions_of(config: Mapping[str, Any]) -> Iterator[tuple[_Place, str]]:
    """Each place of `config` that draws from a registered function, for `config_root_position`,
    and the name the function is registered under."""
    for site in strategy_sites(config):
        for place, provider, options in _mask_draws(site):
            for name in _registered(provider, options):
                yield place, name
    for table in config.get("tables") or ():
        yield from _generate_draws(table)


def _refusal(at: ConfigPosition, name: str) -> PlanCompileError:
    from decoy_engine.providers_v2.option_lists import PROVIDER_OPTION_KEYS

    text = None
    if name in PROVIDER_OPTION_KEYS:
        text = SafeText.literal_template(
            "The job draws from the function that you registered for {provider}. An isolated run "
            "cannot take it along: call run_pipeline, or remove the function.",
            texts={"provider": PROVIDER_OPTION_KEYS[name].name},
        )
    return refusal_error(
        reasons.plan.ISOLATED_FUNCTION_NOT_CARRIED,
        config_refusal(at, Problem.NOT_ALLOWED),
        text=text,
        reference=name,
    )


def refuse_functions_of_the_caller(config: Mapping[str, Any]) -> None:
    """Refuse a job for an isolated run that draws from a function registered in this process.

    Raises:
        PlanCompileError: `path` names the column and `reference` the registered name.
    """
    for place, name in registered_functions_of(config):
        raise _refusal(config_root_position(*place), name)
