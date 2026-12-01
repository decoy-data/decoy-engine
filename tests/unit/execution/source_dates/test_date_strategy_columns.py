"""AT-V22: which columns of a table a date strategy reads, by the config view and the plan view.

The config view feeds Door 1 and the plan view feeds Door 2. For every row both give the same
set. S1's strategy set is iterated, so a new member is covered without a second list.
"""

from __future__ import annotations

import datetime
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.pipeline._routing_facts import build_routing_facts
from decoy_engine.plan.column_access import (
    config_date_reads,
    date_strategy_columns,
    plan_date_reads,
    windowed_date_anchor,
)
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.date_preserve import STRATEGIES
from tests._declared_schema import declare_rest
from tests.native._chunked_entry_support import ENGINE_VERSION, make_config

REGISTRY = get_default_registry()


def _entry(name: str, strategy: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


def _table(*columns: dict[str, Any]) -> dict[str, Any]:
    return {"name": "t", "columns": list(columns)}


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_each_strategy_in_the_shared_set_reads_its_own_column(strategy: str) -> None:
    table = _table(_entry("c", strategy, namespace="n"), _entry("k", "passthrough"))
    assert config_date_reads(table, REGISTRY) == frozenset({"c"})


def test_a_when_gate_does_not_change_the_read() -> None:
    table = _table(_entry("c", "date_shift", when={"column": "k", "op": "eq", "value": 1}))
    assert config_date_reads(table, REGISTRY) == frozenset({"c"})


def test_a_windowed_date_reads_its_anchor_not_its_own_column() -> None:
    table = _table(_entry("w", "windowed_date", provider_config={"anchor": "d", "max_days": 3}))
    assert config_date_reads(table, REGISTRY) == frozenset({"d"})


@pytest.mark.parametrize("config", [None, {}, {"anchor": None}, {"anchor": 7}, {"anchor": ""}])
def test_a_missing_or_unusable_anchor_is_no_date_read(config: dict[str, Any] | None) -> None:
    assert windowed_date_anchor(config) is None
    table = _table(_entry("w", "windowed_date", provider_config=config))
    assert config_date_reads(table, REGISTRY) == frozenset()


def test_a_nested_entry_is_not_a_date_read_of_its_column() -> None:
    """The JSON child runs `date_shift` on a path inside the cell, not on the column."""
    nested = {"target": "$.born", "strategy": "date_shift", "strategy_config": {"max_days": 3}}
    table = _table(_entry("n", "nested", provider_config=nested))
    assert config_date_reads(table, REGISTRY) == frozenset()


def test_a_composite_provider_is_never_a_date_read() -> None:
    composites = [
        p
        for p in sorted(REGISTRY.known_providers())
        if REGISTRY.get_capabilities(p).backend_type == "composite"
    ]
    assert composites, "the default registry has a composite provider"
    table = _table(_entry("c", "date_shift", provider=composites[0]))
    assert config_date_reads(table, REGISTRY) == frozenset()


def test_the_k_and_kelvin_sign_names_are_two_names() -> None:
    kelvin = chr(0x212A)  # lower-cases to "k" but is not the field `K`
    table = _table(_entry("K", "date_shift"), _entry(kelvin, "date_shift"))
    assert config_date_reads(table, REGISTRY) == frozenset({"K", kelvin})


def test_non_mapping_columns_and_a_missing_columns_key_read_nothing() -> None:
    assert config_date_reads({"name": "t"}, REGISTRY) == frozenset()
    assert config_date_reads({"name": "t", "columns": [None, 3, "x"]}, REGISTRY) == frozenset()


def test_the_classifier_takes_entries_of_one_shape() -> None:
    entries = [
        ("a", "date_shift", None, None),
        ("b", "bucket_perturb", None, {}),
        ("w", "windowed_date", None, {"anchor": "z"}),
        ("x", "hash", None, None),
        (7, "date_shift", None, None),
    ]
    assert date_strategy_columns(entries, REGISTRY) == frozenset({"a", "b", "z"})


def _plan_reads(columns: list[dict[str, Any]], names: list[str]) -> frozenset[str]:
    """The plan view over the plan the run compiles for `columns` on a table of date32 columns."""
    config = make_config(columns)
    del config["sources"]
    table = pa.table({n: pa.array([datetime.date(2020, 1, 1)], pa.date32()) for n in names})
    declare_rest(config, {"t": table})
    facts = build_routing_facts(
        config,
        {"t": table},
        registry=REGISTRY,
        source_loader_schemas=None,
        engine_version=ENGINE_VERSION,
        base_dir=None,
        instance_default_locale=None,
    )
    return plan_date_reads(facts.plan, "t", REGISTRY)


ROWS: dict[str, tuple[list[dict[str, Any]], frozenset[str]]] = {
    "date_shift": ([_entry("a", "date_shift", namespace="n")], frozenset({"a"})),
    "bucket_perturb": (
        [_entry("a", "bucket_perturb", namespace="n", provider_config={"bucket": "month"})],
        frozenset({"a"}),
    ),
    "mixed": (
        [
            _entry("a", "date_shift", namespace="n"),
            _entry("b", "passthrough"),
            _entry("c", "redact"),
        ],
        frozenset({"a"}),
    ),
    "windowed_date": (
        [
            _entry("a", "passthrough"),
            _entry(
                "w",
                "windowed_date",
                namespace="n",
                provider_config={"anchor": "a", "max_days": 3},
            ),
        ],
        frozenset({"a"}),
    ),
}


@pytest.mark.parametrize("row", sorted(ROWS))
def test_the_config_view_and_the_plan_view_give_the_same_set(row: str) -> None:
    columns, expected = ROWS[row]
    names = [c["name"] for c in columns]
    config = make_config(columns)
    assert config_date_reads(config["tables"][0], REGISTRY) == expected
    assert _plan_reads(columns, names) == expected
