"""The options each mask strategy reads, and the plan check that refuses any other.

A `provider_config` key (a nested child's `strategy_config` key, a key of a `composite_custom`
bundle item or of the `derived` bounds) that the engine does not read is refused with `strategy_option_unknown`. The rule
needs the config alone, so `decoy validate`, `compile_plan` and `run_pipeline` refuse the same
config before any data is read. The refusal names the strategy, the options it takes and the
closest of them when the key looks like a misspelling. All of that is engine-owned text: a key the
config wrote can hold user text, so it is never shown, and the path ends at the mapping that
holds it.

This module is the one list of option names. `tests/sentry/test_strategy_option_readers.py` fails
when engine code reads a name that is not here, or when a name here has no reader.

Pattern: closed schema validation (JSON Schema `additionalProperties: false`).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, cast

from decoy_engine import reasons
from decoy_engine._config_text import Name, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.checks._strategy_sites import StrategySite, strategy_sites

__all__ = [
    "BUNDLE_ITEM_KEYS",
    "DERIVED_BOUNDS_KEYS",
    "PROVIDER_OPTION_KEYS",
    "STRATEGY_OPTION_KEYS",
    "OptionRow",
    "check_strategy_options",
]


@dataclass(frozen=True)
class OptionRow:
    """One strategy or provider and the options it reads, as engine-owned text."""

    name: SafeText
    options: tuple[SafeText, ...]

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(str(option) for option in self.options)


def _row(name: object, *options: object) -> OptionRow:
    return OptionRow(cast(SafeText, name), cast("tuple[SafeText, ...]", options))


def _table(*rows: OptionRow) -> Mapping[str, OptionRow]:
    return {str(row.name): row for row in rows}


# The options of each mask strategy.
STRATEGY_OPTION_KEYS: Mapping[str, OptionRow] = _table(
    _row(SafeText.const("passthrough")),
    _row(SafeText.const("shuffle")),
    _row(SafeText.const("tokenize")),
    _row(SafeText.const("redact"), SafeText.const("redact_with")),
    _row(
        SafeText.const("truncate"),
        SafeText.const("length"),
        SafeText.const("keep"),
        SafeText.const("from_end"),
        SafeText.const("mask_char"),
    ),
    _row(SafeText.const("hash"), SafeText.const("truncate")),
    _row(
        SafeText.const("bucketize"),
        SafeText.const("width"),
        SafeText.const("preset"),
        SafeText.const("format"),
        SafeText.const("declared_integer_output"),
    ),
    _row(
        SafeText.const("top_code"),
        SafeText.const("preset"),
        SafeText.const("cap"),
        SafeText.const("over_label"),
        SafeText.const("floor"),
        SafeText.const("under_label"),
    ),
    _row(
        SafeText.const("categorical"),
        SafeText.const("categories"),
        SafeText.const("weights"),
        SafeText.const("from_profile"),
    ),
    _row(
        SafeText.const("date_shift"),
        SafeText.const("min_days"),
        SafeText.const("max_days"),
        SafeText.const("jitter_days"),
        SafeText.const("date_format"),
        SafeText.const("preserve_values"),
        SafeText.const("group_by"),
    ),
    _row(
        SafeText.const("bucket_perturb"),
        SafeText.const("bucket"),
        SafeText.const("date_format"),
        SafeText.const("preserve_values"),
    ),
    _row(SafeText.const("formula"), SafeText.const("formula")),
    _row(
        SafeText.const("fpe"),
        SafeText.const("charset"),
        SafeText.const("preserve_separators"),
        SafeText.const("validate_luhn"),
        SafeText.const("checksum"),
        SafeText.const("fpe_join_group"),
        SafeText.const("keep_bin"),
    ),
    _row(
        SafeText.const("text_redact"),
        SafeText.const("token"),
        SafeText.const("label_token"),
        SafeText.const("detectors"),
        SafeText.const("ner"),
    ),
    _row(
        SafeText.const("text_mask"),
        SafeText.const("token"),
        SafeText.const("detectors"),
        SafeText.const("per_detector_strategy"),
        SafeText.const("unmatched_span_policy"),
        SafeText.const("sub_floor_span"),
        SafeText.const("min_days"),
        SafeText.const("max_days"),
        SafeText.const("ner"),
    ),
    _row(
        SafeText.const("nested"),
        SafeText.const("target"),
        SafeText.const("strategy"),
        SafeText.const("strategy_config"),
        SafeText.const("namespace"),
        SafeText.const("rules"),
    ),
    _row(
        SafeText.const("joint_mask"),
        SafeText.const("columns"),
        SafeText.const("reference"),
        SafeText.const("key_by"),
        SafeText.const("mode"),
    ),
    _row(
        SafeText.const("geo_generalize"),
        SafeText.const("type"),
        SafeText.const("cascade"),
        SafeText.const("k_threshold"),
    ),
    _row(
        SafeText.const("code_set"),
        SafeText.const("code_set"),
        SafeText.const("chapter_preserve"),
        SafeText.const("corpus_source"),
        SafeText.const("corpus_source_version"),
        SafeText.const("mode"),
    ),
    _row(
        SafeText.const("derived"),
        SafeText.const("expression"),
        SafeText.const("bounds"),
        SafeText.const("null_propagation"),
    ),
    _row(SafeText.const("derived_aggregate"), SafeText.const("column"), SafeText.const("op")),
    _row(
        SafeText.const("grouped_series"),
        SafeText.const("generator"),
        SafeText.const("group_by"),
        SafeText.const("order_by"),
        SafeText.const("start"),
        SafeText.const("step"),
        SafeText.const("max_step"),
    ),
    _row(
        SafeText.const("windowed_date"),
        SafeText.const("anchor"),
        SafeText.const("min_days"),
        SafeText.const("max_days"),
        SafeText.const("distribution"),
        SafeText.const("preserve_values"),
    ),
    _row(
        SafeText.const("group_key"),
        SafeText.const("group_by"),
        SafeText.const("length"),
        SafeText.const("prefix"),
    ),
    # The pool settings; the provider's own options are in `PROVIDER_OPTION_KEYS`.
    _row(SafeText.const("faker"), SafeText.const("pool_size"), SafeText.const("locale")),
)

# The options each provider of the default registry reads beyond the pool settings. Faker passes
# them to its provider method as arguments; an identifier provider and a composite read them from
# the provider spec.
PROVIDER_OPTION_KEYS: Mapping[str, OptionRow] = _table(
    _row(SafeText.const("address_city")),
    _row(SafeText.const("address_full")),
    _row(SafeText.const("address_state")),
    _row(SafeText.const("address_street")),
    # Only the pt_BR `postcode` takes it; another locale refuses it at the run.
    _row(SafeText.const("address_zip"), SafeText.const("formatted")),
    _row(SafeText.const("composite_address"), SafeText.const("keep")),
    _row(SafeText.const("composite_city_state_zip"), SafeText.const("keep")),
    _row(SafeText.const("composite_custom"), SafeText.const("bundle")),
    _row(
        SafeText.const("composite_name_email"),
        SafeText.const("email_format"),
        SafeText.const("domain_pool"),
    ),
    _row(
        SafeText.const("composite_person"),
        SafeText.const("email_format"),
        SafeText.const("domain_pool"),
    ),
    _row(SafeText.const("composite_provider")),
    _row(
        SafeText.const("lorem_text"),
        SafeText.const("max_nb_chars"),
        SafeText.const("ext_word_list"),
    ),
    _row(
        SafeText.const("person_dob"),
        SafeText.const("minimum_age"),
        SafeText.const("maximum_age"),
        SafeText.const("tzinfo"),
    ),
    _row(SafeText.const("person_email"), SafeText.const("domain"), SafeText.const("safe")),
    _row(SafeText.const("person_first_name")),
    _row(SafeText.const("person_first_name_female")),
    _row(SafeText.const("person_first_name_male")),
    _row(SafeText.const("person_full_name")),
    _row(SafeText.const("person_last_name")),
    _row(SafeText.const("person_name")),
    _row(SafeText.const("person_phone")),
    _row(SafeText.const("random_choice"), SafeText.const("elements")),
    _row(
        SafeText.const("random_int_range"),
        SafeText.const("min"),
        SafeText.const("max"),
        SafeText.const("step"),
    ),
    _row(SafeText.const("synthetic_account_number")),
    _row(SafeText.const("synthetic_cusip")),
    _row(SafeText.const("synthetic_ein")),
    _row(SafeText.const("synthetic_iban")),
    _row(SafeText.const("synthetic_icd10")),
    _row(SafeText.const("synthetic_member_id"), SafeText.const("text")),
    _row(
        SafeText.const("synthetic_mrn"),
        SafeText.const("mrn_digit_count"),
        SafeText.const("mrn_alpha_prefix"),
        SafeText.const("allow_leading_zero"),
    ),
    _row(SafeText.const("synthetic_ndc"), SafeText.const("ndc_segment_layout")),
    _row(SafeText.const("synthetic_npi")),
    _row(SafeText.const("synthetic_pan")),
    _row(SafeText.const("synthetic_plan_id"), SafeText.const("text")),
    _row(SafeText.const("synthetic_ssn")),
    _row(SafeText.const("uuid")),
)

# The keys of the two options that are mappings and have no check of their own. The `config` of a
# `composite_custom` bundle item holds the options of the item's provider.
BUNDLE_ITEM_KEYS = _row(
    SafeText.const("A composite_custom bundle item"),
    SafeText.const("column"),
    SafeText.const("provider"),
    SafeText.const("config"),
)

DERIVED_BOUNDS_KEYS = _row(
    SafeText.const("The bounds option of the derived strategy"),
    SafeText.const("min"),
    SafeText.const("max"),
)

_CLOSE_ENOUGH = 0.7
_LONGEST_COMPARED = 64


@dataclass(frozen=True)
class _Mapping:
    """One mapping of the config to check: where it is, what reads it, and the options it takes."""

    keys: Mapping[Any, Any]
    segments: tuple[Any, ...]
    reader: object
    options: tuple[SafeText, ...]


def _provider_row(provider: Any, registry: Any) -> OptionRow | None:
    """The options of `provider`, or None when it is not the engine's own provider in this run.

    A caller can rebind a built-in name with `ProviderRegistry.override` or
    `register_faker_provider_v2`. The engine cannot know the options of such a provider."""
    from decoy_engine.providers_v2 import custom_provider_names, get_default_registry

    if not isinstance(provider, str) or provider not in PROVIDER_OPTION_KEYS:
        return None
    if provider in custom_provider_names():
        return None
    default = get_default_registry()
    row = PROVIDER_OPTION_KEYS[provider]
    if registry is None or registry is default:
        return row
    if not registry.has(provider):
        return None
    return row if registry.get_adapter(provider) is default.get_adapter(provider) else None


def _strategy_options(site: StrategySite, registry: Any) -> tuple[SafeText, ...] | None:
    """The options `site` takes, or None when its provider's options are not known here."""
    row = STRATEGY_OPTION_KEYS[site.strategy]
    composite = isinstance(site.provider, str) and site.provider.startswith("composite_")
    if site.strategy == "nested":
        # The `rules` form takes that key alone, and the single form takes every other one.
        return tuple(o for o in row.options if (str(o) == "rules") is site.has_rules)
    # A composite's group reads the options of its members whatever strategy a member names.
    if site.strategy != "faker" and not composite:
        return row.options
    provider = _provider_row(site.provider, registry)
    if provider is None:
        return None
    pool = STRATEGY_OPTION_KEYS["faker"].options
    own = () if site.strategy == "faker" else row.options
    return (*own, *pool, *provider.options)


def _reader(site: StrategySite, registry: Any) -> object:
    name = STRATEGY_OPTION_KEYS[site.strategy].name
    provider = _provider_row(site.provider, registry) if site.strategy == "faker" else None
    if provider is not None:
        return SafeText.literal_template(
            "The {name} strategy with provider {provider}",
            texts={"name": name, "provider": provider.name},
        )
    return SafeText.literal_template("The {name} strategy", texts={"name": name})


def _segments(site: StrategySite) -> tuple[Any, ...]:
    head = ("tables", Name(site.table), "columns", Name(site.column), "provider_config")
    if not site.nested:
        return head
    return (*head, *(() if site.rule is None else ("rules", site.rule)), "strategy_config")


def _bundle_mappings(site: StrategySite, registry: Any) -> Iterator[_Mapping]:
    """The items of a `composite_custom` bundle and the provider options each one holds."""
    if site.provider != "composite_custom" or _provider_row(site.provider, registry) is None:
        return
    bundle = site.config.get("bundle")
    for index, item in enumerate(bundle if isinstance(bundle, list) else ()):
        if not isinstance(item, Mapping):
            continue
        at = (*_segments(site), "bundle", index)
        yield _Mapping(item, at, BUNDLE_ITEM_KEYS.name, BUNDLE_ITEM_KEYS.options)
        config, row = item.get("config"), _provider_row(item.get("provider"), registry)
        if isinstance(config, Mapping) and row is not None:
            reader = SafeText.literal_template("The {name} provider", texts={"name": row.name})
            yield _Mapping(config, (*at, "config"), reader, row.options)


def _mappings(config: Mapping[str, Any], registry: Any) -> Iterator[_Mapping]:
    for site in strategy_sites(config):
        if not isinstance(site.config, Mapping):
            continue
        if not isinstance(site.strategy, str) or site.strategy not in STRATEGY_OPTION_KEYS:
            continue
        options = _strategy_options(site, registry)
        if options is not None:
            yield _Mapping(site.config, _segments(site), _reader(site, registry), options)
        yield from _bundle_mappings(site, registry)
        bounds = site.config.get("bounds") if site.strategy == "derived" else None
        if isinstance(bounds, Mapping):
            row = DERIVED_BOUNDS_KEYS
            yield _Mapping(bounds, (*_segments(site), "bounds"), row.name, row.options)


def _closest(key: Any, options: tuple[SafeText, ...]) -> SafeText | None:
    """The option `key` most likely misspells, or None when none is close."""
    if not isinstance(key, str) or len(key) > _LONGEST_COMPARED:
        return None
    plain = key.strip().lower().replace("-", "_").replace(" ", "_")
    by_name = {str(option): option for option in options}
    found = get_close_matches(plain, by_name, n=1, cutoff=_CLOSE_ENOUGH)
    return by_name[found[0]] if found else None


def _joined(options: tuple[SafeText, ...]) -> object:
    listed: object = options[0]
    for option in options[1:]:
        listed = SafeText.literal_template(
            "{listed}, {option}", texts={"listed": listed, "option": option}
        )
    return listed


def _text(found: _Mapping, close: SafeText | None) -> object:
    if not found.options:
        return SafeText.literal_template(
            "{reader} takes no options, and one is set.", texts={"reader": found.reader}
        )
    texts = {"reader": found.reader, "listed": _joined(found.options), "close": close}
    if close is None:
        return SafeText.literal_template(
            "{reader} does not know one of the options set. It takes: {listed}.", texts=texts
        )
    return SafeText.literal_template(
        "{reader} does not know one of the options set. Did you mean {close}? It takes: {listed}.",
        texts=texts,
    )


def check_strategy_options(config: Mapping[str, Any], registry: Any = None) -> None:
    """Refuse the first column, nested child or bundle item that sets an option nothing reads.

    `registry` is the provider registry of the run (`None`: the default one). An option of a
    provider the caller registered or rebound is not checked.

    Raises:
        PlanCompileError: `strategy_option_unknown`.
    """
    for found in _mappings(config, registry):
        known = {str(option) for option in found.options}
        unknown = [key for key in found.keys if key not in known]
        if unknown:
            raise PlanCompileError(
                code=reasons.plan.STRATEGY_OPTION_UNKNOWN,
                path=config_root_position(*found.segments).key,
                text=_text(found, _closest(unknown[0], found.options)),
            )
