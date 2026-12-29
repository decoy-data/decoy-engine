"""The options each mask strategy reads, and the plan check that refuses any other option or value.

A `provider_config` key (a nested child's `strategy_config` key, a key of a `composite_custom`
bundle item or of the `derived` bounds) that the engine does not read is refused with
`strategy_option_unknown`. The rule needs the config alone, so `decoy validate`, `compile_plan` and
`run_pipeline` refuse the same config. The refusal names the strategy, the options it takes and the
closest of them when the key looks like a misspelling. All of that is engine-owned text: a key the
config wrote can hold user text, so it is never shown, and the path ends at the mapping that
holds it.

The values are judged after the keys, by `_option_values`.

The lists are `transforms.option_lists` (strategies) and `providers_v2.option_lists` (built-in
providers).

Pattern: closed schema validation (JSON Schema `additionalProperties: false`).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.group_options import effective_entries
from decoy_engine.contracts.option_row import OptionRow, joined_names
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan._pool_size import resolve_pool_size
from decoy_engine.plan.checks._option_values import check_option_values
from decoy_engine.plan.checks._strategy_sites import (
    StrategySite,
    site_segments,
    strategy_sites,
)
from decoy_engine.plan.column_access import ProviderBindings
from decoy_engine.providers_v2.option_lists import BUNDLE_ITEM_KEYS, PROVIDER_OPTION_KEYS
from decoy_engine.transforms.option_lists import DERIVED_BOUNDS_KEYS, STRATEGY_OPTION_KEYS

__all__ = ["check_strategy_options", "is_callers_provider"]

_CLOSE_ENOUGH = 0.7
_LONGEST_COMPARED = 64


@dataclass(frozen=True)
class _Mapping:
    """One mapping of the config to check: where it is, what reads it, and the options it takes."""

    keys: Mapping[Any, Any]
    segments: tuple[Any, ...]
    reader: object
    options: tuple[SafeText, ...]


def _provider_row(provider: Any, options: Any, registry: Any) -> OptionRow | None:
    """The options of `provider`, or None when it is not the engine's own provider in this run.

    A caller can rebind a built-in name with `ProviderRegistry.override` or
    `register_faker_provider_v2`. The engine cannot know the options of such a provider. `options`
    are what the column or item sets: a locale or an option can select the adapter that draws."""
    from decoy_engine.providers_v2 import faker_callback_reachable, get_default_registry

    if not isinstance(provider, str) or provider not in PROVIDER_OPTION_KEYS:
        return None
    default = get_default_registry()
    adapter = default.get_adapter(provider)
    if registry is not None and not (
        registry.has(provider) and registry.get_adapter(provider) is adapter
    ):
        return None
    chosen = options if isinstance(options, Mapping) else {}
    if faker_callback_reachable(provider, adapter, chosen.get("locale"), chosen):
        return None
    return PROVIDER_OPTION_KEYS[provider]


def is_callers_provider(site: StrategySite, registry: Any) -> bool:
    """Whether a `faker` site draws with a provider of the caller, which owns its option names."""
    row = _provider_row(site.provider, site.config, registry)
    return isinstance(site.provider, str) and row is None


def _adapter(provider: str) -> Any:
    """The adapter of a provider that `_provider_row` knows, which is the engine's own."""
    from decoy_engine.providers_v2 import get_default_registry

    return get_default_registry().get_adapter(provider)


def _strategy_options(
    site: StrategySite, composite: bool, pooled: bool, registry: Any
) -> tuple[SafeText, ...] | None:
    """The options `site` takes, or None when its provider's options are not known here."""
    own = STRATEGY_OPTION_KEYS[site.strategy].options
    if composite or site.strategy == "faker":
        provider = _provider_row(site.provider, site.config, registry)
        if provider is None:
            return None
        # A composite writes its members whatever strategy they name, so that strategy's options
        # are not read. It draws from its own tables or fixed pools, so no pool setting is either.
        return provider.options if composite else (*own, *provider.options)
    if site.strategy == "nested":
        # The `rules` form names the children there, and the single form uses the other keys.
        # Both take `pool_size` when a `faker` child draws with it.
        return tuple(
            o
            for o in own
            if (pooled if str(o) == "pool_size" else (str(o) == "rules") is site.has_rules)
        )
    return own


def _reader(site: StrategySite, composite: bool, registry: Any) -> object:
    name = STRATEGY_OPTION_KEYS[site.strategy].name
    by_provider = composite or site.strategy == "faker"
    provider = _provider_row(site.provider, site.config, registry) if by_provider else None
    if provider is not None:
        return SafeText.literal_template(
            "The {name} strategy with provider {provider}",
            texts={"name": name, "provider": provider.name},
        )
    return SafeText.literal_template("The {name} strategy", texts={"name": name})


def _bundle_items(
    site: StrategySite, registry: Any
) -> Iterator[tuple[Mapping[Any, Any], tuple[Any, ...], OptionRow | None]]:
    """The items of a `composite_custom` bundle: the item, its place and its provider's row."""
    if site.provider != "composite_custom" or not _provider_row(site.provider, None, registry):
        return
    bundle = site.config.get("bundle") if isinstance(site.config, Mapping) else None
    for index, item in enumerate(bundle if isinstance(bundle, list) else ()):
        if isinstance(item, Mapping):
            row = _provider_row(item.get("provider"), item.get("config"), registry)
            yield item, (*site_segments(site), "bundle", index), row


def _bundle_mappings(site: StrategySite, registry: Any) -> Iterator[_Mapping]:
    """The items of a `composite_custom` bundle and the provider options each one holds."""
    for item, at, row in _bundle_items(site, registry):
        yield _Mapping(item, at, BUNDLE_ITEM_KEYS.name, BUNDLE_ITEM_KEYS.options)
        config = item.get("config")
        if config is not None and not isinstance(config, Mapping):
            raise _not_a_mapping(config_root_position(*at, "config"))
        if isinstance(config, Mapping) and row is not None:
            reader = SafeText.literal_template("The {name} provider", texts={"name": row.name})
            yield _Mapping(config, (*at, "config"), reader, row.options)


def _mappings(
    config: Mapping[str, Any], bindings: ProviderBindings, registry: Any
) -> Iterator[_Mapping]:
    sites = tuple(strategy_sites(config))
    # The columns with a `faker` child, which draws from a pool of the column's `pool_size`.
    pooled = {id(site.entry) for site in sites if site.nested and site.strategy == "faker"}
    for site in sites:
        if not site.nested or site.strategy == "faker":
            # Compile and the run read the size too, so validation refuses the same value.
            sized = {"provider_config": site.config} if site.nested else dict(site.entry)
            resolve_pool_size(sized, table_name=site.table, col_name=site.column)
        if site.config is None:
            continue
        if not isinstance(site.config, Mapping):
            raise _not_a_mapping(config_root_position(*site_segments(site)))
        if not isinstance(site.strategy, str) or site.strategy not in STRATEGY_OPTION_KEYS:
            continue
        composite = not site.nested and bindings.is_composite(site.table, site.column)
        options = _strategy_options(site, composite, id(site.entry) in pooled, registry)
        if options is not None:
            yield _Mapping(
                site.config, site_segments(site), _reader(site, composite, registry), options
            )
        yield from _bundle_mappings(site, registry)
        bounds = site.config.get("bounds") if site.strategy == "derived" else None
        if isinstance(bounds, Mapping):
            row = DERIVED_BOUNDS_KEYS
            yield _Mapping(bounds, (*site_segments(site), "bounds"), row.name, row.options)


def _closest(key: Any, options: tuple[SafeText, ...]) -> SafeText | None:
    """The option `key` most likely misspells, or None when none is close."""
    if not isinstance(key, str) or len(key) > _LONGEST_COMPARED:
        return None
    plain = key.strip().lower().replace("-", "_").replace(" ", "_")
    by_name = {str(option): option for option in options}
    found = get_close_matches(plain, by_name, n=1, cutoff=_CLOSE_ENOUGH)
    return by_name[found[0]] if found else None


def _text(found: _Mapping, close: SafeText | None) -> object:
    if not found.options:
        return SafeText.literal_template(
            "{reader} takes no options, and one is set.", texts={"reader": found.reader}
        )
    texts = {"reader": found.reader, "listed": joined_names(found.options), "close": close}
    if close is None:
        return SafeText.literal_template(
            "{reader} does not know one of the options set. It takes: {listed}.", texts=texts
        )
    return SafeText.literal_template(
        "{reader} does not know one of the options set. Did you mean {close}? It takes: {listed}.",
        texts=texts,
    )


def _not_a_mapping(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.WRONG_TYPE, expected=Expected.MAPPING)
    text = SafeText.const("The options of a strategy or provider are not a mapping of names.")
    return refusal_error(reasons.plan.STRATEGY_OPTION_UNKNOWN, refusal, text=text)


def _refusal(at: ConfigPosition, text: object) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES)
    return refusal_error(reasons.plan.STRATEGY_OPTION_UNKNOWN, refusal, text=text)


def _group_options(config: Mapping[str, Any]) -> dict[tuple[Any, Any], Any]:
    """The options each column draws with. A member of a composite group draws with those of all."""
    return {
        (table.get("name", "?"), entry.get("name", "?")): entry.get("provider_config")
        for table in config.get("tables") or ()
        if isinstance(table, Mapping)
        for entry in effective_entries(
            [c for c in table.get("columns") or () if isinstance(c, Mapping)]
        )
    }


def _check_values(site: StrategySite, composite: bool, registry: Any, drawn: Any) -> None:
    """Judge the values of one column or nested child, and of the bundle items it holds. The values
    of a composite member are judged beside `drawn`, the options of its group, and the refusal is at
    the column that writes the value."""
    options = site.config if isinstance(site.config, Mapping) else {}
    row, segments = STRATEGY_OPTION_KEYS[site.strategy], site_segments(site)
    strategy = SafeText.literal_template("the {name} strategy", texts={"name": row.name})
    if not composite and site.strategy != "faker":
        check_option_values(row, strategy, row.written(options), segments, site)
        return
    provider = _provider_row(site.provider, options, registry)
    if provider is None:
        return
    written = provider.written(options)
    judged = provider
    # A composite writes its members, so the options of their strategy are unused.
    if composite:
        group = provider.written(drawn if isinstance(drawn, Mapping) else {})
        elsewhere = group.keys() - written.keys()
        own = tuple(spec for spec in provider.specs if str(spec.name) not in elsewhere)
        judged, written = OptionRow(provider.name, own), {**written, **group}
    else:
        written |= row.written(options)
        adapter = _adapter(site.provider)
        check_option_values(row, strategy, written, segments, site, adapter)
    check_option_values(judged, _provider_name(provider), written, segments, site)
    for item, at, item_row in _bundle_items(site, registry):
        given = item.get("config")
        if item_row is not None:
            written = item_row.written(given) if isinstance(given, Mapping) else {}
            check_option_values(item_row, _provider_name(item_row), written, (*at, "config"), site)


def _provider_name(row: OptionRow) -> object:
    return SafeText.literal_template("the {name} provider", texts={"name": row.name})


def check_strategy_options(
    config: Mapping[str, Any], bindings: ProviderBindings, registry: Any
) -> None:
    """Refuse the first column, nested child or bundle item that sets an option nothing reads, then
    the first column or nested child that sets an option to a value its strategy cannot use.

    `registry` is the provider registry of the run (`None`: the default one). `bindings` are the
    config's bindings under it: they say which column is a composite member. The options of a
    provider that the caller registered or rebound are not checked.

    Raises:
        PlanCompileError: `strategy_option_unknown`, a refusal of the column's `pool_size`, or
            the reason in the description of the option (`strategy_option_value_invalid` when it
            has none of its own).
    """
    for found in _mappings(config, bindings, registry):
        known = {str(option) for option in found.options}
        unknown = [key for key in found.keys if key not in known]
        if unknown:
            text = _text(found, _closest(unknown[0], found.options))
            raise _refusal(config_root_position(*found.segments), text)
    drawn = _group_options(config)
    for site in strategy_sites(config):
        if isinstance(site.strategy, str) and site.strategy in STRATEGY_OPTION_KEYS:
            composite = not site.nested and bindings.is_composite(site.table, site.column)
            _check_values(site, composite, registry, drawn.get((site.table, site.column)))
