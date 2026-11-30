"""`key_column_set`: the reference targets and the resolved `inherit` parent keys (S1b-B0)."""

from __future__ import annotations

from typing import Any

from decoy_engine.generation.pool import KeyColumns, key_column_set


def _ref(name: str, table: str, column: str) -> dict[str, Any]:
    return {"name": name, "type": "reference", "reference_table": table, "reference_column": column}


def _tables() -> list[dict[str, Any]]:
    return [
        {"name": "members", "generate_columns": [{"name": "member_id", "type": "sequence"}]},
        {
            "name": "claims",
            "generate_columns": [
                _ref("member_id", "members", "member_id"),
                {"name": "state", "type": "inherit", "via": "member_id", "column": "state"},
                {"name": "plan", "type": "inherit", "via": "member_id", "column": "plan"},
            ],
        },
        {"name": "lines", "generate_columns": [_ref("claim_id", "claims", "claim_id")]},
    ]


def test_reference_targets_are_unchanged() -> None:
    keys = key_column_set(_tables())
    assert keys.reference_keys == {("members", "member_id"), ("claims", "claim_id")}


def test_a_plan_without_reference_columns_has_no_keys() -> None:
    keys = key_column_set([{"name": "t", "generate_columns": [{"name": "a", "type": "sequence"}]}])
    assert keys == KeyColumns()
    assert keys.inherit_keys == frozenset()


def test_inherit_value_columns_group_by_parent_table_and_resolved_key() -> None:
    keys = key_column_set(_tables())
    assert dict(keys.inherit_values) == {("members", "member_id"): frozenset({"state", "plan"})}
    assert keys.inherit_keys == {("members", "member_id")}


def test_inherit_resolves_the_key_from_the_reference_not_the_via_name() -> None:
    tables = _tables()
    tables[1]["generate_columns"][0] = _ref("mid", "members", "member_id")
    for col in tables[1]["generate_columns"][1:]:
        col["via"] = "mid"
    keys = key_column_set(tables)
    assert dict(keys.inherit_values) == {("members", "member_id"): frozenset({"state", "plan"})}
