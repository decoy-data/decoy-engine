"""The plan check of `text_redact` and `text_mask` options: code, path and value-free text."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._ner_config import checked_text_mask_options
from decoy_engine.execution._strategies._text_redact import checked_options
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan.checks._text_options import check_text_options
from decoy_engine.profile import Profile
from decoy_engine.transforms.text_options import (
    text_mask_option_finding,
    text_redact_option_finding,
)
from tests._exception_surfaces import rendered_surfaces

BASE = "tables.customers.columns.name.provider_config"
CANARY = "sk-live-canary-0123456789"


def _config(strategy: str, options: Any) -> dict[str, Any]:
    entry = {"name": "name", "strategy": strategy, "namespace": "ns", "provider_config": options}
    return {"tables": [{"name": "customers", "columns": [entry]}]}


REDACT_CASES = [
    ({"token": 5}, f"{BASE}.token"),
    ({"token": None}, f"{BASE}.token"),
    ({"label_token": "false"}, f"{BASE}.label_token"),
    ({"detectors": "email"}, f"{BASE}.detectors"),
    ({"detectors": ["email", "emial"]}, f"{BASE}.detectors[1]"),
    ({"detectors": ["email", 5]}, f"{BASE}.detectors[1]"),
    ({"tokn": "X"}, BASE),
    ({"ner_model": "m"}, BASE),
    ({"ner": {}}, f"{BASE}.ner"),
    ({"ner": "yes"}, f"{BASE}.ner"),
    ({"ner": {"modle": "m"}}, f"{BASE}.ner"),
    ({"ner": {"model": 5}}, f"{BASE}.ner.model"),
    ({"ner": {"entities": ["PERSON"]}}, f"{BASE}.ner.entities[0]"),
]
MASK_CASES = [
    ({"ner_model": "m"}, BASE),
    ({"unmatched_span_policy": "passthrough", "ner": {}}, f"{BASE}.ner"),
    ({"ner": {"entities": ["PERSON"]}}, f"{BASE}.ner.entities[0]"),
]


@pytest.mark.parametrize(("options", "path"), REDACT_CASES, ids=lambda v: repr(v)[:50])
def test_a_refused_text_redact_option_has_the_code_and_the_path(options: Any, path: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        check_text_options(_config("text_redact", options))
    assert info.value.code == "mask.text_redact_option_invalid"
    assert info.value.path == path


@pytest.mark.parametrize(("options", "path"), MASK_CASES, ids=lambda v: repr(v)[:50])
def test_a_refused_text_mask_option_has_the_code_and_the_path(options: Any, path: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        check_text_options(_config("text_mask", options))
    assert info.value.code == "mask.text_mask_option_invalid"
    assert info.value.path == path


@pytest.mark.parametrize("key", ["unmatched_span_policy", "sub_floor_span"])
@pytest.mark.parametrize("value", [CANARY, "pasthrough", 5, ["redact"], True])
def test_a_text_mask_policy_outside_its_choices_is_refused(key: str, value: Any) -> None:
    with pytest.raises(PlanCompileError) as info:
        check_text_options(_config("text_mask", {key: value}))
    assert info.value.code == "mask.text_mask_option_invalid"
    assert info.value.path == f"{BASE}.{key}"
    with pytest.raises(StrategyError):
        checked_text_mask_options({key: value})
    check_text_options(_config("text_mask", {key: None}))
    check_text_options(_config("text_mask", {key: "redact"}))


@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
def test_validate_refuses_tables_given_as_a_tuple_before_their_options(strategy: str) -> None:
    config = _config(strategy, {"ner": {}})
    config["tables"] = tuple(config["tables"])
    with pytest.raises(PlanCompileError) as info:
        run_config_only_checks(config)
    assert info.value.code == "config_container_invalid"
    assert info.value.path == "tables"


@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
def test_validate_refuses_what_the_check_refuses(strategy: str) -> None:
    with pytest.raises(PlanCompileError) as info:
        run_config_only_checks(_config(strategy, {"ner": {}}))
    assert info.value.code == f"mask.{strategy}_option_invalid"


def test_compile_refuses_what_the_check_refuses(simple_profile: Profile) -> None:
    config = _config("text_redact", {"detectors": ["emial"]})
    with pytest.raises(PlanCompileError) as info:
        compile_plan(config, simple_profile, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert info.value.code == "mask.text_redact_option_invalid"
    assert info.value.path == f"{BASE}.detectors[0]"


@pytest.mark.parametrize(
    "options",
    [
        {"token": [CANARY]},
        {"token": {CANARY: 1}},
        {"detectors": CANARY},
        {"detectors": [CANARY]},
        {"detectors": ["email", CANARY]},
        {CANARY: "x"},
        {"label_token": CANARY},
        {"ner": CANARY},
        {"ner": {CANARY: 1}},
        {"ner": {"model": [CANARY]}},
        {"ner": {"entities": [CANARY]}},
    ],
    ids=lambda v: repr(v)[:40],
)
@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
def test_no_surface_of_the_refusal_holds_a_value_or_a_written_key(
    strategy: str, options: Any, caplog: pytest.LogCaptureFixture
) -> None:
    finding = (
        text_redact_option_finding if strategy == "text_redact" else text_mask_option_finding
    )(options)
    if finding is None:
        pytest.skip("text_mask leaves this key to its own check")
    with pytest.raises(PlanCompileError) as info:
        check_text_options(_config(strategy, options))
    for name, text in rendered_surfaces(info.value, caplog).items():
        assert CANARY not in text, name


def test_the_check_does_not_change_the_config() -> None:
    for options in ({"token": "T", "detectors": ("email",), "ner": None}, {"detectors": "email"}):
        config = _config("text_redact", options)
        before = copy.deepcopy(config)
        try:
            check_text_options(config)
        except PlanCompileError:
            pass
        assert config == before


_VALUES = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-2, 2),
    st.text(max_size=5),
    st.lists(st.sampled_from(["email", "ssn", "emial", 5]), max_size=3),
    st.dictionaries(st.sampled_from(["model", "entities", "x"]), st.none(), max_size=2),
)
_OPTIONS = st.dictionaries(
    st.sampled_from(["token", "label_token", "detectors", "ner", "tokn", "min_days"]),
    _VALUES,
    max_size=4,
)


@settings(deadline=None)
@given(options=_OPTIONS)
def test_the_check_refuses_exactly_what_the_resolvers_raise_for(options: dict[str, Any]) -> None:
    for strategy, resolver in (
        ("text_redact", checked_options),
        ("text_mask", checked_text_mask_options),
    ):
        refused = raised = False
        try:
            check_text_options(_config(strategy, options))
        except PlanCompileError:
            refused = True
        try:
            resolver(options)
        except StrategyError as exc:
            raised = True
            assert exc.code == "text_option_invalid"
        assert refused == raised


def test_every_identity_of_the_rule_is_described_in_the_reason_docs() -> None:
    docs = (Path(__file__).resolve().parents[4] / "docs" / "reasons.md").read_text(encoding="utf-8")
    for identity in (
        "config.mask.text_redact_option_invalid",
        "config.mask.text_mask_option_invalid",
        "plan.nested_key_unknown",
        "runtime.text_option_invalid",
    ):
        assert f"`{identity}`" in docs, identity
