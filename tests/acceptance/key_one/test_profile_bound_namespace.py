"""KEY-ONE E3: an omitted namespace is a default, so a saved profile binding outranks it.

A value-keyed faker that writes no namespace gets its kind scope in the validated dump.
A relationship a saved profile binds to a namespace must still reach that column, and only a
namespace the operator wrote can conflict with it.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import PlanCompileError, compile_plan
from decoy_engine.profile import ColumnProfile, Profile, Relationship, TableProfile
from decoy_engine.relationships import (
    NamespaceBinding,
    NamespaceRegistry,
    build_namespace_registry,
    seed_namespace,
)
from tests.acceptance.key_one._helpers import one_table_config

# The kind scope of the `uuid` provider with no locale, pool size or build config written.
KIND_UUID = "kind/uuid/default/10000/default"
# What KEY-ONE E3 stamped into the same column: a dump saved before S1b still holds this text.
E3_STAMP = "customers.id"


def _col(name: str) -> ColumnProfile:
    return ColumnProfile(
        name=name,
        dtype="object",
        row_count=10,
        null_count=0,
        distinct_count=10,
        sampled=False,
        is_candidate_key_sampled=False,
        declared_pk=False,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )


def _profile(namespace: str = "customer_key") -> Profile:
    return Profile(
        schema_version=1,
        tables=(
            TableProfile(name="customers", row_count=10, columns=(_col("id"),)),
            TableProfile(name="orders", row_count=10, columns=(_col("customer_id"), _col("sku"))),
        ),
        relationships=(
            Relationship(
                parent_table="customers",
                parent_columns=("id",),
                child_table="orders",
                child_columns=("customer_id",),
                namespace=namespace,
            ),
        ),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def _dump(
    tmp_path: Path,
    *,
    id_extra: dict[str, Any] | None = None,
    rel_namespace: str | None = None,
) -> dict[str, Any]:
    id_column = {"name": "id", "strategy": "faker", "provider": "uuid", **(id_extra or {})}
    raw = one_table_config([id_column], tmp_path, table="customers")
    raw["sources"]["orders"] = {
        "type": "file",
        "format": "csv",
        "has_header": True,
        "path": str(tmp_path / "orders.csv"),
    }
    raw["targets"]["orders"] = {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}
    raw["tables"].append(
        {
            "name": "orders",
            "columns": [
                {"name": "customer_id", "strategy": "passthrough"},
                {"name": "sku", "strategy": "passthrough"},
            ],
        }
    )
    raw["relationships"] = [
        {
            "parent": {"table": "customers", "columns": ["id"]},
            "children": [{"table": "orders", "columns": ["customer_id"]}],
            "orphan_policy": "fail",
            **({} if rel_namespace is None else {"namespace": rel_namespace}),
        }
    ]
    return PipelineConfig.model_validate(raw).model_dump()


def test_profile_binding_reaches_a_column_that_omitted_its_namespace(tmp_path: Path) -> None:
    dump = _dump(tmp_path)
    plan = compile_plan(dump, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert plan is not None
    registry = build_namespace_registry(dump, _profile())
    assert registry.for_column("customers", ("id",)) == "customer_key"
    assert registry.for_column("orders", ("customer_id",)) == "customer_key"


def test_a_written_namespace_that_differs_from_the_profile_still_conflicts(tmp_path: Path) -> None:
    dump = _dump(tmp_path, id_extra={"namespace": "other_key"})
    with pytest.raises(PlanCompileError) as info:
        compile_plan(dump, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert info.value.code == "namespace_ambiguity"


def test_a_column_no_profile_binds_keeps_the_kind_default(tmp_path: Path) -> None:
    dump = _dump(tmp_path)
    unbound = Profile(
        schema_version=1,
        tables=_profile().tables,
        relationships=(),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )
    assert dump["tables"][0]["columns"][0]["namespace"] == KIND_UUID
    registry = build_namespace_registry(dump, unbound)
    assert registry.for_column("customers", ("id",)) == KIND_UUID


def _seed(dump: dict[str, Any], profile: Profile, table: str, column: str) -> Any:
    plan = compile_plan(dump, profile, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    per_table = dict(plan.seed_envelope.per_table)
    return dict(per_table[table].per_column)[column]


def _unbound_profile() -> Profile:
    return Profile(
        schema_version=1,
        tables=_profile().tables,
        relationships=(),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def test_profile_bound_seed_equals_the_written_namespace_seed(tmp_path: Path) -> None:
    """C2-1: the column seed takes the profile name, so it equals the same config with the
    namespace written, and both differ from the unbound run."""
    omitted = _seed(_dump(tmp_path), _profile(), "customers", "id")
    written = _seed(
        _dump(tmp_path, id_extra={"namespace": "customer_key"}), _profile(), "customers", "id"
    )
    unbound = _seed(_dump(tmp_path), _unbound_profile(), "customers", "id")
    assert omitted.namespace == "customer_key"
    assert omitted == written
    assert unbound.namespace == KIND_UUID != omitted.namespace


@pytest.mark.parametrize("rel_namespace", ["customers.id", "foo"])
def test_config_relationship_namespace_against_the_profile_is_ambiguous(
    tmp_path: Path, rel_namespace: str
) -> None:
    """C2-2: a config relationship namespace that differs from the profile's raises, even when
    its text equals the column's own scope."""
    dump = _dump(tmp_path, rel_namespace=rel_namespace)
    with pytest.raises(PlanCompileError) as info:
        compile_plan(dump, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert info.value.code == "namespace_ambiguity"


def test_unbound_default_is_the_kind_scope_in_dump_registry_and_seed(tmp_path: Path) -> None:
    dump = _dump(tmp_path)
    assert dump["tables"][0]["columns"][0]["namespace"] == KIND_UUID
    registry = build_namespace_registry(dump, _unbound_profile())
    assert registry.for_column("customers", ("id",)) == KIND_UUID
    assert _seed(dump, _unbound_profile(), "customers", "id").namespace == KIND_UUID


def test_config_relationship_agreeing_with_the_profile_seeds_both_ends(tmp_path: Path) -> None:
    dump = _dump(tmp_path, rel_namespace="customer_key")
    assert _seed(dump, _profile(), "customers", "id").namespace == "customer_key"
    registry = build_namespace_registry(dump, _profile())
    assert registry.for_column("orders", ("customer_id",)) == "customer_key"


@pytest.mark.parametrize("default_text", [E3_STAMP, KIND_UUID], ids=["e3-stamp", "kind-scope"])
def test_a_hand_typed_own_scope_namespace_yields_to_the_profile(
    tmp_path: Path, default_text: str
) -> None:
    """Decision pin: both default spellings, the E3 `<table>.<column>` stamp a saved dump holds
    and the kind scope, are defaults whether stamped or typed, against the same saved profile."""
    dump = _dump(tmp_path, id_extra={"namespace": default_text})
    assert _seed(dump, _profile(), "customers", "id").namespace == "customer_key"
    registry = build_namespace_registry(dump, _profile())
    assert registry.for_column("customers", ("id",)) == "customer_key"


def test_an_unrelated_written_namespace_still_conflicts_with_the_profile(tmp_path: Path) -> None:
    dump = _dump(tmp_path, id_extra={"namespace": "customers.other"})
    with pytest.raises(PlanCompileError) as info:
        compile_plan(dump, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert info.value.code == "namespace_ambiguity"


def test_allow_collisions_only_faker_keeps_the_default_in_its_seed(tmp_path: Path) -> None:
    dump = _dump(tmp_path, id_extra={"deterministic": False, "allow_collisions": True})
    assert _seed(dump, _unbound_profile(), "customers", "id").namespace == KIND_UUID


_FIXTURES: dict[str, dict[str, Any]] = {
    "plain": {},
    "written": {"id_extra": {"namespace": "customer_key"}},
    "hand_typed": {"id_extra": {"namespace": KIND_UUID}},
    "hand_typed_e3": {"id_extra": {"namespace": E3_STAMP}},
    "relationship": {"rel_namespace": "customer_key"},
    "collisions": {"id_extra": {"deterministic": False, "allow_collisions": True}},
}


# The relationship fixture binds the namespace in both profiles, so its unbound case says
# nothing new and is left out rather than skipped.
_SEED_CASES = [
    (fixture, profile_name)
    for fixture in sorted(_FIXTURES)
    for profile_name in ("bound", "unbound")
    if not (fixture == "relationship" and profile_name == "unbound")
]


@pytest.mark.parametrize(("fixture", "profile_name"), _SEED_CASES)
def test_own_scope_faker_seed_follows_the_registry(
    tmp_path: Path, fixture: str, profile_name: str
) -> None:
    """Law: a faker column whose dump namespace is its own scope seeds from the registry, else
    from the default."""
    profile = _profile() if profile_name == "bound" else _unbound_profile()
    dump = _dump(tmp_path, **_FIXTURES[fixture])
    column = dump["tables"][0]["columns"][0]
    registry = build_namespace_registry(dump, profile)
    seed = _seed(dump, profile, "customers", "id")
    assert seed.namespace == (registry.for_column("customers", ("id",)) or column["namespace"])
    assert seed_namespace(registry, "customers", column) == seed.namespace


def test_seed_envelope_has_one_namespace_resolver() -> None:
    """Sentry: the seed envelope reads no written namespace itself."""
    import decoy_engine.plan._seed_envelope as module

    assert 'col_entry.get("namespace")' not in Path(module.__file__).read_text()


def _block(dump: dict[str, Any], name: str = "shared") -> dict[str, Any]:
    dump["namespaces"] = {name: {"declared_by": ["customers.id"]}}
    return dump


_POSITIONAL = {"deterministic": False, "namespace": "other"}
_COLLISIONS_ONLY = {"deterministic": False, "allow_collisions": True, "namespace": "other"}


@pytest.mark.parametrize(
    "id_extra",
    [_POSITIONAL, {"deterministic": False, "namespace": KIND_UUID}],
    ids=["written", "own-scope-text"],
)
def test_a_positional_faker_keeps_its_written_namespace(
    tmp_path: Path, id_extra: dict[str, Any]
) -> None:
    """A `deterministic: false` faker is not value-keyed, so its text is never a default."""
    dump = _dump(tmp_path, id_extra=id_extra)
    assert _seed(dump, _unbound_profile(), "customers", "id").namespace == id_extra["namespace"]


@pytest.mark.parametrize(
    "id_extra",
    [_POSITIONAL, {"deterministic": False, "namespace": KIND_UUID}, _COLLISIONS_ONLY],
    ids=["positional", "positional-own-scope-text", "allow-collisions-only"],
)
def test_a_block_binding_never_replaces_a_written_faker_namespace(
    tmp_path: Path, id_extra: dict[str, Any]
) -> None:
    dump = _block(_dump(tmp_path, id_extra=id_extra))
    with pytest.raises(PlanCompileError) as info:
        build_namespace_registry(dump, _unbound_profile())
    assert info.value.code == "namespace_ambiguity"


def test_an_empty_or_blank_namespace_name_is_refused(tmp_path: Path) -> None:
    for name in ("", "  "):
        dump = _block(_dump(tmp_path), name)
        with pytest.raises(PlanCompileError) as info:
            build_namespace_registry(dump, _unbound_profile())
        assert info.value.code == "namespace_missing"
        dump = _dump(tmp_path, rel_namespace=name)
        with pytest.raises(PlanCompileError) as info:
            build_namespace_registry(dump, _unbound_profile())
        assert info.value.code == "namespace_missing"


@pytest.mark.parametrize("name", ["", "  "])
@pytest.mark.parametrize("flags", [{}, {"deterministic": False}], ids=["value-keyed", "positional"])
def test_a_blank_namespace_written_on_a_column_is_refused(
    tmp_path: Path, name: str, flags: dict[str, Any]
) -> None:
    dump = _dump(tmp_path, id_extra={**flags, "namespace": name})
    with pytest.raises(PlanCompileError) as info:
        build_namespace_registry(dump, _unbound_profile())
    assert info.value.code == "namespace_missing"


def test_a_blank_namespace_on_a_relationship_with_no_columns_is_refused() -> None:
    """A direct caller may bind a relationship end with no columns; the refusal still fires."""
    config = {"relationships": [{"namespace": "", "parent": {"table": "t", "columns": []}}]}
    with pytest.raises(PlanCompileError) as info:
        build_namespace_registry(config, _unbound_profile())
    assert info.value.code == "namespace_missing"


def test_seed_namespace_separates_no_binding_from_a_returned_binding(tmp_path: Path) -> None:
    column = _dump(tmp_path)["tables"][0]["columns"][0]
    empty = NamespaceRegistry(bindings=())
    assert seed_namespace(empty, "customers", column) == KIND_UUID
    falsy = NamespaceRegistry(bindings=(NamespaceBinding("", (("customers", ("id",)),)),))
    assert seed_namespace(falsy, "customers", column) == ""
