"""GEN-PER-COLUMN S1: the admission allowlist and the per-table column split (V1, V2, V12)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from decoy_engine import reasons
from decoy_engine.config import GENERATE_TYPES
from decoy_engine.generation._admission import PlanAdmission, classify_plan
from decoy_engine.generation.stream import _column_plan as cp
from decoy_engine.generation.stream._column_plan import (
    HELD_CODES,
    HELD_KINDS,
    plan_needs_legacy,
    plan_table_columns,
)
from tests.parity import _f0_fixtures as fx

_ID: dict[str, Any] = {"name": "id", "type": "sequence"}
_NAME: dict[str, Any] = {"name": "first_name", "type": "faker", "faker_type": "first_name"}
_EMAIL: dict[str, Any] = {"name": "email", "type": "faker", "faker_type": "email", "unique": True}


def _table(name: str, *cols: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {**fx.table(name, 50, [dict(c) for c in cols]), **extra}


def _base() -> dict[str, Any]:
    return fx.config([_table("t", _ID, _NAME, _EMAIL)])


def _verdict(
    cfg: dict[str, Any],
    snapshot: dict[str, Callable[..., Any]] | None = None,
    *,
    eligible: tuple[tuple[str, str], ...] = (),
) -> bool:
    """`plan_needs_legacy` on a plan; `eligible` forces columns admitted to isolate one rule."""
    adm = classify_plan(cfg, provider_snapshot=snapshot)
    forced = tuple(
        dataclasses.replace(c, eligible=True, decline_code="")
        if (c.table, c.column) in eligible
        else c
        for c in adm.columns
    )
    return plan_needs_legacy(cfg, PlanAdmission(forced), snapshot)


def _held(cfg: dict[str, Any], table: str = "t") -> list[str]:
    return [c.column for c in classify_plan(cfg).columns if c.table == table and not c.eligible]


def test_base_plan_with_a_held_unique_faker_streams_the_rest() -> None:
    cfg = _base()
    assert _held(cfg) == ["email"]
    assert _verdict(cfg) is False


def test_plan_with_no_decline_gives_false() -> None:
    assert _verdict(fx.config([_table("t", _ID, _NAME)])) is False


def test_rule_a_determinism_fresh_goes_legacy() -> None:
    fresh = {"name": "f", "type": "faker", "faker_type": "word", "determinism": "fresh"}
    cfg = fx.config([_table("t", _ID, _NAME, _EMAIL, fresh)])
    assert _verdict(cfg) is True


def test_rule_a_propagation_decline_goes_legacy() -> None:
    parent = _table(
        "p", _ID, {"name": "code", "type": "faker", "faker_type": "ssn", "unique": True}
    )
    child = _table(
        "c",
        _ID,
        {"name": "pid", "type": "reference", "reference_table": "p", "reference_column": "code"},
    )
    cfg = fx.config([parent, child])
    codes = {c.column: c.decline_code for c in classify_plan(cfg).columns}
    assert codes["pid"] == "gen_legacy_reference_parent_ineligible"
    assert _verdict(cfg) is True


def test_rule_b_unique_on_a_reference_goes_legacy() -> None:
    parent = _table("p", _ID)
    child = _table(
        "c",
        _ID,
        {
            "name": "pid",
            "type": "reference",
            "reference_table": "p",
            "reference_column": "id",
            "unique": True,
        },
    )
    cfg = fx.config([parent, child])
    assert _held(cfg, "c") == ["pid"]
    assert _verdict(cfg) is True


def test_rule_b_custom_provider_with_unique_goes_legacy() -> None:
    col = {"name": "x", "type": "faker", "faker_type": "my_custom", "unique": True}
    cfg = fx.config([_table("t", _ID, _NAME, col)])
    snap = {"my_custom": lambda f: "v"}
    assert _verdict(cfg, snap) is True


def test_rule_b_override_of_a_built_in_name_with_unique_goes_legacy() -> None:
    cfg = _base()
    assert _verdict(cfg, {"email": lambda f: "v"}) is True
    assert _verdict(cfg, None) is False


def test_rule_c_per_parent_aggregate_alone_goes_legacy() -> None:
    # Only the aggregate links the plan to legacy: it is forced admitted, and the one held column
    # sits in a third table that nothing reads, so rules A, B, D, E and F all pass.
    total = {
        "name": "total",
        "type": "derived_aggregate",
        "op": "sum",
        "column": "amount",
        "from_table": "lines",
        "via": "oid",
    }
    lines = [
        {"name": "lid", "type": "sequence"},
        {"name": "oid", "type": "reference", "reference_table": "orders", "reference_column": "id"},
        {"name": "amount", "type": "sequence"},
    ]
    cfg = fx.config(
        [
            _table("orders", _ID, total),
            _table("lines", *lines),
            _table("people", _ID, _EMAIL),
        ]
    )
    assert _held(cfg, "people") == ["email"]
    assert _verdict(cfg, eligible=(("orders", "total"),)) is True
    assert _verdict(fx.config([_table("people", _ID, _EMAIL)])) is False


def test_rule_d_held_reference_key_goes_legacy() -> None:
    parent = _table(
        "p", _ID, {"name": "code", "type": "faker", "faker_type": "ssn", "unique": True}
    )
    child = _table(
        "c",
        _ID,
        {"name": "pid", "type": "reference", "reference_table": "p", "reference_column": "code"},
    )
    cfg = fx.config([parent, child])
    assert _verdict(cfg, eligible=(("c", "pid"),)) is True


def test_rule_d_held_inherit_value_goes_legacy() -> None:
    parent = _table(
        "p", _ID, {"name": "code", "type": "faker", "faker_type": "ssn", "unique": True}
    )
    child = _table(
        "c",
        _ID,
        {"name": "pid", "type": "reference", "reference_table": "p", "reference_column": "id"},
        {"name": "pcode", "type": "inherit", "via": "pid", "column": "code"},
    )
    cfg = fx.config([parent, child])
    assert _verdict(cfg, eligible=(("c", "pid"), ("c", "pcode"))) is True


def test_rule_d_windowed_date_anchor_on_a_held_column_goes_legacy() -> None:
    dob = {"name": "dob", "type": "faker", "faker_type": "date_of_birth", "unique": True}
    ev = {"name": "ev", "type": "windowed_date", "anchor": "dob", "min_days": 1, "max_days": 30}
    cfg = fx.config([_table("t", _ID, dob, ev)])
    assert _verdict(cfg, eligible=(("t", "ev"),)) is True


def test_rule_d_a_held_reader_of_a_held_sibling_is_allowed() -> None:
    cols = [
        _ID,
        {"name": "a", "type": "faker", "faker_type": "ssn", "unique": True},
        {"name": "b", "type": "derived", "expression": "a"},
    ]
    assert _verdict(fx.config([_table("t", *cols)])) is False


def test_rule_d_another_table_reading_a_held_column_goes_legacy() -> None:
    parent = _table(
        "p", _ID, {"name": "code", "type": "faker", "faker_type": "ssn", "unique": True}
    )
    other = _table(
        "o",
        _ID,
        {"name": "pid", "type": "reference", "reference_table": "p", "reference_column": "id"},
        {"name": "d", "type": "windowed_date", "anchor": "code", "anchor_via": "pid"},
    )
    cfg = fx.config([parent, other])
    assert _verdict(cfg, eligible=(("o", "d"),)) is True


def test_rule_e_statistical_column_in_a_held_table_goes_legacy() -> None:
    st_col = {"name": "s", "type": "statistical", "snapshot_file": "x.json", "source_column": "s"}
    cfg = fx.config([_table("t", _ID, _EMAIL, st_col)])
    assert _verdict(cfg, eligible=(("t", "s"),)) is True


def test_rule_e_formula_with_references_goes_legacy() -> None:
    f = {"name": "f", "type": "formula", "formula": "i", "references": ["id"]}
    assert _verdict(fx.config([_table("t", _ID, f)])) is True
    plain = {"name": "f", "type": "formula", "formula": "i"}
    assert _verdict(fx.config([_table("t", _ID, plain)])) is False


def test_rule_f_table_with_only_a_held_column_goes_legacy() -> None:
    f = {"name": "f", "type": "formula", "formula": "i"}
    cfg = fx.config([_table("t", f)])
    assert _held(cfg) == ["f"]
    assert _verdict(cfg) is True


def test_unique_together_pair_goes_legacy() -> None:
    parent = _table("p", _ID)
    ref = {"type": "reference", "reference_table": "p", "reference_column": "id"}
    child = _table(
        "c", _ID, {"name": "a", **ref}, {"name": "b", **ref}, unique_together=[["a", "b"]]
    )
    cfg = fx.config([parent, child])
    assert {c.decline_code for c in classify_plan(cfg).columns if not c.eligible} == {
        "gen_legacy_unique_pair"
    }
    assert _verdict(cfg) is True


def _registered_legacy_codes() -> list[str]:
    return sorted(
        c for (group, c) in reasons.REASONS if group == "route" and c.startswith("gen_legacy_")
    )


@pytest.mark.parametrize("code", [c for c in _registered_legacy_codes() if c not in HELD_CODES])
def test_every_other_registered_code_goes_legacy(code: str) -> None:
    cfg = _base()
    adm = classify_plan(cfg)
    forced = tuple(
        dataclasses.replace(c, decline_code=code) if not c.eligible else c for c in adm.columns
    )
    assert plan_needs_legacy(cfg, PlanAdmission(forced), None) is True


def test_held_lists_are_subsets_of_the_registry_and_the_config_kinds() -> None:
    registered = set(_registered_legacy_codes())
    assert registered >= HELD_CODES
    assert "gen_legacy_unique_pair" not in HELD_CODES
    assert GENERATE_TYPES >= HELD_KINDS


def test_a_held_code_with_an_unlisted_kind_goes_legacy() -> None:
    cfg = fx.config([_table("t", _ID, {"name": "r", "type": "lookup"})])
    adm = classify_plan(cfg)
    forced = tuple(
        dataclasses.replace(c, eligible=False, decline_code="gen_legacy_unique")
        if c.column == "r"
        else c
        for c in adm.columns
    )
    assert plan_needs_legacy(cfg, PlanAdmission(forced), None) is True


def test_module_exports_only_the_planned_names() -> None:
    assert set(cp.__all__) == {
        "HELD_CODES",
        "HELD_KINDS",
        "TableColumnPlan",
        "plan_needs_legacy",
        "plan_table_columns",
    }


_KINDS = st.sampled_from(["plain", "held"])


@seed(20261206)
@settings(max_examples=60, deadline=None, derandomize=True)
@given(kinds=st.lists(_KINDS, min_size=0, max_size=8))
def test_column_plan_property(kinds: list[str]) -> None:
    cols: list[dict[str, Any]] = []
    for i, kind in enumerate(kinds):
        if kind == "plain":
            cols.append({"name": f"c{i}", "type": "faker", "faker_type": "word"})
        else:
            cols.append({"name": f"c{i}", "type": "faker", "faker_type": "ssn", "unique": True})
    table = _table("t", *cols)
    adm = classify_plan(fx.config([table]))
    plan = plan_table_columns(table, adm)
    held_names = [c["name"] for c, k in zip(cols, kinds, strict=True) if k == "held"]
    assert [c["name"] for c in plan.held] == held_names
    if not held_names:
        assert plan.kept == () and plan.held == ()
        return
    last = max(i for i, k in enumerate(kinds) if k == "held")
    assert [c["name"] for c in plan.kept] == [
        c["name"] for c, k in zip(cols[:last], kinds[:last], strict=True) if k == "plain"
    ]
