"""A kept column that another rule writes is not named as unmasked (PRE-RUN-CHECK)."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan import PlanCompileError
from decoy_engine.verification import check_unmasked_columns


def _field(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "pii_candidate": True,
        "detector_hits": ["address"],
        "model_hits": [],
    }


def _core(**tables: list[str]) -> dict[str, Any]:
    return {"tables": [{"name": n, "fields": [_field(c) for c in f]} for n, f in tables.items()]}


def _rule(name: str, strategy: str = "passthrough", **more: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **more}


def _named(config: dict[str, Any], core: dict[str, Any]) -> dict[str, bool]:
    findings = check_unmasked_columns(config, core).findings
    return {f"{f.table}.{f.column}": f.partial for f in findings}


def _group(**more: Any) -> dict[str, Any]:
    return _rule(
        "city",
        "faker",
        provider="composite_city_state_zip",
        coherent_with=["state", "zip"],
        **more,
    )


def test_a_column_that_a_grouped_address_writes_is_not_named() -> None:
    columns = [_group(), _rule("state"), _rule("street")]
    config = {"tables": [{"name": "people", "columns": columns}]}
    core = _core(people=["city", "state", "zip", "street"])
    assert _named(config, core) == {"people.street": False}


@pytest.mark.parametrize(("when", "partial"), [(None, None), ("country == 'US'", True)])
def test_a_column_that_another_rule_writes_in_some_rows_is_partial(
    when: str | None, partial: bool | None
) -> None:
    writer = _rule(
        "pair", "joint_mask", provider_config={"columns": ["pair", "address"]}, when=when
    )
    config = {"tables": [{"name": "people", "columns": [writer, _rule("address")]}]}
    expected = {} if partial is None else {"people.address": partial}
    assert _named(config, _core(people=["address"])) == expected


def test_a_derived_copy_of_the_column_is_still_named() -> None:
    table = {
        "name": "people",
        "columns": [_rule("address")],
        "transforms": [{"op": "derive", "column": "address", "expression": "address"}],
    }
    assert _named({"tables": [table]}, _core(people=["address"])) == {"people.address": False}


def _linked(parent: dict[str, Any], policy: str = "fail") -> dict[str, Any]:
    return {
        "tables": [
            {"name": "people", "columns": [parent]},
            {"name": "orders", "columns": [_rule("owner")]},
            {"name": "lines", "columns": [_rule("buyer")]},
        ],
        "relationships": [
            {
                "parent": {"table": "people", "columns": ["id"]},
                "children": [{"table": "orders", "columns": ["owner"]}],
                "orphan_policy": policy,
            },
            {
                "parent": {"table": "orders", "columns": ["owner"]},
                "children": [{"table": "lines", "columns": ["buyer"]}],
                "orphan_policy": policy,
            },
        ],
    }


_LINKED_CORE = _core(people=["id"], orders=["owner"], lines=["buyer"])


def test_child_keys_of_a_masked_parent_are_not_named() -> None:
    assert _named(_linked(_rule("id", "hash")), _LINKED_CORE) == {}


def test_child_keys_of_a_kept_parent_are_named() -> None:
    assert _named(_linked(_rule("id")), _LINKED_CORE) == {
        "people.id": False,
        "orders.owner": False,
        "lines.buyer": False,
    }


@pytest.mark.parametrize(
    "linked",
    [
        _linked(_rule("id", "hash"), policy="preserve"),
        _linked(_rule("id", "hash", when="country == 'US'")),
    ],
    ids=["orphans keep their value", "parent masked in some rows"],
)
def test_child_keys_that_can_keep_source_values_are_partial(linked: dict[str, Any]) -> None:
    named = _named(linked, _LINKED_CORE)
    assert named["orders.owner"] is True and named["lines.buyer"] is True


def test_an_unlisted_child_key_is_named() -> None:
    config = _linked(_rule("id", "hash"))
    config["tables"][1]["columns"] = []
    assert _named(config, _LINKED_CORE) == {"orders.owner": False, "lines.buyer": False}


def test_a_walk_that_fails_is_not_run_when_report_only(caplog: pytest.LogCaptureFixture) -> None:
    config = _linked(_rule("id", "hash"))
    del config["relationships"][0]["orphan_policy"]
    verdict = check_unmasked_columns(config, _LINKED_CORE, report_only=True)
    assert (verdict.status, verdict.findings) == ("not_run", ())
    assert "PlanCompileError" in caplog.text
    with pytest.raises(PlanCompileError):
        check_unmasked_columns(config, _LINKED_CORE)
