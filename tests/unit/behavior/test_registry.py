"""BV-6 (guard) and the unit contract of the behavior registry (1.1d plan, A.2 and A.5)."""

from __future__ import annotations

import copy

import pytest

from decoy_engine import reasons
from decoy_engine.behavior import (
    DEFAULT_VERSION,
    MISSING,
    NEWEST_VERSION,
    VERSIONS,
    admit,
    is_listed,
    resolve,
    without_default,
)
from decoy_engine.errors import PipelineValidationError
from tests.unit.behavior._support import CANARY

CODE = "behavior_version_unknown"


def test_bv6_the_list_is_exactly_one_version_and_a_second_needs_part_b() -> None:
    assert VERSIONS == ("1.0",), (
        "A second behavior version needs Part B of docs/plans/2026-12-10-1-1d-behavior-version.md "
        "(plan_version 6, snapshot format, fit and generate checks, pinned plans, records). "
        "Replace this test with the Part B tests; do not edit the tuple alone."
    )
    assert DEFAULT_VERSION == "1.0"
    assert NEWEST_VERSION == "1.0"


def test_resolve_missing_and_listed_return_the_version() -> None:
    assert resolve() == "1.0"
    assert resolve(MISSING) == "1.0"
    assert resolve("1.0") == "1.0"


@pytest.mark.parametrize(
    "value", ["1.1", "", " 1.0", "1.0 ", "1.00", "2", CANARY, 1, 1.0, None, True, [], {}]
)
def test_resolve_refuses_anything_unlisted_with_the_code_and_no_echo(value: object) -> None:
    with pytest.raises(PipelineValidationError) as raised:
        resolve(value)
    assert raised.value.code == CODE
    assert raised.value.path == "global_settings.behavior_version"
    assert CANARY not in str(raised.value)
    assert "Allowed: 1.0" in str(raised.value)


def test_the_code_is_registered_in_the_config_namespace() -> None:
    assert str(reasons.config.BEHAVIOR_VERSION_UNKNOWN) == CODE
    found = reasons.lookup(CODE)
    assert [(s.namespace, s.owner) for s in found] == [("config", "PipelineValidationError")]


def test_without_default_drops_only_the_default() -> None:
    config = {"global_settings": {"seed": 1, "behavior_version": "1.0"}, "tables": []}
    before = copy.deepcopy(config)
    out = without_default(config)
    assert out == {"global_settings": {"seed": 1}, "tables": []}
    assert config == before  # the caller's mapping is never edited


def test_without_default_leaves_a_config_with_no_key_unchanged() -> None:
    config = {"global_settings": {"seed": 1}, "tables": []}
    assert without_default(config) == config
    assert without_default({"tables": []}) == {"tables": []}
    assert without_default({"global_settings": None}) == {"global_settings": None}


def test_without_default_keeps_a_value_that_is_not_the_default() -> None:
    """It never hides an unlisted value: `resolve` runs first and refuses it."""
    config = {"global_settings": {"behavior_version": "1.1"}}
    assert without_default(config) == config


def test_is_listed_is_true_only_for_a_listed_string() -> None:
    assert is_listed("1.0")
    assert not any(is_listed(v) for v in (MISSING, None, "", "1.1", 1, 1.0, ["1.0"]))


def test_admit_refuses_first_and_drops_the_default_without_editing_the_caller() -> None:
    config = {"global_settings": {"seed": 1, "behavior_version": "1.0"}, "tables": []}
    before = copy.deepcopy(config)
    assert admit(config) == {"global_settings": {"seed": 1}, "tables": []}
    assert config == before
    plain = {"global_settings": {"seed": 1}}
    assert admit(plain) is plain  # nothing to drop: the same object
    assert admit({"tables": []}) == {"tables": []}
    with pytest.raises(PipelineValidationError) as raised:
        admit({"global_settings": {"behavior_version": CANARY}})
    assert raised.value.code == CODE
    assert CANARY not in str(raised.value)
