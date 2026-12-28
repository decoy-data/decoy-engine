"""An option value that would write wrong data is refused before a run, on every public entry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import DecoyError
from decoy_engine.plan import run_config_only_checks
from decoy_engine.providers_v2 import register_faker_provider_v2
from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2
from tests.acceptance.option_values._jobs import (
    ENTRIES,
    GOOD,
    GROUPS,
    NESTED_FORMS,
    bundle,
    column_of,
    job,
    nested_column,
    parsed,
    provider_job,
    run,
)

NEW = "strategy_option_value_invalid"
MARKER = "zz-Marker-7731"
YES_NO = "true or false"
WHOLE = "whole number"

# (strategy, the options that differ from the good set, the option at fault, code, text it shows)
STRATEGY: list[tuple[str, dict[str, Any], str, str, str]] = [
    *(("fpe", {"charset": v}, "charset", NEW, "text") for v in (1234567890, ["digits"], None, 5)),
    *(("fpe", {"checksum": v}, "checksum", NEW, "luhn") for v in (0, False, [])),
    *(("fpe", {"fpe_join_group": v}, "fpe_join_group", NEW, "text") for v in (0, False, 5, [])),
    ("truncate", {"length": True}, "length", "truncate_length_invalid", WHOLE),
    *(("hash", {"truncate": v}, "truncate", NEW, WHOLE) for v in ("8", 8.0, 0, -5, True, [8])),
    *(
        ("code_set", {"corpus_source": v}, "corpus_source", NEW, "shipped")
        for v in ("Customer:/x", "shiped", "customer:", "")
    ),
    *(("bucketize", {"format": v}, "format", NEW, "midpoint") for v in ("rang", "", 1, ["range"])),
    *(
        (
            "bucketize",
            {"declared_integer_output": v},
            "declared_integer_output",
            NEW,
            "logical_type",
        )
        for v in (True, "false", 1)
    ),
    *(
        ("date_shift", {"group_by": v}, "group_by", "date_shift_missing_group_by_ref", "column")
        for v in (0, False, [])
    ),
    *(
        ("grouped_series", {o: v}, o, NEW, WHOLE)
        for o in ("start", "step", "max_step")
        for v in (1.9, True, "5", None, "abc")
    ),
    ("grouped_series", {"step": -1}, "step", "grouped_series_step_out_of_range", "max_step"),
    ("grouped_series", {"step": 11}, "step", "grouped_series_step_out_of_range", "max_step"),
    ("grouped_series", {"max_step": 0}, "max_step", "grouped_series_step_out_of_range", "step"),
    *(
        ("grouped_series", {o: v}, o, f"grouped_series_{code}", "column")
        for o in ("group_by", "order_by")
        for v, code in ((7, f"missing_{o}_ref"), (None, f"{o}_missing"), ("", f"{o}_missing"))
    ),
    (
        "grouped_series",
        {"order_by": "7"},
        "order_by",
        "grouped_series_group_by_equals_order_by",
        "column",
    ),
    *(("group_key", {"length": v}, "length", NEW, "even") for v in (16.9, "16", True, None)),
    ("group_key", {"length": 15}, "length", "group_key_length_odd", "even"),
    ("group_key", {"length": 6}, "length", "group_key_length_out_of_range", "even"),
    ("group_key", {"length": 66}, "length", "group_key_length_out_of_range", "even"),
    *(("group_key", {"prefix": v}, "prefix", NEW, "text") for v in (None, 5, ["a"])),
    ("group_key", {"group_by": 7}, "group_by", "group_key_missing_group_by_ref", "column"),
    ("group_key", {"group_by": None}, "group_by", "group_key_group_by_missing", "column"),
    *(("text_mask", {"token": v}, "token", NEW, "text") for v in (None, 5, True, ["x"])),
    *(
        ("derived", {"bounds": v}, "bounds", f"derived_bounds_{code}", "min")
        for v, code in (
            ({"max": True}, "invalid"),
            ({"min": False}, "invalid"),
            ({"max": "abc"}, "invalid"),
            ({"max": [1]}, "invalid"),
            ([1, 2], "invalid"),
            ({"min": 5, "max": 1}, "inverted"),
        )
    ),
    ("derived", {"expression": True}, "expression", NEW, "expression"),
    ("derived", {"expression": ["amount"]}, "expression", NEW, "expression"),
    ("derived", {"expression": None}, "expression", "derived_expression_missing", "expression"),
    (
        "derived_aggregate",
        {"column": 7},
        "column",
        "derived_aggregate_missing_column_ref",
        "column",
    ),
    ("derived_aggregate", {"column": None}, "column", "derived_aggregate_column_missing", "column"),
    ("windowed_date", {"anchor": 7}, "anchor", "windowed_date_missing_anchor_ref", "column"),
    ("windowed_date", {"anchor": None}, "anchor", "windowed_date_anchor_missing", "column"),
]
_IDS = [f"{s}-{o}" for s, o, *_ in STRATEGY]

EMAIL = "{first}"
# (provider, options, the option at fault, code, text it shows)
PROVIDER: list[tuple[str, dict[str, Any], str, str, str]] = [
    *(
        ("composite_name_email", {"domain_pool": v}, "domain_pool", code, "texts")
        for v, code in (
            ("abc.com", NEW),
            (["a.test", 5], NEW),
            (5, NEW),
            ([], "empty_domain_pool"),
        )
    ),
    *(
        ("composite_name_email", {"email_format": v}, "email_format", NEW, EMAIL)
        for v in (123, None, "{firs}@{domain}", "{}@{domain}", "{first", "{first.upper}@x", ["x"])
    ),
    *(("person_email", {"domain": v}, "domain", NEW, "text") for v in (123, True, ["x.test"])),
    *(("person_email", {"safe": v}, "safe", NEW, YES_NO) for v in ("false", 0, None)),
    *(
        ("person_dob", {o: v}, o, NEW, WHOLE)
        for o in ("minimum_age", "maximum_age")
        for v in (True, -1, 1.5, "18", None)
    ),
    ("person_dob", {"minimum_age": 50, "maximum_age": 20}, "minimum_age", NEW, "maximum_age"),
    ("person_dob", {"minimum_age": 120}, "minimum_age", NEW, "maximum_age"),
    *(
        ("address_zip", {"formatted": v, "locale": "pt_BR"}, "formatted", NEW, "pt_BR")
        for v in ("false", 0, None)
    ),
    ("address_zip", {"formatted": False}, "formatted", NEW, "pt_BR"),
    ("address_zip", {"formatted": True, "locale": "de_DE"}, "formatted", NEW, "pt_BR"),
    *(
        ("lorem_text", {"ext_word_list": v}, "ext_word_list", NEW, "texts")
        for v in ("abc", [], [5], 5)
    ),
    *(("lorem_text", {"max_nb_chars": v}, "max_nb_chars", NEW, WHOLE) for v in (5.5, 4, "9", None)),
    *(
        (provider, {"text": v}, "text", NEW, "#")
        for provider in ("synthetic_member_id", "synthetic_plan_id")
        for v in ("ID", "", None, 5)
    ),
]
# Items of a `composite_custom` bundle, with the providers that run there only.
BUNDLED: list[tuple[str, dict[str, Any], str, str]] = [
    *(
        ("synthetic_mrn", {"allow_leading_zero": v}, "allow_leading_zero", YES_NO)
        for v in ("false", 1)
    ),
    *(
        ("synthetic_mrn", {"mrn_digit_count": v}, "mrn_digit_count", WHOLE)
        for v in (8.9, "8", 0, True, None)
    ),
    *(("synthetic_mrn", {"mrn_alpha_prefix": v}, "mrn_alpha_prefix", "text") for v in (None, 5)),
    *(
        ("synthetic_ndc", {"ndc_segment_layout": v}, "ndc_segment_layout", "[5, 4, 2]")
        for v in ([9, 9, 9], "5-4-2", [5.9, 4, 2], [5.0, 4, 2], [5, 4], [], 542)
    ),
    ("person_email", {"safe": "false"}, "safe", YES_NO),
    ("person_dob", {"minimum_age": True}, "minimum_age", WHOLE),
    ("address_zip", {"formatted": True}, "formatted", "pt_BR"),
]


def _refusal(entry: str, config: dict[str, Any]) -> DecoyError:
    with pytest.raises(DecoyError) as exc:
        ENTRIES[entry](config)
    return exc.value


def _options(strategy: str, changed: dict[str, Any]) -> dict[str, Any]:
    return {**GOOD[strategy][2], **changed}


# `compile_plan` without a source schema asks a numeric strategy for a `logical_type` first.
_SCHEMA_FREE = ("compile_raw", "compile")


@pytest.mark.parametrize(
    ("strategy", "changed", "option", "code", "shown", "entry"),
    [
        pytest.param(*row, entry, id=f"{name}-{entry}")
        for name, row in zip(_IDS, STRATEGY, strict=True)
        for entry in ENTRIES
        if row[0] != "bucketize" or entry not in _SCHEMA_FREE
    ],
)
def test_a_wrong_value_is_refused(
    tmp_path: Path,
    entry: str,
    strategy: str,
    changed: dict[str, Any],
    option: str,
    code: str,
    shown: str,
) -> None:
    config = job(tmp_path, column_of(strategy, _options(strategy, changed)))
    error = _refusal(entry, config)
    name = GOOD[strategy][0]
    assert (error.code, error.path) == (code, f"tables.b.columns.{name}.provider_config.{option}")
    assert option in str(error) and shown in str(error)


@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(("provider", "options", "option", "code", "shown"), PROVIDER, ids=str)
def test_a_wrong_provider_option_is_refused(
    tmp_path: Path,
    entry: str,
    provider: str,
    options: dict[str, Any],
    option: str,
    code: str,
    shown: str,
) -> None:
    error = _refusal(entry, provider_job(tmp_path, provider, options))
    name = GROUPS.get(provider, ("city",))[0]
    assert (error.code, error.path) == (code, f"tables.b.columns.{name}.provider_config.{option}")
    assert provider in str(error) and shown in str(error)


@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(("provider", "options", "option", "shown"), BUNDLED, ids=str)
def test_a_wrong_option_of_a_bundle_item_is_refused(
    tmp_path: Path, entry: str, provider: str, options: dict[str, Any], option: str, shown: str
) -> None:
    config = provider_job(tmp_path, "composite_custom", bundle(provider, options))
    error = _refusal(entry, config)
    place = f"tables.b.columns.first.provider_config.bundle[0].config.{option}"
    assert (error.code, error.path) == (NEW, place)
    assert provider in str(error) and shown in str(error)


@pytest.mark.parametrize("form", NESTED_FORMS)
@pytest.mark.parametrize("entry", ["config_only_raw", "run"])
@pytest.mark.parametrize(
    ("strategy", "changed", "option", "code"),
    [
        ("fpe", {"charset": "0011"}, "charset", "fpe_charset_duplicate_symbols"),
        ("fpe", {"charset": "0"}, "charset", "fpe_charset_degenerate"),
        ("fpe", {"charset": "01\u00e9"}, "charset", "fpe_charset_non_ascii"),
        ("fpe", {"charset": 5}, "charset", NEW),
        ("fpe", {"checksum": "lun"}, "checksum", "fpe_checksum_unknown_scheme"),
        ("fpe", {"checksum": "iban"}, "checksum", "fpe_checksum_iban_unsupported"),
        ("fpe", {"checksum": "vin"}, "charset", "fpe_checksum_charset_incompatible"),
        ("fpe", {"checksum": False}, "checksum", NEW),
        ("fpe", {"fpe_join_group": "alone"}, "fpe_join_group", "fpe_join_group_singleton"),
        ("truncate", {"length": True}, "length", "truncate_length_invalid"),
        ("truncate", {"length": 0}, "length", "truncate_length_invalid"),
        ("truncate", {"length": None}, "length", "truncate_length_invalid"),
        ("hash", {"truncate": "8"}, "truncate", NEW),
        ("text_mask", {"token": None}, "token", NEW),
    ],
    ids=str,
)
def test_a_nested_child_is_held_to_the_same_values(
    tmp_path: Path,
    form: str,
    entry: str,
    strategy: str,
    changed: dict[str, Any],
    option: str,
    code: str,
) -> None:
    config = job(tmp_path, nested_column(strategy, _options(strategy, changed), form))
    error = _refusal(entry, config)
    place = "strategy_config" if form == "single" else "rules[0].strategy_config"
    assert (error.code, error.path) == (
        code,
        f"tables.b.columns.city.provider_config.{place}.{option}",
    )


def _join(
    folder: Path, card: dict[str, Any], child: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    config = job(folder, column_of("fpe", card))
    columns = config["tables"][1]["columns"]
    at = next(i for i, column in enumerate(columns) if column["name"] == "city")
    columns[at] = {**nested_column("fpe", child, "single"), **extra}
    return config


def test_a_nested_child_joins_a_group_when_it_follows_the_rules_of_the_group(
    tmp_path: Path,
) -> None:
    group = {"charset": "digits", "fpe_join_group": "g"}
    good = _join(tmp_path, group, group)
    for entry in ("config_only", "compile"):
        ENTRIES[entry](good)
    other = _join(tmp_path, group, {**group, "charset": "alphanum"})
    assert _refusal("config_only", other).code == "fpe_join_group_config_mismatch"
    apart = _join(tmp_path, group, group, namespace="m")
    assert _refusal("config_only", apart).code == "fpe_join_group_namespace_mismatch"


ACCEPTED: list[tuple[str, dict[str, Any]]] = [
    ("fpe", {"charset": "0123456789"}),
    ("fpe", {"checksum": None, "fpe_join_group": None}),
    ("fpe", {"checksum": "", "fpe_join_group": ""}),
    ("hash", {"truncate": 1}),
    ("hash", {"truncate": 100}),
    ("hash", {"truncate": None}),
    ("code_set", {"corpus_source": "shipped"}),
    ("code_set", {"corpus_source": None}),
    ("bucketize", {"format": "RANGE"}),
    ("bucketize", {"format": "midpoint"}),
    ("bucketize", {"format": None, "declared_integer_output": False}),
    ("bucketize", {"declared_integer_output": None}),
    ("date_shift", {"group_by": "city"}),
    ("date_shift", {"group_by": None}),
    ("date_shift", {"group_by": ""}),
    ("grouped_series", {"start": -3, "step": 0, "max_step": 0}),
    ("grouped_series", {"generator": "monotone_walk", "step": 2, "max_step": 2}),
    ("group_key", {"length": 8, "prefix": ""}),
    ("group_key", {"length": 64, "prefix": "K-"}),
    ("text_mask", {"token": ""}),
    ("redact", {"redact_with": ["x"]}),
    ("redact", {"redact_with": None}),
    ("redact", {"redact_with": 0}),
    ("derived", {"bounds": {"min": None, "max": "1e3"}}),
    ("derived", {"bounds": {"max": "9007199254740993"}}),
    ("derived", {"bounds": {"min": "nan", "max": "inf"}}),
    ("derived", {"bounds": None}),
    ("derived", {"bounds": {}}),
    ("derived", {"expression": 5}),
    ("derived", {"expression": "True"}),
]


@pytest.mark.parametrize(("strategy", "changed"), ACCEPTED, ids=str)
def test_an_accepted_value_runs(tmp_path: Path, strategy: str, changed: dict[str, Any]) -> None:
    config = job(tmp_path, column_of(strategy, _options(strategy, changed)))
    assert run(config).outputs["b"].num_rows == 3


ACCEPTED_PROVIDER: list[tuple[str, dict[str, Any]]] = [
    ("composite_name_email", {"domain_pool": None}),
    ("composite_name_email", {"domain_pool": ["a.test"]}),
    ("composite_name_email", {"domain_pool": ("a.test", "b.test")}),
    ("composite_name_email", {"email_format": "same@x.test"}),
    ("composite_name_email", {"email_format": "{first[0]}{last}@{domain}"}),
    ("composite_name_email", {"email_format": "{first:.1}.{last}@{domain}"}),
    ("person_email", {"domain": "x.test"}),
    ("person_email", {"domain": "", "safe": False}),
    ("person_email", {"domain": None, "safe": True}),
    ("person_dob", {"minimum_age": 18}),
    ("person_dob", {"maximum_age": 5}),
    ("person_dob", {"minimum_age": 0, "maximum_age": 0}),
    ("address_zip", {"formatted": False, "locale": "pt_BR"}),
    ("address_zip", {"formatted": True, "locale": "pt-br"}),
    ("lorem_text", {"ext_word_list": ["apple", "pear"], "max_nb_chars": 20}),
    ("lorem_text", {"ext_word_list": ("apple", "pear")}),
    ("lorem_text", {"ext_word_list": None, "max_nb_chars": 5}),
    ("synthetic_member_id", {"text": "ID%%%%"}),
    ("synthetic_plan_id", {"text": "P$$@!"}),
]
# A mask cannot draw these two providers yet, so their options are judged and not run.
JUDGED_ONLY = [
    bundle("synthetic_mrn", {"mrn_digit_count": 5, "mrn_alpha_prefix": "M"}),
    bundle("synthetic_mrn", {"allow_leading_zero": None}),
    bundle("synthetic_ndc", {"ndc_segment_layout": [5, 4, 1]}),
    bundle("synthetic_ndc", {"ndc_segment_layout": None}),
]


@pytest.mark.parametrize(("provider", "options"), ACCEPTED_PROVIDER, ids=str)
def test_an_accepted_provider_option_runs(
    tmp_path: Path, provider: str, options: dict[str, Any]
) -> None:
    config = provider_job(tmp_path, provider, options)
    assert run(config).outputs["b"].num_rows == 3


@pytest.mark.parametrize("options", JUDGED_ONLY, ids=str)
def test_an_accepted_option_of_a_bundle_item_validates(
    tmp_path: Path, options: dict[str, Any]
) -> None:
    ENTRIES["config_only"](provider_job(tmp_path, "composite_custom", options))


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("wrap", [lambda text: [text], lambda text: {"k": text}], ids=["l", "m"])
@pytest.mark.parametrize(
    ("strategy", "option"),
    [
        ("fpe", "charset"),
        ("fpe", "checksum"),
        ("fpe", "fpe_join_group"),
        ("hash", "truncate"),
        ("bucketize", "format"),
        ("grouped_series", "start"),
        ("grouped_series", "group_by"),
        ("group_key", "length"),
        ("group_key", "prefix"),
        ("text_mask", "token"),
        ("derived", "bounds"),
        ("derived", "expression"),
        ("derived_aggregate", "column"),
        ("windowed_date", "anchor"),
    ],
)
def test_the_value_is_in_no_text_a_user_sees(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    entry: str,
    strategy: str,
    option: str,
    wrap: Any,
) -> None:
    config = job(tmp_path, column_of(strategy, _options(strategy, {option: wrap(MARKER)})))
    error = _refusal(entry, config)
    assert error.__cause__ is None and error.__context__ is None
    assert not any(
        MARKER in text for text in (str(error), repr(error), str(error.path), caplog.text)
    )


def test_a_provider_the_caller_supplies_keeps_its_own_options(tmp_path: Path) -> None:
    config = parsed(provider_job(tmp_path, "person_dob", {"minimum_age": "young"}))
    register_faker_provider_v2("person_dob", lambda fake: "x")
    try:
        run_config_only_checks(config)
    finally:
        _unregister_faker_provider_v2("person_dob")
