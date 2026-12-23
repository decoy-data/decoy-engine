"""engine-v2 S8 slice 2: composite namespace auto-binding + row-8 wiring check.

build_namespace_registry only reads `profile.relationships`, so a duck-typed
SimpleNamespace stands in for Profile here.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from decoy_engine.generation.composite import composite_wiring_consistent
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.column_access import config_declarations, resolve_provider_bindings
from decoy_engine.profile._types import Relationship
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import build_namespace_registry

_NE_GROUP = tuple(sorted(("first_name", "last_name", "email")))
_CSZ_GROUP = tuple(sorted(("city", "state", "zip")))


def _bindings(config: dict[str, Any], registry: Any = None) -> Any:
    registry = get_default_registry() if registry is None else registry
    return resolve_provider_bindings(config_declarations(config), registry)


def _profile(*relationships: Relationship) -> Any:
    return SimpleNamespace(relationships=tuple(relationships))


def _name_email_config(namespace: str | None = None) -> dict[str, Any]:
    cols: list[dict[str, Any]] = [
        {
            "name": "first_name",
            "provider": "composite_name_email",
            "coherent_with": ["last_name", "email"],
        },
        {
            "name": "last_name",
            "provider": "composite_name_email",
            "coherent_with": ["first_name", "email"],
        },
        {
            "name": "email",
            "provider": "composite_name_email",
            "coherent_with": ["first_name", "last_name"],
        },
    ]
    if namespace is not None:
        cols[0]["namespace"] = namespace
    return {"tables": [{"name": "people", "columns": cols}]}


class TestCompositeNamespaceAutoBinding:
    def test_whole_tuple_binds(self) -> None:
        reg = build_namespace_registry(_name_email_config(), _profile())
        assert reg.for_column("people", _NE_GROUP) is not None

    def test_per_column_lookup_returns_none(self) -> None:
        reg = build_namespace_registry(_name_email_config(), _profile())
        assert reg.for_column("people", ("first_name",)) is None

    def test_explicit_namespace_honored(self) -> None:
        reg = build_namespace_registry(_name_email_config(namespace="people_ns"), _profile())
        assert reg.for_column("people", _NE_GROUP) == "people_ns"

    def test_two_composites_independent_namespaces(self) -> None:
        config = {
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "first_name",
                            "provider": "composite_name_email",
                            "coherent_with": ["last_name", "email"],
                        },
                        {
                            "name": "last_name",
                            "provider": "composite_name_email",
                            "coherent_with": ["first_name", "email"],
                        },
                        {
                            "name": "email",
                            "provider": "composite_name_email",
                            "coherent_with": ["first_name", "last_name"],
                        },
                        {
                            "name": "city",
                            "provider": "composite_city_state_zip",
                            "coherent_with": ["state", "zip"],
                        },
                        {
                            "name": "state",
                            "provider": "composite_city_state_zip",
                            "coherent_with": ["city", "zip"],
                        },
                        {
                            "name": "zip",
                            "provider": "composite_city_state_zip",
                            "coherent_with": ["city", "state"],
                        },
                    ],
                }
            ]
        }
        reg = build_namespace_registry(config, _profile())
        ne = reg.for_column("t", _NE_GROUP)
        csz = reg.for_column("t", _CSZ_GROUP)
        assert ne is not None and csz is not None and ne != csz

    def test_no_regression_fk_and_explicit_namespaces(self) -> None:
        config = {
            "namespaces": {"explicit_ns": {"declared_by": ["people.plain_col"]}},
            "tables": _name_email_config()["tables"],
        }
        rel = Relationship(
            parent_table="t",
            parent_columns=("id",),
            child_table="c",
            child_columns=("tid",),
            namespace="fk_ns",
        )
        reg = build_namespace_registry(config, _profile(rel))
        assert reg.for_column("people", ("plain_col",)) == "explicit_ns"
        assert reg.for_column("t", ("id",)) == "fk_ns"
        assert reg.for_column("c", ("tid",)) == "fk_ns"
        # The composite still binds its whole tuple alongside the FK + explicit ones.
        assert reg.for_column("people", _NE_GROUP) is not None


class TestRow8CompositeWiring:
    def test_clean_config_passes(self) -> None:
        config = _name_email_config()
        reg = build_namespace_registry(config, _profile())
        composite_wiring_consistent(config, reg, _bindings(config))  # no raise

    def test_coherent_with_missing_column_raises(self) -> None:
        config = {
            "tables": [
                {
                    "name": "people",
                    "columns": [
                        {
                            "name": "first_name",
                            "provider": "composite_name_email",
                            "coherent_with": ["nonexistent"],
                        }
                    ],
                }
            ]
        }
        reg = build_namespace_registry(config, _profile())
        with pytest.raises(PlanCompileError) as exc:
            composite_wiring_consistent(config, reg, _bindings(config))
        assert exc.value.code == "composite_wiring_inconsistent"

    def test_mixed_provider_group_raises(self) -> None:
        config = {
            "tables": [
                {
                    "name": "people",
                    "columns": [
                        {
                            "name": "first_name",
                            "provider": "composite_name_email",
                            "coherent_with": ["last_name", "email"],
                        },
                        {
                            "name": "last_name",
                            "provider": "person_last_name",
                            "coherent_with": ["first_name", "email"],
                        },
                        {
                            "name": "email",
                            "provider": "composite_name_email",
                            "coherent_with": ["first_name", "last_name"],
                        },
                    ],
                }
            ]
        }
        reg = build_namespace_registry(config, _profile())
        with pytest.raises(PlanCompileError) as exc:
            composite_wiring_consistent(config, reg, _bindings(config))
        assert exc.value.code == "composite_wiring_inconsistent"

    def test_output_columns_mismatch_raises(self) -> None:
        config = {
            "tables": [
                {
                    "name": "people",
                    "columns": [
                        {
                            "name": "fname",
                            "provider": "composite_name_email",
                            "coherent_with": ["lname"],
                        },
                        {
                            "name": "lname",
                            "provider": "composite_name_email",
                            "coherent_with": ["fname"],
                        },
                    ],
                }
            ]
        }
        reg = build_namespace_registry(config, _profile())
        with pytest.raises(PlanCompileError) as exc:
            composite_wiring_consistent(config, reg, _bindings(config))
        assert exc.value.code == "composite_wiring_inconsistent"


def _custom_group(
    table: str, names: tuple[str, str], *, namespace: str | None = None
) -> dict[str, Any]:
    """A two-slot composite_custom table whose physical column names are `names`."""
    bundle = [
        {"column": names[0], "provider": "person_first_name"},
        {"column": names[1], "provider": "person_last_name"},
    ]
    cols = [
        {
            "name": n,
            "strategy": "faker",
            "provider": "composite_custom",
            "provider_config": {"bundle": bundle},
            "coherent_with": [m for m in names if m != n],
        }
        for n in names
    ]
    if namespace is not None:
        cols[0]["namespace"] = namespace
    return {"name": table, "columns": cols}


def _two_tables(**extra: Any) -> dict[str, Any]:
    # `a`/`b` sort one way and `y`/`x` the other, so the group keys differ in lexical order.
    return {
        "tables": [_custom_group("t1", ("a", "b")), _custom_group("t2", ("y", "x"))],
        **extra,
    }


class TestGroupNamespaceResolution:
    """MASK-VALUE-KEYED S3 (plan 4.2): a whole-tuple binding, else the contract's kind scope."""

    def test_an_unbound_group_takes_the_kind_scope_with_no_physical_name(self) -> None:
        reg = build_namespace_registry(_two_tables(), _profile())
        one = reg.for_column("t1", ("a", "b"))
        two = reg.for_column("t2", ("x", "y"))
        assert one == two
        assert one is not None and one.startswith("kind/composite_custom/default/10000/")
        assert not any(name in one for name in ("t1", "t2", "a__b"))

    def test_a_fixed_provider_group_takes_its_provider_scope(self) -> None:
        reg = build_namespace_registry(_name_email_config(), _profile())
        assert (
            reg.for_column("people", _NE_GROUP) == "kind/composite_name_email/default/10000/default"
        )

    def test_a_different_role_provider_gets_a_different_scope(self) -> None:
        config = _two_tables()
        for col in config["tables"][1]["columns"]:
            col["provider_config"]["bundle"][1]["provider"] = "person_email"
        reg = build_namespace_registry(config, _profile())
        assert reg.for_column("t1", ("a", "b")) != reg.for_column("t2", ("x", "y"))

    def test_a_declared_whole_tuple_binding_wins_over_the_default(self) -> None:
        # Written out of sorted order: the registry matches the group by its members.
        config = _two_tables(namespaces={"shared": {"declared_by": ["t1.b__a", "t2.y__x"]}})
        reg = build_namespace_registry(config, _profile())
        assert reg.for_column("t1", ("a", "b")) == "shared"
        assert reg.for_column("t2", ("x", "y")) == "shared"
        # The ordered binding the FK lookup uses stays under the order it was written in.
        assert reg.for_column("t1", ("b", "a")) == "shared"

    def test_a_relationship_binding_of_the_group_wins_over_the_default(self) -> None:
        config = _two_tables(
            relationships=[
                {
                    "parent": {"table": "t1", "columns": ["b", "a"]},
                    "children": [{"table": "t2", "columns": ["y", "x"]}],
                    "namespace": "rel_ns",
                }
            ]
        )
        reg = build_namespace_registry(config, _profile())
        assert reg.for_column("t1", ("a", "b")) == "rel_ns"
        assert reg.for_column("t2", ("x", "y")) == "rel_ns"

    def test_an_agreed_written_member_namespace_opts_out_of_the_default(self) -> None:
        config = _two_tables(namespaces={"mine": {"declared_by": ["t1.b__a"]}})
        config["tables"][0]["columns"][1]["namespace"] = "mine"
        reg = build_namespace_registry(config, _profile())
        assert reg.for_column("t1", ("a", "b")) == "mine"
        assert reg.for_column("t2", ("x", "y")).startswith("kind/")  # type: ignore[union-attr]

    @pytest.mark.parametrize("order", ["a__b", "b__a"])
    def test_a_written_namespace_that_conflicts_with_a_binding_is_ambiguous(
        self, order: str
    ) -> None:
        config = _two_tables(namespaces={"shared": {"declared_by": [f"t1.{order}"]}})
        config["tables"][0]["columns"][0]["namespace"] = "mine"
        with pytest.raises(PlanCompileError) as exc:
            build_namespace_registry(config, _profile())
        assert exc.value.code == "namespace_ambiguity"

    def test_two_members_that_write_different_names_are_ambiguous(self) -> None:
        config = _two_tables()
        config["tables"][0]["columns"][0]["namespace"] = "one"
        config["tables"][0]["columns"][1]["namespace"] = "two"
        with pytest.raises(PlanCompileError) as exc:
            build_namespace_registry(config, _profile())
        assert exc.value.code == "namespace_ambiguity"

    def test_a_member_only_a_peer_names_still_counts_its_written_namespace(self) -> None:
        config = _two_tables()
        config["tables"][0]["columns"][0]["namespace"] = "one"
        # `b` lists no peer itself; `a` names it. Its own claim must still conflict.
        config["tables"][0]["columns"][1].pop("coherent_with")
        config["tables"][0]["columns"][1]["namespace"] = "two"
        with pytest.raises(PlanCompileError) as exc:
            build_namespace_registry(config, _profile())
        assert exc.value.code == "namespace_ambiguity"

    def test_composite_bindings_keeps_its_shape(self) -> None:
        from decoy_engine.relationships import composite_bindings

        bound, members = composite_bindings(_two_tables())
        assert set(bound) == {("t1", ("a", "b")), ("t2", ("x", "y"))}
        assert members == {("t1", "a"), ("t1", "b"), ("t2", "x"), ("t2", "y")}


def test_a_lone_column_is_left_to_its_binding() -> None:
    """A lone column is no group, so the wiring check does not judge it. Its binding refuses it
    when its provider is a composite that does not write it, under the registry of the run."""
    config = {
        "tables": [
            {
                "name": "t",
                "columns": [{"name": "person_key", "provider": "composite_name_email"}],
            }
        ]
    }
    reg = build_namespace_registry(config, _profile())
    composite_wiring_consistent(config, reg, _bindings(config))
    assert _bindings(config).refused


def test_a_group_on_a_name_rebound_to_a_scalar_backend_is_no_composite_group() -> None:
    """The registry decides: under a rebinding, `coherent_with` names a provider that is not a
    composite, which the catalogue alone would have passed."""
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_name_email"}
    )
    rebound = base.override("composite_name_email", base.get_adapter("person_first_name"), caps)
    config = _name_email_config()
    reg = build_namespace_registry(config, _profile())
    with pytest.raises(PlanCompileError) as exc:
        composite_wiring_consistent(config, reg, _bindings(config, rebound))
    assert exc.value.code == "composite_wiring_inconsistent"
    assert exc.value.path == "tables.people.columns.first_name.provider"


def test_a_column_that_names_itself_in_coherent_with_is_refused() -> None:
    """A self-reference would hide the head from the group, so it is a wiring error."""
    config = _name_email_config()
    config["tables"][0]["columns"][0]["coherent_with"] = ["first_name", "last_name", "email"]
    reg = build_namespace_registry(config, _profile())
    with pytest.raises(PlanCompileError) as exc:
        composite_wiring_consistent(config, reg, _bindings(config))
    assert exc.value.code == "composite_wiring_inconsistent"
