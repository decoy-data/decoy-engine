"""The `deterministic` resolver: one answer for a raw column and for its validated form."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.config import ColumnConfig
from decoy_engine.contracts.value_keyed import resolve_deterministic
from decoy_engine.secret_providers import secret_requirements_for_config


def _config(column: dict[str, Any]) -> dict[str, Any]:
    return {"tables": [{"name": "people", "columns": [column]}]}


def _faker(**extra: Any) -> dict[str, Any]:
    return {"name": "first_name", "strategy": "faker", "provider": "person_first_name", **extra}


@pytest.mark.parametrize("column", [{}, {"deterministic": None}, {"strategy": "faker"}])
def test_omitted_or_null_flag_is_false(column: dict[str, Any]) -> None:
    assert resolve_deterministic(column) is False


@pytest.mark.parametrize("value", [True, False, "true", "false", "yes", "no", "on", "off", 1, 0])
def test_every_schema_valid_spelling_reads_as_the_model_reads_it(value: Any) -> None:
    validated = ColumnConfig.model_validate(
        {"name": "c", "strategy": "faker", "deterministic": value}
    )
    assert resolve_deterministic({"deterministic": value}) is validated.deterministic


@pytest.mark.parametrize("value", ["maybe", 2, "", [1]])
def test_a_value_the_schema_refuses_reads_as_its_truthiness(value: Any) -> None:
    assert resolve_deterministic({"deterministic": value}) is bool(value)


def test_validation_stamps_a_bool_for_an_omitted_and_a_null_flag() -> None:
    omitted = ColumnConfig.model_validate({"name": "c", "strategy": "faker"})
    null = ColumnConfig.model_validate({"name": "c", "strategy": "faker", "deterministic": None})
    assert omitted.deterministic is False
    assert null.deterministic is False
    assert omitted.model_dump()["deterministic"] is False


def test_allow_collisions_is_not_folded_into_the_stored_flag() -> None:
    column = ColumnConfig.model_validate(
        {"name": "c", "strategy": "faker", "namespace": "n", "allow_collisions": True}
    )
    assert resolve_deterministic({"allow_collisions": True}) is False
    assert column.deterministic is False


@pytest.mark.parametrize(
    ("column", "keyed"),
    [
        (_faker(), False),
        (_faker(deterministic=None), False),
        (_faker(deterministic=False), False),
        (_faker(deterministic="false"), False),
        (_faker(deterministic=True, namespace="n"), True),
        (_faker(deterministic="true", namespace="n"), True),
        (_faker(allow_collisions=True, namespace="n"), True),
        (_faker(deterministic=False, allow_collisions=True, namespace="n"), True),
    ],
)
def test_the_raw_secret_walk_follows_the_resolver(column: dict[str, Any], keyed: bool) -> None:
    assert bool(secret_requirements_for_config(_config(column))) is keyed


@pytest.mark.parametrize(
    ("given", "sparse", "full"),
    [
        ({}, {}, False),
        ({"deterministic": False}, {"deterministic": False}, False),
        ({"deterministic": None}, {"deterministic": False}, False),
    ],
    ids=["omitted", "explicit-false", "explicit-null"],
)
def test_stamping_keeps_the_sparse_dump_and_fills_the_full_one(
    given: dict[str, Any], sparse: dict[str, Any], full: bool
) -> None:
    column = ColumnConfig.model_validate({"name": "c", "strategy": "faker", **given})
    dumped = column.model_dump(exclude_unset=True)
    assert {k: v for k, v in dumped.items() if k == "deterministic"} == sparse
    assert column.model_dump()["deterministic"] is full
    assert ("deterministic" in column.model_fields_set) is bool(given)


@pytest.mark.parametrize("spelling", ["false", "no", "off", "0", "true", "yes"])
def test_raw_and_validated_requirements_agree_for_string_spellings(spelling: str) -> None:
    for flag in ("deterministic", "allow_collisions"):
        raw = _config(_faker(namespace="n", **{flag: spelling}))
        validated = {
            "tables": [
                {
                    "name": "people",
                    "columns": [
                        ColumnConfig.model_validate(raw["tables"][0]["columns"][0]).model_dump()
                    ],
                }
            ]
        }
        assert secret_requirements_for_config(raw) == secret_requirements_for_config(validated), (
            flag,
            spelling,
        )
