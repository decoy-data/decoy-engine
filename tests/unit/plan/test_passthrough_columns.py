"""`passthrough_columns`: the written columns a run leaves as it read them."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.verification import passthrough_columns

HASH = {"strategy": "hash", "namespace": "n"}


def _config(columns: list[dict[str, Any]], **table: Any) -> dict[str, Any]:
    return {"tables": [{"name": "t", "columns": columns, **table}]}


def _left(config: dict[str, Any], *written: str, table: str = "t") -> set[str]:
    return set(passthrough_columns(config, table, written))


def test_a_passthrough_rule_and_no_rule_pass_through() -> None:
    config = _config([{"name": "a", "strategy": "passthrough"}, {"name": "b", **HASH}])
    assert _left(config, "a", "b", "unlisted") == {"a", "unlisted"}


def test_passthrough_behind_a_condition_passes_every_row() -> None:
    config = _config([{"name": "a", "strategy": "passthrough", "when": "b == 'x'"}])
    assert _left(config, "a") == {"a"}


@pytest.mark.parametrize(
    "entry",
    [
        {"strategy": "truncate", "provider_config": {"length": 20}},
        {"strategy": "text_redact"},
        {"strategy": "redact", "when": "b == 'x'"},
        HASH,
    ],
    ids=["truncate", "text_redact", "redact-when", "hash"],
)
def test_a_column_with_a_rule_of_its_own_does_not(entry: dict[str, Any]) -> None:
    assert _left(_config([{"name": "a", **entry}]), "a") == set()


def test_a_child_key_does_not_and_its_parent_does() -> None:
    config = {
        "tables": [
            {"name": "p", "columns": [{"name": "k", "strategy": "passthrough"}]},
            {"name": "c", "columns": [{"name": "k", "strategy": "passthrough"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["k"]},
                "children": [{"table": "c", "columns": ["k"]}],
                "orphan_policy": "preserve",
            }
        ],
    }
    assert _left(config, "k", table="p") == {"k"}
    assert _left(config, "k", "note", table="c") == {"note"}


def test_an_unlisted_child_key_does_not() -> None:
    config = {
        "tables": [
            {"name": "p", "columns": [{"name": "k", **HASH}]},
            {"name": "c", "columns": []},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["k"]},
                "children": [{"table": "c", "columns": ["k"]}],
                "orphan_policy": "preserve",
            }
        ],
    }
    assert _left(config, "k", "note", table="c") == {"note"}


def test_a_column_another_rule_writes_does_not() -> None:
    config = _config(
        [
            {
                "name": "city",
                "strategy": "joint_mask",
                "provider_config": {"columns": ["city", "zip"]},
            },
            {"name": "zip", "strategy": "passthrough"},
        ]
    )
    assert "zip" not in _left(config, "city", "zip")


def test_a_column_a_derive_makes_goes_out_unmasked_unless_it_has_a_rule() -> None:
    derive = [{"op": "derive", "column": "made", "expression": "a"}]
    columns = [{"name": "a", "strategy": "passthrough"}]
    assert _left(_config(columns, transforms=derive), "a", "made") == {"a", "made"}
    ruled = [*columns, {"name": "made", **HASH}]
    assert _left(_config(ruled, transforms=derive), "a", "made") == {"a"}


def test_a_generated_table_has_none() -> None:
    config = {"tables": [{"name": "g", "generate_columns": [{"name": "a"}], "row_count": 1}]}
    assert _left(config, "a", table="g") == set()
