"""AT-16: link by kind. Two columns of one provider with no namespace share a fake for a value.

The plan's two-table cells run here on two columns of one table: the namespace rule reads the
column's provider and pool fields, not its table, so the column pair exercises the same resolver.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.relationships import build_namespace_registry
from tests.acceptance.mask_value_keyed._cases import CASES, Case, Target
from tests.acceptance.mask_value_keyed._delivery import Peer, run_case
from tests.acceptance.mask_value_keyed._expect import expect

KEYS = [f"Zq{i:04d}k" for i in range(6)]


def _pair(**rule_b: Any) -> tuple[Case, Any]:
    base = CASES["R"]

    def build(_tmp: Path) -> list[dict[str, Any]]:
        rule = {"strategy": "faker", "provider": "person_first_name"}
        return [{"name": "v", **rule}, {"name": "w", **rule, **rule_b}]

    two = replace(
        base,
        id="R-pair",
        build=build,
        source=lambda keys: {"v": pa.array(list(keys)), "w": pa.array(list(keys))},
        targets=(Target("v"), Target("w")),
    )
    return two, None


def _same(delivered: Any) -> bool:
    return delivered.values(Target("v")) == delivered.values(Target("w"))


def test_at16a_two_columns_of_one_kind_agree(request: pytest.FixtureRequest, tmp_path: Path):
    case, _ = _pair()
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    expect(request, "AT-16a", "R")
    assert _same(delivered)


def test_at16c_a_written_namespace_does_not_link(tmp_path: Path):
    case, _ = _pair(namespace="elsewhere")
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    assert not _same(delivered)


@pytest.mark.parametrize("change", [{"pool_size": 500}, {"provider_config": {"locale": "en_GB"}}])
def test_at16e_different_pool_settings_do_not_link(change: dict[str, Any], tmp_path: Path):
    case, _ = _pair(**change)
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    assert not _same(delivered)


# --- AT-16h: whole composite groups across two tables ----------------------------------------------

_ROLES = ("person_first_name", "person_last_name")


def _group_columns(names: tuple[str, str], **extra: Any) -> list[dict[str, Any]]:
    """A two-slot `composite_custom` group; slot 0 is `names[0]`, slot 1 is `names[1]`."""
    bundle = [{"column": n, "provider": p} for n, p in zip(names, _ROLES, strict=True)]
    return [
        {
            "name": n,
            "strategy": "faker",
            "provider": "composite_custom",
            "provider_config": {"bundle": bundle},
            "coherent_with": [m for m in names if m != n],
            **extra,
        }
        for n in names
    ]


def _tuples(names: tuple[str, str], order: tuple[int, ...]) -> pa.Table:
    """Rows of the same four source tuples under `names`, in `order`."""
    firsts = [f"Zq{i:04d}k" for i in range(4)]
    seconds = [f"Yq{i:04d}k" for i in range(4)]
    return pa.table(
        {
            "rid": pa.array([f"r{i:03d}" for i in range(len(order))]),
            names[0]: pa.array([firsts[i] for i in order]),
            names[1]: pa.array([seconds[i] for i in order]),
        }
    )


def _custom_case(names: tuple[str, str]) -> Case:
    return Case(
        id="CP-custom",
        family="CP",
        build=lambda _tmp: _group_columns(names),
        source=lambda keys: {},
        targets=tuple(Target(n) for n in names),
        allowed=lambda _t, v: isinstance(v, str) and v.isalpha(),
        key_column=names[0],
    )


T1, T2 = ("a", "b"), ("y", "x")  # sorted, the groups are (a, b) and (x, y): the order flips


def _by_tuple(rows: dict[str, dict[str, Any]], table: pa.Table, names: tuple[str, str]) -> dict:
    out = {}
    for i, rid in enumerate(table.column("rid").to_pylist()):
        out[(table.column(names[0])[i].as_py(), table.column(names[1])[i].as_py())] = (
            rows[rid][names[0]],
            rows[rid][names[1]],
        )
    return out


def _job(
    tmp_path: Path,
    *,
    t2_extra: dict[str, Any] | None = None,
    extra_config: dict[str, Any] | None = None,
    t1_extra: dict[str, Any] | None = None,
) -> Any:
    case = _custom_case(T1)
    source = _tuples(T1, (0, 1, 2, 3))
    other = _tuples(T2, (3, 1, 0, 2, 1))
    peer = Peer(
        "members", _group_columns(T2, **(t2_extra or {})), other, tuple(Target(n) for n in T2)
    )

    def mutate(columns: list[dict[str, Any]]) -> None:
        for col in columns:
            if col["name"] in T1:
                col.update(t1_extra or {})

    out = run_case(
        case,
        "whole",
        tmp_path,
        table=source,
        peer=peer,
        extra_config=extra_config,
        mutate=mutate,
        table_name="orders",
    )
    return out, source, other


def _scopes(extra_config: dict[str, Any] | None, **t2_extra: Any) -> tuple[Any, Any]:
    raw = {
        "version": 2,
        "global_settings": {},
        "tables": [
            {"name": "orders", "columns": _group_columns(T1)},
            {"name": "members", "columns": _group_columns(T2, **t2_extra)},
        ],
        **(extra_config or {}),
    }
    registry = build_namespace_registry(raw, SimpleNamespace(relationships=()))
    return registry.for_column("orders", ("a", "b")), registry.for_column("members", ("x", "y"))


def _agree(delivered: Any, source: pa.Table, other: pa.Table) -> bool:
    one = _by_tuple(delivered.rows, source, T1)
    two = _by_tuple(delivered.peer_rows, other, T2)
    return all(one[k] == two[k] for k in one)


def test_at16h_the_kind_default_links_two_tables_whatever_their_column_names(tmp_path: Path):
    first, second = _scopes(None)
    assert first == second and first is not None and first.startswith("kind/composite_custom/")
    assert "orders" not in first and "members" not in first
    delivered, source, other = _job(tmp_path)
    assert _agree(delivered, source, other)


def test_at16h_a_declared_whole_tuple_binding_links_them_and_beats_the_default(tmp_path: Path):
    block = {"namespaces": {"shared": {"declared_by": ["orders.b__a", "members.x__y"]}}}
    assert _scopes(block) == ("shared", "shared")
    delivered, source, other = _job(tmp_path, extra_config=block)
    assert _agree(delivered, source, other)
    default, _, _ = _job(tmp_path / "d")
    # The binding names a different scope than the default, so the bundles differ.
    assert _by_tuple(delivered.rows, source, T1) != _by_tuple(default.rows, source, T1)


def test_at16h_a_written_opt_out_does_not_link(tmp_path: Path):
    first, second = _scopes(None, namespace="elsewhere")
    assert first != second and second == "elsewhere"
    delivered, source, other = _job(tmp_path, t2_extra={"namespace": "elsewhere"})
    assert not _agree(delivered, source, other)


def test_at16h_a_relationship_binding_of_the_group_masks_the_parent_and_the_child_follows(
    tmp_path: Path,
):
    relationship = {
        "relationships": [
            {
                "parent": {"table": "orders", "columns": ["b", "a"]},
                "children": [{"table": "members", "columns": ["x", "y"]}],
                "orphan_policy": "preserve",
                "namespace": "rel_ns",
            }
        ]
    }
    assert _scopes(relationship) == ("rel_ns", "rel_ns")
    delivered, source, other = _job(tmp_path, extra_config=relationship)
    assert _agree(delivered, source, other)


@pytest.mark.parametrize("order", ["x__y", "y__x"])
def test_at16h_an_explicit_conflict_raises_namespace_ambiguity(order: str):
    block = {"namespaces": {"shared": {"declared_by": [f"members.{order}"]}}}
    with pytest.raises(PlanCompileError) as exc:
        _scopes(block, namespace="elsewhere")
    assert exc.value.code == "namespace_ambiguity"
