"""T0: the column rules shared by the strategies that accept only a few column keys."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.config import ColumnConfig
from decoy_engine.plan.checks import _column_rules as rules

_STRATEGY = "no_such_strategy"
_KEYS = frozenset(
    {"name", "strategy", "namespace", "provider_config", "cardinality_mode", "deterministic"}
)
# Every field of the column model, with a value that is not its default.
_FIELDS: dict[str, Any] = {
    "name": "email",
    "strategy": _STRATEGY,
    "namespace": "other",
    "provider_config": {"a": 1},
    "cardinality_mode": "reuse",
    "deterministic": True,
    "provider": "person_email",
    "scale": 2.0,
    "coherent_with": ["city"],
    "backend_type": "faker",
    "backend_version": "1",
    "pool_size": 10,
    "vault": True,
    "allow_collisions": True,
    "dtype": "string",
    "when": "email == 'x'",
    "logical_type": "string",
    "parse_format": "%Y",
    "sentinel_to_null": ["x"],
    "error_policy": "quarantine",
    "output_format": "%Y",
}


def _column(**extra: Any) -> dict[str, Any]:
    return {"name": "c", "strategy": _STRATEGY, **extra}


def test_every_field_of_the_column_model_has_a_value_here() -> None:
    assert set(_FIELDS) == set(ColumnConfig.model_fields)


@pytest.mark.parametrize("key", sorted(_FIELDS))
def test_a_setting_outside_the_accepted_keys_has_a_position(key: str) -> None:
    found = rules.unsupported_setting_at("t", _column(**{key: _FIELDS[key]}), _KEYS)
    if key in _KEYS:
        assert found is None
    else:
        assert found == rules.column_at("t", _FIELDS["name"] if key == "name" else "c", key)


def test_a_key_at_its_model_default_is_accepted() -> None:
    dumped = ColumnConfig(name="c", strategy="redact").model_dump()
    assert rules.unsupported_setting_at("t", dumped, _KEYS) is None


@pytest.mark.parametrize("mode", [None, "reuse"])
def test_an_accepted_cardinality_mode(mode: Any) -> None:
    col = _column(cardinality_mode=mode)
    assert rules.unsupported_setting_at("t", col, _KEYS) is None


@pytest.mark.parametrize("mode", ["distinct", "preserve", ""])
def test_another_cardinality_mode_has_a_position(mode: str) -> None:
    found = rules.unsupported_setting_at("t", _column(cardinality_mode=mode), _KEYS)
    assert found == rules.column_at("t", "c", "cardinality_mode")


def test_the_first_refused_key_is_named() -> None:
    col = _column(when="x", vault=True)
    assert rules.unsupported_setting_at("t", col, _KEYS) == rules.column_at("t", "c", "when")


def _path(at: Any) -> str:
    return rules.refusal(at).key


def test_a_nested_child_is_found_in_the_single_form() -> None:
    col = {"name": "c", "strategy": "nested", "provider_config": {"strategy": _STRATEGY}}
    found = rules.nested_child_at("t", col, _STRATEGY)
    assert found is not None
    assert _path(found) == "tables.t.columns.c.provider_config.strategy"


def test_a_nested_child_is_found_in_a_rule() -> None:
    col = {
        "name": "c",
        "strategy": "nested",
        "provider_config": {"rules": [{"strategy": "redact"}, {"strategy": _STRATEGY}]},
    }
    found = rules.nested_child_at("t", col, _STRATEGY)
    assert found is not None
    assert _path(found) == "tables.t.columns.c.provider_config.rules[1].strategy"


def test_a_top_level_column_is_not_a_nested_child() -> None:
    assert rules.nested_child_at("t", _column(), _STRATEGY) is None


def test_columns_yields_each_column_with_its_table() -> None:
    config = {
        "tables": [
            {"name": "a", "columns": [{"name": "x"}, "not a mapping"]},
            "not a table",
            {"name": "b", "columns": None},
            {"name": "c", "columns": [{"name": "y"}]},
        ]
    }
    assert [(t, c["name"]) for t, c in rules.columns(config)] == [("a", "x"), ("c", "y")]
    assert list(rules.columns({"tables": "x"})) == []


def test_key_pairs_are_composite_keys_by_position() -> None:
    config = {
        "relationships": [
            {"parent": "not a mapping"},
            {
                "parent": {"table": "p", "columns": ["a", "b"]},
                "children": [{"table": "c", "columns": ["x", "y"]}, "not a mapping"],
                "orphan_policy": "warn",
            },
        ]
    }
    assert list(rules.key_pairs(config)) == [
        (1, "warn", ("p", "a"), ("c", "x")),
        (1, "warn", ("p", "b"), ("c", "y")),
    ]
    assert list(rules.key_pairs({})) == []
