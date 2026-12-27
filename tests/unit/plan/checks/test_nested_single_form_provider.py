"""A single-form nested faker child takes `provider` in `strategy_config` or on the column.

The plan refuses a child with a provider in neither place, two different providers, and a
provider that is not a non-blank string. The strategy-site walker and the provider checks see the
provider the child runs with.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.plan.checks._strategy_sites import provider_sites, strategy_sites

COL = "tables.t.columns.c"
OWN = f"{COL}.provider_config.strategy_config.provider"


def _config(own: Any = ..., column: str | None = None, strategy: str = "faker") -> dict[str, Any]:
    child: dict[str, Any] = {"target": "$.d", "strategy": strategy}
    if own is not ...:
        child["strategy_config"] = {"provider": own}
    col: dict[str, Any] = {"name": "c", "strategy": "nested", "provider_config": child}
    if column is not None:
        col["provider"] = column
    return {"tables": [{"name": "t", "columns": [col]}]}


def _refused(config: dict[str, Any]) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as err:
        run_config_only_checks(config)
    return err.value


@pytest.mark.parametrize(
    ("own", "column"),
    [("person_email", None), ("person_email", "person_email"), (..., "person_email")],
    ids=["strategy_config", "both-equal", "column"],
)
def test_a_provider_in_either_place_is_accepted(own: Any, column: str | None) -> None:
    run_config_only_checks(_config(own, column))


def test_no_provider_is_refused_like_a_top_level_faker_column() -> None:
    error = _refused(_config())
    assert (error.code, error.path) == ("faker_requires_provider", OWN)


def test_two_different_providers_are_refused() -> None:
    error = _refused(_config("person_email", "person_last_name"))
    assert (error.code, error.path) == ("nested_provider_differs", OWN)
    assert "person_" not in str(error)


@pytest.mark.parametrize("own", [5, "", " ", None])
@pytest.mark.parametrize("column", [None, "person_email"])
def test_a_provider_that_is_not_a_non_blank_string_is_refused(own: Any, column: str | None) -> None:
    error = _refused(_config(own, column))
    assert (error.code, error.path) == ("nested_rule_provider_invalid", OWN)


@pytest.mark.parametrize(
    ("own", "code"),
    [("no_such", "unknown_provider"), ("synthetic_ssn", "non_poolable_provider_with_pool_backend")],
)
def test_the_provider_checks_read_the_strategy_config_provider(own: str, code: str) -> None:
    error = _refused(_config(own))
    assert (error.code, error.path) == (code, OWN)


def test_the_site_carries_the_provider_and_drops_it_from_the_child_config() -> None:
    config = _config("person_email")
    site = list(strategy_sites(config))[1]
    assert (site.provider, site.provider_path, site.config) == ("person_email", OWN, {})
    assert [(s.path, s.pooled) for s in provider_sites(config)] == [(OWN, True)]


def test_another_strategy_keeps_its_strategy_config_as_written() -> None:
    config = _config("anything", strategy="redact")
    site = list(strategy_sites(config))[1]
    assert (site.provider, site.config) == (None, {"provider": "anything"})
    # So the closed option list of the strategy judges the key: `redact` does not read it.
    assert _refused(config).code == "strategy_option_unknown"
