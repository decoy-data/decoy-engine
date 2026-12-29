"""Each option is held to its own description: what it says is wrong is refused, the rest passes.

The cases come from `STRATEGY_OPTION_KEYS`, so a new option with `Checked.ROW` or `Checked.OWNER`
is tested as soon as it is described. The outcome tests are in `tests/acceptance/option_values`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from importlib import import_module
from typing import Any

import pytest
from faker import Faker
from faker.config import AVAILABLE_LOCALES

from decoy_engine.checksums import classify_fpe_scheme, recognized_schemes
from decoy_engine.contracts.option_row import Checked, NullMeans, OptionSpec, OptionType
from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.plan.checks._option_keys import check_strategy_options
from decoy_engine.plan.checks._option_values import valid_values
from decoy_engine.plan.column_access import config_declarations, resolve_provider_bindings
from decoy_engine.providers_v2 import (
    faker_callback_reachable,
    get_default_registry,
    locale_is_served,
    register_faker_provider_v2,
)
from decoy_engine.providers_v2._faker_adapter import FakerAdapter, _unregister_faker_provider_v2
from decoy_engine.providers_v2.identifiers import NDC_SEGMENT_LAYOUTS
from decoy_engine.providers_v2.option_lists import PROVIDER_OPTION_KEYS
from decoy_engine.transforms.fpe import _CHARSETS
from decoy_engine.transforms.option_lists import (
    DERIVED_BOUNDS_KEYS,
    NER_OPTION_KEYS,
    STRATEGY_OPTION_KEYS,
)

# A complete set of options for each strategy with an option that is checked before a run.
BASE: dict[str, dict[str, Any]] = {
    "geo_generalize": {"type": "zip", "cascade": ["zip3", "suppress"]},
    "fpe": {"charset": "digits", "checksum": "luhn"},
    "truncate": {"length": 2},
    "code_set": {"code_set": "icd10"},
    "bucket_perturb": {"date_format": "%Y-%m-%d"},
    "categorical": {"categories": ["x", "y"]},
    "joint_mask": {"columns": ["c"], "reference": "us_zip5_city_state", "key_by": "k"},
    "faker": {},
    "text_redact": {},
    "text_mask": {},
    "nested": {"target": "$.a", "strategy": "redact"},
    "bucketize": {"width": 10},
    "top_code": {"cap": 90, "over_label": "hi", "floor": 10, "under_label": "lo"},
    "date_shift": {"date_format": "%Y-%m-%d"},
    "formula": {"formula": "value"},
    "windowed_date": {"anchor": "k", "max_days": 5},
    "hash": {},
    "redact": {},
    "derived": {"expression": "k"},
    "derived_aggregate": {"column": "k", "op": "sum"},
    "grouped_series": {"group_by": "k", "order_by": "j"},
    "group_key": {"group_by": "k"},
}
SAMPLES: dict[OptionType, Any] = {
    OptionType.BOOLEAN: True,
    OptionType.WHOLE_NUMBER: 7,
    OptionType.NUMBER: 7.5,
    OptionType.TEXT: "zz-value",
    OptionType.LIST: ["zz-value"],
    OptionType.MAPPING: {"zz-value": 1},
}
# A value of each option that has neither a default nor choices.
VALID = {
    ("geo_generalize", "cascade"): ["zip5", "zip3", "state", "suppress"],
    ("categorical", "weights"): [0.25, 3],
    ("code_set", "code_set"): "ndc",
    ("joint_mask", "reference"): "mcc_category_description",
    ("joint_mask", "key_by"): "c",
    ("faker", "locale"): "de_DE",
    ("truncate", "length"): 1,
    ("hash", "truncate"): 100,
    ("fpe", "checksum"): "npi",
    ("fpe", "fpe_join_group"): "",
    ("date_shift", "group_by"): "k",
    ("derived", "expression"): 5,
    ("derived", "bounds"): {"min": "1e3"},
    ("derived_aggregate", "column"): "j",
    ("grouped_series", "group_by"): "c",
    ("grouped_series", "order_by"): "c",
    ("grouped_series", "start"): -4,
    ("group_key", "group_by"): "j",
    ("windowed_date", "anchor"): "j",
}
# The same for the options of the providers; `address_zip` takes its option in one locale only.
PROVIDER_BASE = {"address_zip": {"locale": "pt_BR"}}
PROVIDER_VALID = {
    ("person_email", "domain"): "x.test",
    ("lorem_text", "ext_word_list"): ["a", "b"],
    ("synthetic_ndc", "ndc_segment_layout"): [4, 4, 2],
}


# Not every locale of Faker has states.
_WITHOUT_STATE = next(x for x in sorted(AVAILABLE_LOCALES) if not hasattr(Faker(x), "state"))


def _specs(*checked: Checked) -> list[Any]:
    return [
        pytest.param(name, spec, id=f"{name}.{spec.name}")
        for name, row in STRATEGY_OPTION_KEYS.items()
        for spec in row.specs
        if not checked or spec.checked in checked
    ]


_OTHERS = [{"name": name, "strategy": "passthrough"} for name in ("k", "j")]


def _config(strategy: str, options: dict[str, Any]) -> dict[str, Any]:
    column = {"name": "c", "strategy": strategy, "namespace": "n", "provider_config": options}
    if strategy == "faker":
        column["provider"] = "person_name"
    return {"tables": [{"name": "t", "columns": [column, *_OTHERS]}]}


def _check(strategy: str, spec: OptionSpec, value: Any) -> None:
    options = {k: v for k, v in BASE[strategy].items() if k not in spec.excludes}
    run_config_only_checks(_config(strategy, {**options, str(spec.name): value}))


def _refused(strategy: str, spec: OptionSpec, value: Any) -> str:
    with pytest.raises(PlanCompileError) as exc:
        _check(strategy, spec, value)
    assert "zz-value" not in f"{exc.value} {exc.value.path}"
    assert str(spec.name) in str(exc.value.path)
    # A `code_set` name that is not text is refused earlier, by the check of its characters.
    if spec.checked is Checked.ROW and exc.value.code != "code_set_corpus_source_credentials":
        reasons = (spec.reason, spec.missing, spec.range_reason)
        assert exc.value.code in reasons or spec.rule is not None
        assert exc.value.path == f"tables.t.columns.c.provider_config.{spec.name}"
        # An older check of the same option answers first, with the text of its reason.
        older = spec.names_column or f"{strategy}.{spec.name}" in (
            "truncate.length",
            "fpe.checksum",
        )
        assert str(valid_values(spec)) in str(exc.value) or (
            older and "The option" not in str(exc.value)
        )
    return str(exc.value)


def _wrong_types(spec: OptionSpec) -> Iterator[Any]:
    if OptionType.ANY in spec.types:
        return
    yield from (value for kind, value in SAMPLES.items() if kind not in spec.types)


def test_every_option_is_described() -> None:
    rows = [row for row in STRATEGY_OPTION_KEYS.values() if row.specs]
    specs = [spec for row in rows for spec in row.specs]
    assert (len(rows), len(specs)) == (22, 85)
    inner = (*NER_OPTION_KEYS.specs, *DERIVED_BOUNDS_KEYS.specs)
    providers = [spec for row in PROVIDER_OPTION_KEYS.values() for spec in row.specs]
    assert len(providers) == 25
    assert [str(s.name) for s in (*specs, *inner, *providers) if not s.types] == []


def test_the_options_that_nobody_fully_checks_before_a_run() -> None:
    """The list may only shrink: a new option gets `Checked.ROW` or an owner with a check."""
    rows = (*STRATEGY_OPTION_KEYS.items(), *PROVIDER_OPTION_KEYS.items())
    partly = {f"{n}.{s.name}" for n, row in rows for s in row.specs if s.checked is Checked.PART}
    assert partly == {
        "code_set.corpus_source_version",
        "composite_custom.bundle",
        "derived.null_propagation",
        "derived_aggregate.op",
        "faker.pool_size",
        "grouped_series.generator",
        "joint_mask.columns",
        "joint_mask.mode",
        "nested.pool_size",
        "nested.strategy",
        "person_dob.tzinfo",
        "redact.redact_with",
        "truncate.keep",
        "truncate.mask_char",
        "windowed_date.max_days",
    }


@pytest.mark.parametrize(("strategy", "spec"), _specs())
def test_a_description_is_complete(strategy: str, spec: OptionSpec) -> None:
    if spec.owner is not None:
        module, _, name = spec.owner.partition(":")
        assert hasattr(import_module(module), name)
    if spec.checked is Checked.OWNER:
        assert spec.owner is not None
    if spec.checked is Checked.ROW and spec.minimum is not None:
        bounds = [str(n) for n in (spec.minimum, spec.maximum) if n is not None]
        assert re.findall(r"\d+", str(valid_values(spec))) == bounds
    if spec.required:
        assert spec.default is None and spec.null is NullMeans.REFUSED
    if spec.choices and spec.default is not None:
        assert spec.default in map(str, spec.choices)
    assert strategy in BASE or spec.checked is Checked.PART


def test_each_sample_has_its_own_type_only() -> None:
    for kind, value in SAMPLES.items():
        assert [k for k in SAMPLES if k.holds(value)] == [kind]


@pytest.mark.parametrize("strategy", BASE)
def test_the_base_options_are_valid(strategy: str) -> None:
    """Else a refusal in the other tests could have another cause than the option they change."""
    run_config_only_checks(_config(strategy, BASE[strategy]))


@pytest.mark.parametrize(("strategy", "spec"), _specs(Checked.ROW, Checked.OWNER))
def test_a_value_of_another_type_is_refused(strategy: str, spec: OptionSpec) -> None:
    for value in _wrong_types(spec):
        _refused(strategy, spec, value)


@pytest.mark.parametrize(("strategy", "spec"), _specs(Checked.ROW))
def test_a_value_outside_the_range_or_the_choices_is_refused(
    strategy: str, spec: OptionSpec
) -> None:
    if spec.minimum is not None:
        _refused(strategy, spec, spec.minimum - 1)
        if str(spec.name) != "max_step":  # below the default `step`
            _check(strategy, spec, spec.minimum)
    if spec.maximum is not None:
        _refused(strategy, spec, spec.maximum + 2)
        _check(strategy, spec, spec.maximum)
    free = ("charset", "fpe_join_group", "prefix", "token", "expression")
    if OptionType.TEXT in spec.types and str(spec.name) not in free:
        _refused(strategy, spec, "zz-value")
    for choice in map(str, spec.choices):
        options = {**BASE[strategy], str(spec.name): choice}
        if choice == "lat_lng":
            options["cascade"] = ["h3_resolution_7", "suppress"]
        run_config_only_checks(_config(strategy, options))
        _refused(strategy, spec, choice.upper())


@pytest.mark.parametrize(("strategy", "spec"), _specs(Checked.ROW, Checked.OWNER))
def test_a_null_does_what_the_description_says(strategy: str, spec: OptionSpec) -> None:
    if spec.null is NullMeans.REFUSED or spec.null_refused_beside:
        _refused(strategy, spec, None)
        beside = [key for key in BASE[strategy] if key not in spec.null_refused_beside]
        if spec.null is NullMeans.NOT_SET:
            options = {key: BASE[strategy][key] for key in beside} | {str(spec.name): None}
            run_config_only_checks(_config(strategy, options))
    elif strategy != "bucketize" and str(spec.name) != "date_format":
        _check(strategy, spec, None)  # `width` and `date_format` are needed in these columns


@pytest.mark.parametrize(("strategy", "spec"), _specs(Checked.ROW, Checked.OWNER))
def test_the_default_is_valid(strategy: str, spec: OptionSpec) -> None:
    key = (strategy, str(spec.name))
    if spec.default is not None:
        _check(strategy, spec, spec.default)
    elif spec.checked is Checked.ROW and not spec.choices:
        _check(strategy, spec, VALID[key])


def _judge(provider: str, options: dict[str, Any]) -> None:
    config = _config("faker", {**PROVIDER_BASE.get(provider, {}), **options})
    config["tables"][0]["columns"][0]["provider"] = provider
    registry = get_default_registry()
    bindings = resolve_provider_bindings(config_declarations(config), registry)
    check_strategy_options(config, bindings, registry)


@pytest.mark.parametrize(
    ("provider", "spec"),
    [
        pytest.param(name, spec, id=f"{name}.{spec.name}")
        for name, row in PROVIDER_OPTION_KEYS.items()
        for spec in row.specs
        if spec.checked is Checked.ROW
    ],
)
def test_a_provider_option_is_held_to_its_description(provider: str, spec: OptionSpec) -> None:
    name = str(spec.name)
    wrong = [*_wrong_types(spec), *([None] if spec.null is NullMeans.REFUSED else [])]
    if spec.minimum is not None:
        wrong.append(spec.minimum - 1)
        _judge(provider, {name: spec.minimum})
    if spec.maximum is not None:
        wrong.append(spec.maximum + 1)
        assert str(spec.maximum) in str(valid_values(spec))
        _judge(provider, {name: spec.maximum, "maximum_age": spec.maximum})
    for value in wrong:
        with pytest.raises(PlanCompileError) as exc:
            _judge(provider, {name: value})
        assert exc.value.path == f"tables.t.columns.c.provider_config.{name}"
        assert f"the {provider} provider" in str(exc.value)
        assert str(valid_values(spec)) in str(exc.value) and "zz-value" not in str(exc.value)
    if spec.null is NullMeans.NOT_SET:
        _judge(provider, {name: None})
    default = PROVIDER_VALID.get((provider, name), spec.default)
    assert default is not None
    _judge(provider, {name: default})


# No place of a config that runs can name these two, so their options are judged here only.
@pytest.mark.parametrize(
    ("provider", "options", "wrong"),
    [
        *(("synthetic_mrn", {"allow_leading_zero": v}, True) for v in ("false", 1)),
        *(("synthetic_mrn", {"mrn_digit_count": v}, True) for v in (8.9, "8", 0, True, None)),
        *(("synthetic_mrn", {"mrn_alpha_prefix": v}, True) for v in (None, 5)),
        *(
            ("synthetic_ndc", {"ndc_segment_layout": v}, True)
            for v in ([9, 9, 9], "5-4-2", [5.9, 4, 2], [5.0, 4, 2], [5, 4], [], 542)
        ),
        ("synthetic_mrn", {"mrn_digit_count": 5, "mrn_alpha_prefix": "M"}, False),
        ("synthetic_mrn", {"allow_leading_zero": None}, False),
        ("synthetic_ndc", {"ndc_segment_layout": [5, 4, 1]}, False),
        ("synthetic_ndc", {"ndc_segment_layout": None}, False),
    ],
    ids=str,
)
def test_the_options_of_an_identifier_without_a_pool(
    provider: str, options: dict[str, Any], wrong: bool
) -> None:
    if not wrong:
        _judge(provider, options)
        return
    with pytest.raises(PlanCompileError) as exc:
        _judge(provider, options)
    assert exc.value.path == f"tables.t.columns.c.provider_config.{next(iter(options))}"
    assert f"the {provider} provider" in str(exc.value)


def test_the_layouts_shown_are_the_layouts_the_provider_has() -> None:
    (spec,) = PROVIDER_OPTION_KEYS["synthetic_ndc"].specs
    shown = {tuple(map(int, found)) for found in re.findall(r"(\d), (\d), (\d)", str(spec.valid))}
    assert shown == NDC_SEGMENT_LAYOUTS


def test_the_schemes_and_sets_shown_are_the_ones_fpe_has() -> None:
    specs = {str(spec.name): str(spec.valid) for spec in STRATEGY_OPTION_KEYS["fpe"].specs}
    supported = {s for s in recognized_schemes() if classify_fpe_scheme(s) == "supported"}
    assert set(specs["checksum"].removeprefix("one of ").split(", ")) == supported
    assert set(re.findall(r"\w+", specs["charset"].split(", or ")[0])) - {"text"} == set(_CHARSETS)


@pytest.mark.parametrize(
    ("provider", "locale", "served"),
    [
        ("person_name", "de_DE", True),
        ("person_name", "de", True),
        ("person_name", "DE-de", True),
        ("person_name", "xx_XX", False),
        ("address_state", "en_US", True),
        ("address_state", _WITHOUT_STATE, False),
        ("uuid", "de_DE", True),
    ],
)
def test_a_locale_is_judged_for_the_provider(provider: str, locale: str, served: bool) -> None:
    config = _config("faker", {"locale": locale})
    config["tables"][0]["columns"][0]["provider"] = provider
    if served:
        run_config_only_checks(config)
        return
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(config)
    assert exc.value.path == "tables.t.columns.c.provider_config.locale"


@pytest.mark.parametrize(("locale", "served"), [("en_US", True), ("", True), ("de_DE", False)])
def test_an_adapter_of_its_own_answers_from_its_declared_locales(locale: str, served: bool) -> None:
    adapter = get_default_registry().get_adapter("synthetic_ssn")
    assert locale_is_served("synthetic_ssn", adapter, locale) is served


class _Chain:
    """An adapter that hands every locale to `following`."""

    backend_type = "chain"
    backend_version = "1"

    def __init__(self, following: Any) -> None:
        self._following = following

    def serving_adapter(self, locale: str | None) -> Any:
        return self._following


@pytest.mark.parametrize("wrapped", [False, True])
def test_a_wrapped_adapter_gives_the_answer_of_the_one_that_draws(wrapped: bool) -> None:
    faker = FakerAdapter()  # with the `mimesis` extra the registry has another adapter
    adapter: Any = _Chain(faker) if wrapped else faker
    assert locale_is_served("person_name", adapter, "de_DE")
    assert not locale_is_served("person_name", adapter, "xx_XX")
    assert not faker_callback_reachable("person_name", adapter, "de_DE")
    register_faker_provider_v2("person_name", lambda fake: "x")
    try:
        assert faker_callback_reachable("person_name", adapter, "de_DE")
    finally:
        _unregister_faker_provider_v2("person_name")


def test_a_locale_without_a_fallback_is_not_served_and_reaches_no_callback() -> None:
    adapter: Any = _Chain(None)
    assert not locale_is_served("person_name", adapter, "de_DE")
    register_faker_provider_v2("person_name", lambda fake: "x")
    try:
        assert not faker_callback_reachable("person_name", adapter, "de_DE")
        assert faker_callback_reachable("person_name", object(), "de_DE")  # type: ignore[arg-type]
    finally:
        _unregister_faker_provider_v2("person_name")


def test_the_locale_of_a_provider_the_caller_supplies_is_not_judged() -> None:
    config = _config("faker", {"locale": "xx_XX"})
    register_faker_provider_v2("person_name", lambda fake: "x")
    try:
        run_config_only_checks(config)
    finally:
        _unregister_faker_provider_v2("person_name")
    with pytest.raises(PlanCompileError):
        run_config_only_checks(config, registry=get_default_registry())


def test_an_unknown_option_is_reported_before_a_wrong_value() -> None:
    config = _config("truncate", {"length": 2, "from_end": "no"})
    config["tables"][0]["columns"].append(
        {"name": "z", "strategy": "hash", "namespace": "n", "provider_config": {"zz": 1}}
    )
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(config)
    assert exc.value.code == "strategy_option_unknown"


def test_a_composite_member_is_not_held_to_the_options_its_strategy_needs() -> None:
    config = _config("code_set", {"keep": ["state"]})
    registry = get_default_registry()
    with pytest.raises(PlanCompileError):
        check_strategy_options(
            config, resolve_provider_bindings(config_declarations(config), registry), registry
        )
    config["tables"][0]["columns"][0]["provider"] = "composite_address"
    bindings = resolve_provider_bindings(config_declarations(config), registry)
    check_strategy_options(config, bindings, registry)
