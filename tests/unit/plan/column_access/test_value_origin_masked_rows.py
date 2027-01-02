"""`ValueOrigins` answers `unmask` (`of`) and the check before a run (`masked_rows`) alike."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.providers_v2 import get_default_registry


def _config(parent: dict[str, Any], child: list[dict[str, Any]], policy: str) -> dict[str, Any]:
    return {
        "tables": [
            {"name": "p", "columns": [{"name": "id", **parent}]},
            {"name": "c", "columns": child},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["ref"]}],
                "orphan_policy": policy,
            }
        ],
    }


_SSN = ("ssn", "regex")
_KEEP = {"strategy": "passthrough"}
_FPE = {"strategy": "fpe", "namespace": "ids"}
_HASH = {"strategy": "hash", "namespace": "ids"}
_GATED = {**_FPE, "when": "id != ''"}
_CHILD = [{"name": "ref", **_KEEP}]


@pytest.mark.parametrize(
    ("parent", "child", "policy", "rows", "reversible", "kept"),
    [
        (_FPE, _CHILD, "fail", "all", True, False),
        (_FPE, _CHILD, "remap", "all", True, False),
        (_FPE, _CHILD, "preserve", "some", False, False),
        (_FPE, _CHILD, "warn", "some", False, False),
        (_HASH, _CHILD, "fail", "all", False, False),
        (_GATED, _CHILD, "fail", "some", False, False),
        (_KEEP, _CHILD, "fail", "none", False, True),
        (_FPE, [], "fail", "none", False, True),
    ],
)
def test_the_two_questions_agree(
    parent: dict[str, Any],
    child: list[dict[str, Any]],
    policy: str,
    rows: str,
    reversible: bool,
    kept: bool,
) -> None:
    origins = ValueOrigins.from_config(_config(parent, child, policy), get_default_registry())
    origin = origins.of("c", "ref")
    assert origins.masked_rows("c", "ref", _SSN) == rows
    assert (origin.fpe is not None, origin.kept) == (reversible, kept)


def test_a_column_overwritten_by_a_grouped_rule_holds_no_source() -> None:
    group = {
        "name": "city",
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "coherent_with": ["state", "zip"],
    }
    config = {"tables": [{"name": "t", "columns": [group, {"name": "state", **_KEEP}]}]}
    origins = ValueOrigins.from_config(config, get_default_registry())
    assert [origins.masked_rows("t", c) for c in ("city", "state", "zip")] == ["all"] * 3
    assert not origins.of("t", "state").kept


def test_a_key_of_a_generated_parent_keeps_its_own_value() -> None:
    """The run resolves a matched key against the generated values, which are the key itself."""
    config = _config(_KEEP, _CHILD, "fail")
    config["tables"][0] = {"name": "p", "row_count": 3, "generate_columns": [{"name": "id"}]}
    origins = ValueOrigins.from_config(config, get_default_registry())
    assert origins.masked_rows("c", "ref") == "none"


def test_a_remapped_orphan_of_a_kept_parent_keeps_its_value() -> None:
    """The parent is overwritten by a grouped rule; an orphan is masked with the parent's own
    rule, which keeps."""
    group = {
        "name": "city",
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "coherent_with": ["state", "zip"],
    }
    config = _config(_KEEP, _CHILD, "remap")
    config["tables"][0]["columns"] = [group, {"name": "id", **_KEEP}]
    config["relationships"][0]["parent"]["columns"] = ["state"]
    config["tables"][0]["columns"][1]["name"] = "state"
    origins = ValueOrigins.from_config(config, get_default_registry())
    assert (origins.masked_rows("p", "state"), origins.masked_rows("c", "ref")) == ("all", "some")


def test_keys_that_lead_back_to_each_other_count_as_kept_in_some_rows() -> None:
    def edge(parent: str, child: str) -> dict[str, Any]:
        return {
            "parent": {"table": parent, "columns": ["id"]},
            "children": [{"table": child, "columns": ["id"]}],
            "orphan_policy": "fail",
        }

    config = {
        "tables": [{"name": t, "columns": [{"name": "id", **_HASH}]} for t in ("a", "b")],
        "relationships": [edge("a", "b"), edge("b", "a")],
    }
    origins = ValueOrigins.from_config(config, get_default_registry())
    assert [origins.masked_rows(t, "id") for t in ("a", "b")] == ["some", "some"]


def test_a_composite_provider_replaces_its_head_whatever_the_strategy_says() -> None:
    """The run lets the provider decide first, so `passthrough` on its head keeps nothing."""
    head = {
        "name": "email",
        "strategy": "passthrough",
        "provider": "composite_name_email",
        "provider_config": {"field": "email"},
    }
    config = {"tables": [{"name": "t", "columns": [head]}]}
    origins = ValueOrigins.from_config(config, get_default_registry())
    assert origins.masked_rows("t", "email") == "all"
    assert not origins.of("t", "email").kept


_GATE = "keep == 1"
_JOINT = {
    "reference": "us_zip5_city_state",
    "columns": ["zip", "city", "state"],
    "key_by": "pid",
}
_COMPOSITE_WITH_WHEN = {
    "name": "email",
    "strategy": "faker",
    "provider": "composite_name_email",
    "provider_config": {"field": "email"},
    "when": _GATE,
}
_CITY = {"name": "city", "strategy": "joint_mask", "provider_config": _JOINT}
_ZIP = {"name": "zip", "strategy": "hash", "namespace": "zip"}


@pytest.mark.parametrize(
    ("columns", "column", "kind", "kept", "rows"),
    [
        # A composite head runs without its `when:`: written on every row.
        ([_COMPOSITE_WITH_WHEN], "email", ("email", "regex"), False, "all"),
        # A scalar passthrough with a `when:` leaves every cell.
        ([{"name": "ssn", "strategy": "passthrough", "when": _GATE}], "ssn", _SSN, True, "none"),
        # Two writers, each under the gate: rows with `keep == 0` keep their value.
        (
            [{**_CITY, "when": _GATE}, {**_ZIP, "when": _GATE}],
            "zip",
            ("us_zip", "regex"),
            False,
            "some",
        ),
        # The same gated hash beside a sibling that writes every row: nothing is left.
        ([_CITY, {**_ZIP, "when": _GATE}], "zip", ("us_zip", "regex"), False, "all"),
    ],
    ids=["composite_head", "scalar_passthrough", "two_gated_writers", "ungated_sibling"],
)
def test_a_gated_rule_is_answered_alike_by_unmask_and_the_pre_run_check(
    columns: list[dict[str, Any]], column: str, kind: tuple[str, str], kept: bool, rows: str
) -> None:
    registry = get_default_registry()
    config = {"tables": [{"name": "t", "columns": columns}]}
    origins = ValueOrigins.from_config(config, registry)

    assert origins.of("t", column).kept is kept
    assert origins.masked_rows("t", column, kind) == rows
    # The post-scan side exempts no row in any of these, and judges the whole column.
    assert origins.row_rule("t", column) is None
