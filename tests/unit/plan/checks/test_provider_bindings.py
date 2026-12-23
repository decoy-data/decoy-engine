"""The provider bindings: one resolver decides composite, group, writes, kept roles and refusal."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.plan import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan._serialize import _table_seed_from_dict, _table_seed_to_dict
from decoy_engine.plan.column_access import plan_bindings, resolve_provider_bindings
from decoy_engine.providers_v2 import get_default_registry
from tests._refusal_text import assert_summary_only

REG = get_default_registry()
CODE = reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING
CSZ = "composite_city_state_zip"


def _rebound(name: str) -> Any:
    caps = REG.get_capabilities("person_first_name").model_copy(update={"provider": name})
    return REG.override(name, REG.get_adapter("person_first_name"), caps)


def _bind(columns: list[dict[str, Any]], registry: Any = REG) -> Any:
    return resolve_provider_bindings([("t", columns)], registry)


def _address(keep: Any, state: str = "passthrough", provider: str = CSZ) -> list[dict[str, Any]]:
    config = {} if keep is None else {"keep": keep}
    return [
        {"name": "city", "strategy": "faker", "provider": provider, "provider_config": config,
         "coherent_with": ["zip"]},
        {"name": "zip", "strategy": "faker", "provider": provider, "provider_config": config,
         "coherent_with": ["city"]},
        {"name": "state", "strategy": state},
        {"name": "note", "strategy": "passthrough"},
    ]  # fmt: skip


def test_a_composite_group_keeps_its_declared_passthrough_role() -> None:
    bound = _bind(_address(["state"]))
    assert bound.kept_roles("t", "city") == ("state",)
    assert bound.of("t", "city").group == ("city", "zip")
    assert bound.of("t", "city").writes == frozenset({"city", "zip"})
    assert not bound.refused


@pytest.mark.parametrize(
    ("columns", "registry"),
    [
        (_address(["state"]), _rebound(CSZ)),  # the name is bound to a scalar backend
        (_address(["state"], provider="person_first_name"), REG),  # not a composite provider
        (_address(["note"]), REG),  # a role it cannot keep
        (_address(["state"], state="faker"), REG),  # the kept column is not passthrough
        (_address(["state"])[:2], REG),  # no such column
        (_address(None), REG),
    ],
)
def test_anything_else_keeps_nothing(columns: list[dict[str, Any]], registry: Any) -> None:
    assert _bind(columns, registry).kept_roles("t", "city") == ()


def test_an_unknown_column_keeps_nothing_and_is_no_composite() -> None:
    bound = _bind(_address(["state"]))
    assert bound.kept_roles("t", "absent") == ()
    assert not bound.is_composite("t", "absent")
    assert bound.is_composite("t", "zip")
    assert not bound.is_composite("t", "state")


def _custom(name: str, bundle: Any, coherent: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "faker",
        "provider": "composite_custom",
        "provider_config": {"bundle": bundle},
        "coherent_with": coherent or [],
    }


_A = {"column": "a", "provider": "person_first_name"}
_P = {"column": "p", "provider": "person_last_name"}


@pytest.mark.parametrize(
    "columns",
    [
        [{"name": "p", "strategy": "faker", "provider": "composite_name_email"}],  # no output
        [_custom("p", [{}])],  # an item with no column: the writes cannot be named
        [_custom("p", "not-a-list")],
        [_custom("p", [])],
        [_custom("p", [_A], ["a"]), _custom("a", [_A], ["p"])],  # a member no bundle writes
        # `a` is declared first, so the group runs from its bundle, which leaves `p` unwritten.
        [_custom("a", [_A], ["p"]), _custom("p", [_A, _P], ["a"])],
    ],
)
def test_a_composite_column_its_group_does_not_write_is_refused(
    columns: list[dict[str, Any]],
) -> None:
    bound = _bind(columns)
    assert bound.of("t", "p").refused
    with pytest.raises(ExecutionError) as run:
        bound.runnable()
    assert_summary_only(run.value, CODE)
    with pytest.raises(PlanCompileError) as check:
        bound.checked()
    assert_summary_only(check.value, CODE)


@pytest.mark.parametrize(
    "columns",
    [
        [{"name": "first_name", "strategy": "faker", "provider": "composite_name_email"}],
        [_custom("p", [_A, _P], ["a"]), _custom("a", [_A, _P], ["p"])],
        [_custom("p", [_P], ["k"]), {"name": "k", "strategy": "hash"}],  # a key-only member
    ],
)
def test_a_composite_column_its_group_writes_is_admitted(columns: list[dict[str, Any]]) -> None:
    bound = _bind(columns)
    assert bound.runnable() is bound
    assert bound.checked() is bound


def test_the_same_declaration_is_a_scalar_under_a_rebinding_registry() -> None:
    lone = [{"name": "p", "strategy": "faker", "provider": "composite_name_email"}]
    bound = _bind(lone, _rebound("composite_name_email"))
    assert not bound.refused
    assert bound.of("t", "p").group == ("p",)


def _seed(provider: str, **fields: Any) -> ColumnSeed:
    return ColumnSeed(
        namespace=None,
        strategy="faker",
        provider=provider,
        backend_type="composite",
        backend_version="1",
        cardinality_mode="reuse",
        **fields,
    )


def _plan(seeds: TableSeed) -> Any:
    return SimpleNamespace(
        seed_envelope=SeedEnvelope(job_seed=b"\x01" * 8, per_table=(("t", seeds),))
    )


def test_a_plan_judges_the_columns_a_composite_fk_collapsed() -> None:
    member = TableSeed(per_group_member=(("p", _seed("composite_name_email")),))
    assert plan_bindings(_plan(member), REG).refused
    assert not plan_bindings(_plan(member), _rebound("composite_name_email")).refused
    assert not plan_bindings(_plan(TableSeed()), REG).refused


def test_a_plan_group_runs_from_its_first_dispatched_seed() -> None:
    """A collapsed member never heads a group that has a dispatched member."""
    bundle = (("bundle", [_A]),)
    seeds = TableSeed(
        per_column=(
            ("a", _seed("composite_custom", provider_config=bundle, coherent_with=("p",))),
        ),
        per_group_member=(
            ("p", _seed("composite_custom", provider_config=bundle, coherent_with=("a",))),
        ),
    )
    bound = plan_bindings(_plan(seeds), REG)
    assert bound.of("t", "p").head == "a"
    assert bound.of("t", "p").refused and not bound.of("t", "a").refused


def test_the_collapsed_declarations_round_trip_through_the_plan_form() -> None:
    member = _seed("composite_custom", provider_config=(("bundle", [dict(_A)]),))
    seeds = TableSeed(per_group_member=(("p", member),))
    assert "per_group_member" not in _table_seed_to_dict(TableSeed())
    assert _table_seed_from_dict(_table_seed_to_dict(seeds)) == seeds
