"""An option a strategy does not read is refused at plan compile (`strategy_option_unknown`)."""

from __future__ import annotations

import inspect
from dataclasses import replace
from typing import Any

import pytest
from faker import Faker
from faker.config import AVAILABLE_LOCALES

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan.checks._option_keys import check_strategy_options
from decoy_engine.plan.column_access import config_declarations, resolve_provider_bindings
from decoy_engine.profile import Profile
from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS
from decoy_engine.providers_v2 import (
    ProviderRegistry,
    ProviderSpec,
    get_default_registry,
    register_faker_provider_v2,
)
from decoy_engine.providers_v2._faker_adapter import (
    _FAKER_METHOD_MAP,
    _unregister_faker_provider_v2,
)
from decoy_engine.providers_v2._faker_draw_contracts import FAKER_DRAW_CONTRACTS
from decoy_engine.providers_v2.option_lists import PROVIDER_OPTION_KEYS
from decoy_engine.transforms.option_lists import STRATEGY_OPTION_KEYS

CODE = "strategy_option_unknown"

_STRATEGIES = {
    "passthrough": "",
    "shuffle": "",
    "tokenize": "",
    "email_mask": "keep",
    "ip_prefix": "keep_bits_v4 keep_bits_v6",
    "redact": "redact_with",
    "truncate": "length keep from_end mask_char",
    "hash": "truncate",
    "bucketize": "width preset format declared_integer_output",
    "top_code": "preset cap over_label floor under_label",
    "categorical": "categories weights from_profile",
    "date_shift": "min_days max_days jitter_days date_format preserve_values group_by",
    "bucket_perturb": "bucket date_format preserve_values",
    "formula": "formula",
    "fpe": "charset preserve_separators validate_luhn checksum fpe_join_group keep_bin",
    "text_redact": "token label_token detectors ner",
    "text_mask": (
        "token detectors per_detector_strategy unmatched_span_policy sub_floor_span "
        "min_days max_days ner"
    ),
    "nested": "target strategy strategy_config namespace rules pool_size",
    "from_parent": "",
    "joint_mask": "columns reference key_by mode",
    "geo_generalize": "type cascade k_threshold",
    "code_set": "code_set chapter_preserve corpus_source corpus_source_version mode",
    "derived": "expression bounds null_propagation",
    "derived_aggregate": "column op",
    "grouped_series": "generator group_by order_by start step max_step",
    "windowed_date": "anchor min_days max_days distribution preserve_values",
    "group_key": "group_by length prefix",
    "faker": "pool_size locale letter_case",
}

_PROVIDERS = {
    "address_zip": "formatted",
    "synthetic_member_id": "text",
    "synthetic_plan_id": "text",
    "person_email": "domain safe",
    "person_dob": "minimum_age maximum_age tzinfo",
    "lorem_text": "max_nb_chars ext_word_list",
    "random_int_range": "min max step",
    "random_choice": "elements",
    "synthetic_mrn": "mrn_digit_count mrn_alpha_prefix allow_leading_zero",
    "synthetic_ndc": "ndc_segment_layout",
    "composite_name_email": "email_format domain_pool",
    "composite_person": "email_format domain_pool",
    "composite_city_state_zip": "keep",
    "composite_address": "keep",
    "composite_custom": "bundle",
}

# A value of each option that a null does not leave unset.
_NOT_NULL: dict[str, dict[str, Any]] = {
    "bucket_perturb": {"bucket": "month"},
    "code_set": {"code_set": "icd10", "mode": "mask"},
    "fpe": {"preserve_separators": True, "charset": "digits"},
    "geo_generalize": {"type": "zip", "cascade": ["zip3", "suppress"], "k_threshold": 2},
    "truncate": {"length": 2},
    "text_mask": {"token": "x"},
    "derived": {"expression": "c"},
    "derived_aggregate": {"column": "c"},
    "windowed_date": {"anchor": "c"},
    "group_key": {"group_by": "c", "length": 8, "prefix": ""},
    "grouped_series": {"group_by": "c", "order_by": "d", "start": 0, "step": 1, "max_step": 1},
    "joint_mask": {"columns": ["c"], "reference": "us_zip5_city_state", "key_by": "c"},
}
# The same for the providers.
_PROVIDER_NOT_NULL: dict[str, dict[str, Any]] = {
    "address_zip": {"formatted": True, "locale": "pt_BR"},
    "synthetic_member_id": {"text": "#"},
    "synthetic_plan_id": {"text": "#"},
    "person_email": {"safe": True},
    "person_dob": {"minimum_age": 0, "maximum_age": 1},
    "lorem_text": {"max_nb_chars": 5},
    "synthetic_mrn": {"mrn_digit_count": 1, "mrn_alpha_prefix": ""},
    "composite_name_email": {"email_format": ""},
    "composite_person": {"email_format": ""},
}


class _Plugin:
    """A caller's own backend adapter: the engine cannot know its options."""

    backend_type = "plugin"
    backend_version = "1"


def _column(strategy: str, options: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"name": "c", "strategy": strategy, "provider_config": options, **extra}


def _check(config: dict[str, Any], registry: ProviderRegistry | None = None) -> None:
    bound = registry if registry is not None else get_default_registry()
    bindings = resolve_provider_bindings(config_declarations(config), bound)
    check_strategy_options(config, bindings, registry)


def _config(column: dict[str, Any]) -> dict[str, Any]:
    return {"tables": [{"name": "t", "columns": [column]}]}


def _refused(config: dict[str, Any]) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as exc:
        _check(config)
    assert exc.value.code == CODE
    return exc.value


def test_the_key_tables_are_exact() -> None:
    assert {k: set(v.keys) for k, v in STRATEGY_OPTION_KEYS.items()} == {
        k: set(v.split()) for k, v in _STRATEGIES.items()
    }
    assert {k: set(v.keys) for k, v in PROVIDER_OPTION_KEYS.items() if v.keys} == {
        k: set(v.split()) for k, v in _PROVIDERS.items()
    }


def test_every_registered_strategy_declares_its_keys() -> None:
    assert set(STRATEGY_OPTION_KEYS) == {*SCALAR_HANDLERS, "from_parent"}


def test_every_default_provider_declares_its_keys() -> None:
    assert set(PROVIDER_OPTION_KEYS) == set(get_default_registry().known_providers())


def test_every_wizard_option_is_accepted() -> None:
    for name, handler in SCALAR_HANDLERS.items():
        offered = {o.name for o in handler.wizard_options if o.location == "provider_config"}
        assert offered <= set(STRATEGY_OPTION_KEYS[name].keys), name


def test_the_faker_rows_match_the_installed_signatures() -> None:
    taken: dict[str, set[str]] = {name: set() for name in _FAKER_METHOD_MAP}
    for locale in AVAILABLE_LOCALES:
        fake = Faker(locale)
        for name, method in _FAKER_METHOD_MAP.items():
            # Some locales have no `state` or `phone_number`.
            if hasattr(fake, method):
                taken[name] |= set(inspect.signature(getattr(fake, method)).parameters)
    # `uuid4` takes a cast argument that the uuid draw does not pass through.
    taken["uuid"] = set()
    assert {name: set(PROVIDER_OPTION_KEYS[name].keys) for name in taken} == taken


def test_a_faker_option_of_one_locale_runs() -> None:
    registry = get_default_registry()
    spec = ProviderSpec(
        locale="pt_BR", deterministic=False, namespace=None, seed=None, extra={"formatted": False}
    )
    assert registry.get_adapter("address_zip").generate("address_zip", spec=spec).isdigit()


@pytest.mark.parametrize("strategy", sorted(set(_STRATEGIES) - {"faker"}))
def test_an_unknown_key_is_refused_on_every_strategy(strategy: str) -> None:
    error = _refused(_config(_column(strategy, {"no_such_key": "zz-value"})))
    assert error.path == "tables.t.columns.c.provider_config"
    text = str(error)
    assert f"The {strategy} strategy" in text
    assert all(
        key in text for key in _STRATEGIES[strategy].split() if key not in ("rules", "pool_size")
    )
    assert "no_such_key" not in text and "zz-value" not in text


@pytest.mark.parametrize(
    ("strategy", "written", "meant"),
    [
        ("hash", "truncat", "truncate"),
        ("redact", "Redact-With", "redact_with"),
        ("date_shift", "max_day", "max_days"),
        ("fpe", "preserve_seperators", "preserve_separators"),
    ],
)
def test_a_misspelled_key_gets_the_closest_option(strategy: str, written: str, meant: str) -> None:
    text = str(_refused(_config(_column(strategy, {written: 1}))))
    assert f"Did you mean {meant}?" in text
    assert written not in text.replace(meant, "")


@pytest.mark.parametrize("key", ["zzz", "", None, 7, ("a",), "truncate" * 500])
def test_a_key_that_is_not_close_gets_no_suggestion(key: Any) -> None:
    text = str(_refused(_config(_column("hash", {key: 1}))))
    assert "Did you mean" not in text and len(text) < 200


def test_a_strategy_with_no_options_says_so() -> None:
    text = str(_refused(_config(_column("passthrough", {"keep": ["state"]}))))
    assert text.endswith("The passthrough strategy takes no options, and one is set.")


def test_a_column_name_that_is_not_printable_is_not_in_the_error() -> None:
    column = {**_column("hash", {"x": 1}), "name": "s3://bucket/secret"}
    error = _refused(_config(column))
    assert "secret" not in f"{error} {error.path}"


@pytest.mark.parametrize("strategy", sorted(set(_STRATEGIES) - {"nested"}))
def test_the_accepted_keys_pass(strategy: str) -> None:
    options = {**dict.fromkeys(_STRATEGIES[strategy].split()), **_NOT_NULL.get(strategy, {})}
    _check(_config(_column(strategy, options)))


@pytest.mark.parametrize("provider", sorted(_PROVIDERS))
def test_a_faker_column_takes_its_provider_keys_and_no_other(provider: str) -> None:
    pool = [] if provider.startswith("composite_") else ["pool_size", "locale"]
    options = dict.fromkeys([*_PROVIDERS[provider].split(), *pool])
    options |= _PROVIDER_NOT_NULL.get(provider, {})
    _check(_config(_column("faker", options, provider=provider)))
    error = _refused(_config(_column("faker", {"no_such_key": 1}, provider=provider)))
    assert all(key in str(error) for key in options)


def test_a_provider_key_is_refused_under_another_provider() -> None:
    _refused(_config(_column("faker", {"domain": "x"}, provider="person_name")))


def test_a_provider_the_engine_does_not_register_is_not_checked() -> None:
    _check(_config(_column("faker", {"anything": 1}, provider="my_custom")))


def test_a_builtin_name_with_a_custom_function_is_not_checked() -> None:
    config = _config(_column("faker", {"anything": 1}, provider="person_first_name_male"))
    _refused(config)
    register_faker_provider_v2("person_first_name_male", lambda fake: "x")
    try:
        _check(config)
    finally:
        _unregister_faker_provider_v2("person_first_name_male")
    _refused(config)


def test_the_bundle_of_a_rebound_composite_is_not_checked() -> None:
    default = get_default_registry()
    caps = default.get_capabilities("composite_custom")
    rebound = default.override("composite_custom", _Plugin(), caps)
    config = _bundle({"column": "c", "provider": "person_email", "config": {"own": 1}})
    _refused(config)
    _check(config, rebound)


@pytest.mark.parametrize("provider", ["person_name", "composite_name_email"])
def test_a_builtin_name_rebound_in_the_caller_registry_is_not_checked(provider: str) -> None:
    default = get_default_registry()
    adapter = _Plugin()
    rebound = default.override(provider, adapter, default.get_capabilities(provider))
    config = _config(_column("faker", {"anything": 1}, provider=provider))
    _check(config, rebound)
    with pytest.raises(PlanCompileError):
        _check(config, default)
    other = _config(_column("faker", {"anything": 1}, provider="person_email"))
    with pytest.raises(PlanCompileError):
        _check(other, rebound)


def test_both_entry_points_read_the_caller_registry(simple_profile: Profile) -> None:
    default = get_default_registry()
    rebound = default.override("person_name", _Plugin(), default.get_capabilities("person_name"))
    config = _compile_config("faker", provider="person_name")
    profile = replace(simple_profile, relationships=())

    def compiled(registry: ProviderRegistry) -> None:
        compile_plan(
            config, profile, decoy_engine_version="0.1.0", sources=NO_SOURCES, registry=registry
        )

    for call in (compiled, lambda registry: run_config_only_checks(config, registry=registry)):
        call(rebound)
        with pytest.raises(PlanCompileError) as exc:
            call(default)
        assert exc.value.code == CODE


def test_a_rebound_composite_name_keeps_a_scalar_strategy_closed() -> None:
    default = get_default_registry()
    scalar = default.get_capabilities("person_name")
    rebound = default.override("composite_address", _Plugin(), scalar)
    config = _config(_column("redact", {"redact_wth": "X"}, provider="composite_address"))
    with pytest.raises(PlanCompileError):
        _check(config, rebound)


def test_the_computed_draw_rows_match_the_draw_contracts() -> None:
    for contract in FAKER_DRAW_CONTRACTS:
        assert str(contract.option_row.name) == contract.provider
        assert contract.option_row.keys == contract.arguments


def _bundle(item: dict[str, Any]) -> dict[str, Any]:
    return _config(_column("faker", {"bundle": [item]}, provider="composite_custom"))


def test_a_custom_bundle_item_is_held_to_its_keys_and_its_provider() -> None:
    item = {"column": "c", "provider": "person_email"}
    _check(_bundle({**item, "config": {"domain": "x.test"}}))
    error = _refused(_bundle({**item, "confg": {}}))
    assert error.path == "tables.t.columns.c.provider_config.bundle[0]"
    assert "Did you mean config?" in str(error)
    error = _refused(_bundle({**item, "config": {"domian": "x.test"}}))
    assert error.path == "tables.t.columns.c.provider_config.bundle[0].config"
    assert "The person_email provider" in str(error) and "Did you mean domain?" in str(error)
    _check(_bundle({**item, "provider": "my_custom", "config": {"any": 1}}))


def test_the_derived_bounds_take_min_and_max_only() -> None:
    options = {"expression": "a + 1", "bounds": {"min": 0, "max": 9}}
    _check(_config(_column("derived", options)))
    error = _refused(_config(_column("derived", {**options, "bounds": {"maximum": 9}})))
    assert error.path == "tables.t.columns.c.provider_config.bounds"
    assert "min, max" in str(error)


@pytest.mark.parametrize("options", [[], "zz-value", 3, [{"redact_with": "zz-value"}]])
def test_options_that_are_not_a_mapping_are_refused(options: Any) -> None:
    child = {"target": "$.a", "strategy": "redact", "strategy_config": options}
    item = {"column": "c", "provider": "person_name", "config": options}
    for config in (
        _config(_column("hash", options)),
        _config(_column("nested", child)),
        _config(_column("nested", {"rules": [child]})),
        _bundle(item),
    ):
        assert "zz-value" not in str(_refused(config))


def test_null_options_are_absent() -> None:
    _check(_config(_column("hash", None)))
    _check(
        _config(_column("nested", {"target": "$.a", "strategy": "redact", "strategy_config": None}))
    )


@pytest.mark.parametrize("size", ["zz-value", ["zz-value"], float("inf"), 2.75, True, "50"])
def test_a_pool_size_that_is_not_an_integer_is_refused(size: Any, simple_profile: Profile) -> None:
    column = {**_column("faker", {"pool_size": size}, provider="person_name"), "name": "name"}
    config = {"tables": [{"name": "customers", "columns": [column]}]}
    profile = replace(simple_profile, relationships=())
    for call in (
        lambda: run_config_only_checks(config),
        lambda: compile_plan(config, profile, decoy_engine_version="0.1.0", sources=NO_SOURCES),
    ):
        with pytest.raises(PlanCompileError) as exc:
            call()
        assert exc.value.code == "pool_size_not_integer"
        assert exc.value.path == "tables.customers.columns.name.pool_size"
        assert "zz-value" not in str(exc.value)


def test_a_pool_size_is_checked_at_each_place_it_is_read() -> None:
    child = {"target": "$.a", "strategy": "faker", "strategy_config": {"pool_size": "zz"}}
    top = {"name": "c", "strategy": "faker", "provider": "person_name", "pool_size": "zz"}
    for column in (top, _column("nested", child, provider="person_name")):
        with pytest.raises(PlanCompileError) as exc:
            _check(_config(column))
        assert exc.value.code == "pool_size_not_integer"
    child["strategy_config"] = {"pool_size": 50}
    _check(_config(_column("nested", child, provider="person_name")))


@pytest.mark.parametrize("strategy", ["derived", "hash", "nested", "text_redact"])
def test_a_provider_config_that_is_not_a_mapping_is_refused_first(strategy: str) -> None:
    config: dict[str, Any] = _config(_column(strategy, {}))
    config["tables"][0]["columns"][0]["provider_config"] = ["zz-value"]
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(config)
    assert exc.value.code == "config_container_invalid"
    assert exc.value.path == "tables[0].columns[0].provider_config"


def test_a_composite_member_does_not_take_the_options_of_its_strategy() -> None:
    options = {"columns": ["c", "d"], "bundle": [{"column": "c", "provider": "person_name"}]}
    _refused(_config(_column("joint_mask", options, provider="composite_custom")))
    _refused(_config(_column("redact", {"redact_with": "x"}, provider="composite_address")))
    nested = {"target": "$.a", "strategy": "redact"}
    _refused(_config(_column("nested", nested, provider="composite_name_email")))


def test_every_starter_recommendation_is_accepted() -> None:
    choices = [d.starter for d in DETECTOR_DESCRIPTORS.values() if d.starter is not None]
    assert choices
    for choice in choices:
        if choice.strategy is not None:
            extra = {} if choice.provider is None else {"provider": choice.provider}
            options = dict(choice.provider_config)
            _check(_config(_column(choice.strategy, options, **extra)))


def test_a_composite_provider_keys_pass_on_any_strategy() -> None:
    column = _column("redact", {"keep": ["state"]}, provider="composite_address")
    _check(_config(column))
    _refused(_config(_column("redact", {"keep": ["state"]}, provider="person_name")))


@pytest.mark.parametrize("provider", [p for p in sorted(_PROVIDERS) if p.startswith("composite_")])
@pytest.mark.parametrize("setting", ["pool_size", "locale"])
def test_a_composite_group_takes_no_pool_setting(provider: str, setting: str) -> None:
    for strategy in ("faker", "redact"):
        error = _refused(_config(_column(strategy, {setting: None}, provider=provider)))
        assert setting not in str(error)


def test_nested_single_form_checks_both_levels() -> None:
    base = {"target": "$.a", "strategy": "redact"}
    ok = {**base, "strategy_config": {"redact_with": "x"}, "namespace": "n"}
    _check(_config(_column("nested", ok)))
    _refused(_config(_column("nested", {**ok, "pool_size": 50})))
    faker = {"target": "$.a", "strategy": "faker", "pool_size": 50}
    _check(_config(_column("nested", faker, provider="person_name")))
    error = _refused(_config(_column("nested", {**base, "strategy_config": {"nope": 1}})))
    assert error.path == "tables.t.columns.c.provider_config.strategy_config"
    assert "redact" in str(error)


@pytest.mark.parametrize("extra", ["namespace", "strategy_config", "no_such_key"])
def test_nested_rules_form_takes_rules_and_the_pool_size(extra: str) -> None:
    rules = [{"target": "$.a", "strategy": "redact"}]
    _refused(_config(_column("nested", {"rules": rules, "pool_size": 50})))
    pooled = [*rules, {"target": "$.b", "strategy": "faker"}]
    _check(_config(_column("nested", {"rules": pooled, "pool_size": 50}, provider="person_name")))
    _refused(_config(_column("nested", {"rules": rules, extra: "x"})))


def test_a_nested_rule_child_is_held_to_its_strategy_and_provider() -> None:
    def rules(config: dict[str, Any]) -> dict[str, Any]:
        rule = {"target": "$.a", "strategy": "faker", "strategy_config": config}
        return _config(_column("nested", {"rules": [rule]}))

    _check(rules({"provider": "person_email", "domain": "x.test"}))
    error = _refused(rules({"provider": "person_name", "domain": "x.test"}))
    assert error.path == "tables.t.columns.c.provider_config.rules[0].strategy_config"


def _compile_config(strategy: str, **extra: Any) -> dict[str, Any]:
    column = {**_column(strategy, {"no_such_key": 1}, **extra), "name": "name", "namespace": "ns"}
    return {"tables": [{"name": "customers", "columns": [column]}]}


@pytest.mark.parametrize("strategy", ["hash", "passthrough", "redact"])
def test_both_compile_entry_points_refuse(strategy: str, simple_profile: Profile) -> None:
    config = _compile_config(strategy)
    for call in (
        lambda: run_config_only_checks(config),
        lambda: compile_plan(
            config, simple_profile, decoy_engine_version="0.1.0", sources=NO_SOURCES
        ),
    ):
        with pytest.raises(PlanCompileError) as exc:
            call()
        assert exc.value.code == CODE
