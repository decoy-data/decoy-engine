"""The Faker functions of the caller that a job draws from.

A function registered in this process does not exist in the child of an isolated run, which would
draw the built-in values in its place.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.config import generate_columns_of
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.checks._strategy_sites import provider_sites

__all__ = ["refuse_functions_of_the_caller", "registered_functions_of"]


def _generate_sites(config: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for table in config.get("tables") or ():
        for column in generate_columns_of(table):
            yield f"tables.{table.get('name')}.generate_columns.{column.get('name')}", column


def _registered(provider: str, options: Any) -> Iterator[str]:
    """`provider`, or the providers a composite draws from, when a registered function draws it."""
    from decoy_engine.providers_v2 import faker_callback_reachable, get_default_registry

    registry = get_default_registry()
    composite = COMPOSITES.get(provider)
    given = options if isinstance(options, Mapping) and composite is None else {}
    for name in (provider,) if composite is None else composite.draws:
        if registry.has(name) and faker_callback_reachable(
            name, registry.get_adapter(name), given.get("locale"), given
        ):
            yield name


def registered_functions_of(config: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each place of `config` that draws from a registered function: its path, and the name the
    function is registered under."""
    from decoy_engine.generation._admission import faker_column_is_built_in
    from decoy_engine.internal.faker_setup import has_custom_faker_override

    for site in provider_sites(config):
        for name in _registered(site.provider, site.options):
            yield site.path, name
    for path, column in _generate_sites(config):
        if column.get("type") == "provider" and isinstance(column.get("provider"), str):
            for name in _registered(column["provider"], {"locale": column.get("locale")}):
                yield f"{path}.provider", name
        elif column.get("type") == "faker" and not faker_column_is_built_in(column, None):
            # A name that Faker does not have draws `word`.
            name = str(column.get("faker_type", "word"))
            yield f"{path}.faker_type", name if has_custom_faker_override(name) else "word"


def refuse_functions_of_the_caller(config: Mapping[str, Any]) -> None:
    """Refuse a job for an isolated run that draws from a function registered in this process.

    Raises:
        PlanCompileError: `path` names the column and `reference` the registered name.
    """
    from decoy_engine.providers_v2.option_lists import PROVIDER_OPTION_KEYS

    for path, name in registered_functions_of(config):
        text = None
        if name in PROVIDER_OPTION_KEYS:
            text = SafeText.literal_template(
                "The job draws from the function that you registered for {provider}. An isolated run "
                "cannot take it along: call run_pipeline, or remove the function.",
                texts={"provider": PROVIDER_OPTION_KEYS[name].name},
            )
        raise PlanCompileError(
            code=reasons.plan.ISOLATED_FUNCTION_NOT_CARRIED, path=path, text=text, reference=name
        )
