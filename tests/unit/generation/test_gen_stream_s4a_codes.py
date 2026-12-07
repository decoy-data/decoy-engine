"""GEN-STREAM-ALL S4a: a decline of the streamed generation route carries a registered code.

`GenerationResult.reason` for a plan that keeps the whole-table route is `legacy:<code>`, with
`<code>` a `route` reason of the `gen_legacy_` family. The code names no table, column or value.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.generation._admission import ADMISSION_MATRIX, classify_plan
from decoy_engine.generation._plan_entry import generate_tables_streamed
from tests.unit.generation.relational._support import anchored, plan_of
from tests.unit.generation.unique._gu_e2_support import cfg, ref, seq_parent, table

ID = {"name": "id", "type": "sequence", "start": 1}
GROUP = {"name": "g", "type": "categorical", "categories": ["x", "y"]}


def _cat(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": "categorical",
        "categories": [f"v{i}" for i in range(30)],
        **extra,
    }


def _one(*cols: dict[str, Any], rows: int = 10) -> list[dict[str, Any]]:
    return [table("t", rows, list(cols))]


def _tree() -> list[dict[str, Any]]:
    return _one(ID, ref("manager_id", "t"), rows=20)


def _pair() -> list[dict[str, Any]]:
    return [
        seq_parent("pa", 10),
        seq_parent("pb", 10),
        table("j", 20, [ref("a", "pa"), ref("b", "pb")], unique_together=[["a", "b"]]),
    ]


def _conditional() -> list[dict[str, Any]]:
    region = {"name": "region", "type": "categorical", "categories": ["north", "south"]}
    tier = {
        "name": "tier",
        "type": "categorical",
        "categories": ["a", "b"],
        "condition_on": "region",
        "by": {"north": {"weights": [2, 3]}},
    }
    return _one(region, tier)


def _provider(provider: str, **extra: Any) -> list[dict[str, Any]]:
    return _one(ID, {"name": "p", "type": "provider", "provider": provider, **extra})


# Each valid whole-table shape: the tables, then the exact public reason.
PUBLIC = {
    "gen_legacy_unique": lambda: _one(ID, _cat("c", unique=True)),
    "gen_legacy_derived": lambda: _one(
        ID, {"name": "d", "type": "derived", "expression": "id * 2"}
    ),
    "gen_legacy_formula": lambda: _one(ID, {"name": "f", "type": "formula", "formula": "1"}),
    "gen_legacy_grouped_series": lambda: _one(
        ID,
        GROUP,
        {
            "name": "w",
            "type": "grouped_series",
            "group_by": "g",
            "order_by": "id",
            "generator": "monotone_walk",
        },
    ),
    "gen_legacy_derived_aggregate": lambda: _one(
        ID, {"name": "s", "type": "derived_aggregate", "op": "sum", "column": "id"}
    ),
    "gen_legacy_group_key": lambda: _one(
        GROUP, {"name": "k", "type": "group_key", "group_by": "g", "length": 8, "prefix": "G-"}
    ),
    "gen_legacy_categorical_condition_on": _conditional,
    "gen_legacy_reference_to_own_table": _tree,
    "gen_legacy_unique_pair": _pair,
    "gen_legacy_provider_group": lambda: _provider("composite_person", field="first_name"),
    "gen_legacy_provider_batch": lambda: _provider("address_full"),
}

# Shapes whose only decline is a per-column one: S2a holds that column on the streamed core.
HELD = {
    "gen_legacy_unique",
    "gen_legacy_derived",
    "gen_legacy_formula",
    "gen_legacy_grouped_series",
    "gen_legacy_derived_aggregate",
    "gen_legacy_group_key",
    "gen_legacy_categorical_condition_on",
}


@pytest.mark.parametrize("code", sorted(PUBLIC))
def test_a_valid_whole_table_shape_reports_its_registered_code(code: str) -> None:
    result = generate_tables_streamed(plan_of(cfg(PUBLIC[code]())), sink=None)
    assert result.mode == "resident"
    assert ("route", code) in reasons.REASONS
    if code in HELD:
        # GEN-PER-COLUMN S2a: the column runs by its whole-table function inside the core, and the
        # record names it with its registered code.
        assert not result.reason.startswith("legacy:")
        assert code in {d.code for d in result.decline_records}
    else:
        assert result.reason == f"legacy:{code}"


def test_a_parent_anchored_date_reports_its_registered_code() -> None:
    result = generate_tables_streamed(plan_of(anchored()), sink=None)
    assert result.reason == "legacy:gen_legacy_windowed_date_anchor_via"


# Validation-only declines: the config check refuses these shapes, so admission is read directly.
DEFENSIVE = {
    "gen_legacy_inherit_self": [
        table(
            "t",
            5,
            [ID, ref("p", "t"), {"name": "i", "type": "inherit", "via": "p", "column": "id"}],
        )
    ],
    "gen_legacy_duplicate_column_name": _one(ID, dict(ID)),
    "gen_legacy_determinism_fresh": _one(_cat("c", determinism="fresh")),
    "gen_legacy_reference_parent_unresolved": [table("c", 5, [ref("pid", "nowhere")])],
    "gen_legacy_lookup_empty_table": _one(
        {"name": "x", "type": "lookup", "file": "none.csv"}, rows=0
    ),
    "gen_legacy_categories_not_a_nonempty_list": _one(
        {"name": "c", "type": "categorical", "categories": []}
    ),
    "gen_legacy_weights_do_not_match_categories": _one(
        {"name": "c", "type": "categorical", "categories": ["a", "b"], "weights": [1]}
    ),
    "gen_legacy_unknown_kind": _one({"name": "c", "type": "no_such_kind"}),
}


@pytest.mark.parametrize("code", sorted(DEFENSIVE))
def test_a_defensive_decline_carries_its_registered_code(code: str) -> None:
    admission = classify_plan(cfg(DEFENSIVE[code]))
    # An inherit from its own table also has a self reference as its via column, declined first.
    assert code in {d.decline_code for d in admission.declines}
    assert ("route", code) in reasons.REASONS


def test_an_eligible_plan_has_no_decline_code() -> None:
    assert classify_plan(cfg(_one(ID))).decline_code is None


def test_every_decline_identifier_maps_to_a_registered_code() -> None:
    from decoy_engine.generation._admission import decline_code

    ids = [
        *("reference_cardinality_repair", "reference_fitted_fanout", "reference_parent_unresolved"),
        *("reference_to_own_table", "reference_parent_ineligible", "reference_cycle", "unique"),
        *("unique_pair", "determinism_fresh", "statistical_dependent", "duplicate_column_name"),
        *("windowed_date_anchor_via", "windowed_date_anchor_not_in_table"),
        *("windowed_date_anchor_not_earlier", "windowed_date_anchor_not_reproducible"),
        *("windowed_date_anchor_ineligible", "windowed_date_anchor_type_unsupported"),
        *("lookup_empty_table", "lookup_all_null_output", "lookup_value_type_unknown"),
        *("lookup_null_entry", "lookup_nan_entry", "lookup_value_type"),
        *("inherit_parent_unresolved", "inherit_via_not_earlier", "inherit_parent_ineligible"),
        *("statistical_spec_unknown", "statistical_spec_unpinned", "statistical_type_inferred"),
        *("statistical_untyped", "statistical_condition_not_earlier"),
        *("statistical_condition_ineligible", "faker_custom_or_unresolved_provider"),
        *("categorical_condition_on", "categories_not_a_nonempty_list"),
        *("weights_do_not_match_categories", "by_entries_malformed"),
        *("int_category_outside_int64", "mixed_or_unsupported_category_types"),
        *("provider_custom_callback", "provider_unresolved"),
    ]
    for reason in ids:
        assert decline_code(reason) == f"gen_legacy_{reason}"
    assert decline_code("inherit_from_own_table") == "gen_legacy_inherit_self"
    assert decline_code("provider_composite_group") == "gen_legacy_provider_group"
    assert decline_code("provider_draw_path_declined:batch") == "gen_legacy_provider_batch"
    for kind in ("derived", "formula", "grouped_series", "derived_aggregate", "group_key"):
        assert decline_code(f"family_declined:{kind}") == f"gen_legacy_{kind}"
    assert decline_code("family_declined:other") == "gen_legacy_unknown_kind"


def test_a_decline_without_a_registered_code_is_refused() -> None:
    from decoy_engine.generation._admission import decline_code

    with pytest.raises(KeyError):
        decline_code("not_a_decline")


def test_the_matrix_summary_of_a_whole_table_kind_is_the_registry_text() -> None:
    for kind in ("derived", "formula", "grouped_series", "derived_aggregate", "group_key"):
        ok, summary = ADMISSION_MATRIX[kind]
        assert ok is False
        assert summary == reasons.REASONS[("route", f"gen_legacy_{kind}")].summary


def test_decline_summaries_hold_no_value_text() -> None:
    family = [
        spec
        for (ns, code), spec in reasons.REASONS.items()
        if ns == "route" and code.startswith("gen_legacy_")
    ]
    assert len(family) >= 40
    for spec in family:
        assert spec.summary.endswith("so generation keeps the whole-table route.")
        assert not any(ch in spec.summary for ch in '{}"`%')
