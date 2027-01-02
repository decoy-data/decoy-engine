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


def _keyed(parent: list[dict[str, Any]], child: list[dict[str, Any]], *keys: str) -> dict[str, Any]:
    """Tables `p` and `c` joined on `keys` (same names on both sides), orphans kept."""
    return {
        "tables": [{"name": "p", "columns": parent}, {"name": "c", "columns": child}],
        "relationships": [
            {
                "parent": {"table": "p", "columns": list(keys)},
                "children": [{"table": "c", "columns": list(keys)}],
                "orphan_policy": "preserve",
            }
        ],
    }


KEEP = {"strategy": "passthrough"}


def test_a_child_key_goes_out_as_its_passed_through_parent_does() -> None:
    config = _keyed([{"name": "k", **KEEP}], [{"name": "k", **KEEP}], "k")
    assert _left(config, "k", table="p") == {"k"}
    assert _left(config, "k", "note", table="c") == {"k", "note"}


def test_a_child_key_of_a_masked_parent_does_not_even_with_orphans_kept() -> None:
    config = _keyed([{"name": "k", **HASH}], [{"name": "k", **KEEP}], "k")
    assert _left(config, "k", "note", table="c") == {"note"}


def test_each_part_of_a_composite_key_goes_as_its_own_parent_does() -> None:
    parent = [{"name": "a", **KEEP}, {"name": "b", **HASH}]
    config = _keyed(parent, [{"name": "a", **KEEP}, {"name": "b", **KEEP}], "a", "b")
    assert _left(config, "a", "b", table="c") == {"a"}


def test_an_unlisted_child_key_of_a_masked_parent_does_not() -> None:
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


def test_an_unlisted_child_key_of_a_passed_through_parent_goes_out_unmasked() -> None:
    config = _keyed([{"name": "k", **KEEP}], [], "k")
    assert _left(config, "k", table="c") == {"k"}


def test_a_composite_provider_writes_its_head_whatever_the_strategy_says() -> None:
    head = {
        "name": "email",
        "provider": "composite_name_email",
        "provider_config": {"field": "email"},
        **KEEP,
    }
    assert _left(_config([head]), "email") == set()


def test_the_run_registry_decides_whether_a_composite_head_is_written() -> None:
    """The same `passthrough` on a composite head is written by the default provider and left as
    it was when the run binds that name to a scalar one."""
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    caps = registry.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_name_email"}
    )
    rebound = registry.override(
        "composite_name_email", registry.get_adapter("person_first_name"), caps
    )
    head = {
        "name": "email",
        "strategy": "passthrough",
        "provider": "composite_name_email",
        "provider_config": {"field": "email"},
    }
    config = _config([head])

    assert set(passthrough_columns(config, "t", ["email"])) == set()
    assert set(passthrough_columns(config, "t", ["email"], rebound)) == {"email"}
