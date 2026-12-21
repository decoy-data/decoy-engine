"""MASK-VALUE-KEYED S6: a nested column's namespace follows the same claim rules as faker.

A nested column that writes a namespace is a claim, so it is checked against a `namespaces:` or
relationship binding even when `deterministic` is omitted. A nested column that writes none still
reads the binding, so a bound scope reaches its children. A strategy outside the claim contract
(hash here) keeps the text it wrote.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.value_keyed import written_namespace_is_claim
from decoy_engine.plan import PlanCompileError, compile_plan
from decoy_engine.profile import Profile, Relationship, profile_source
from decoy_engine.relationships import build_namespace_registry, seed_namespace

_CHILD = {"target": "$.n", "strategy": "categorical", "strategy_config": {"categories": ["a", "b"]}}


def _nested(**extra: Any) -> dict[str, Any]:
    return {"name": "payload", "strategy": "nested", "provider_config": dict(_CHILD), **extra}


def _config(column: dict[str, Any], **top: Any) -> dict[str, Any]:
    return {"tables": [{"name": "orders", "columns": [column]}], **top}


def _profile(*relationships: Relationship) -> Profile:
    return Profile(
        schema_version=1,
        tables=(),
        relationships=tuple(relationships),
        profiled_at=datetime(2026, 12, 21, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def _binding(namespace: str = "shared") -> dict[str, Any]:
    return {"namespaces": {namespace: {"declared_by": ["orders.payload"]}}}


def _relationship(namespace: str = "shared") -> Relationship:
    return Relationship(
        parent_table="orders",
        parent_columns=("payload",),
        child_table="events",
        child_columns=("payload",),
        namespace=namespace,
    )


def _seed(config: dict[str, Any], profile: Profile | None = None) -> str | None:
    registry = build_namespace_registry(config, profile or _profile())
    return seed_namespace(registry, "orders", config["tables"][0]["columns"][0])


def test_the_claim_predicate_is_a_strategy_property() -> None:
    assert written_namespace_is_claim({"strategy": "nested"})
    assert written_namespace_is_claim({"strategy": "faker", "namespace": "x"})
    assert not written_namespace_is_claim({"strategy": "hash", "namespace": "x"})
    assert not written_namespace_is_claim({"strategy": "categorical"})


@pytest.mark.parametrize("source", ["block", "relationship"])
def test_binding_reaches_a_nested_column(source: str) -> None:
    """No written namespace: the bound scope is the registry answer and the seed's."""
    config = _config(_nested(), **(_binding() if source == "block" else {}))
    profile = _profile(_relationship()) if source == "relationship" else _profile()
    registry = build_namespace_registry(config, profile)
    assert registry.for_column("orders", ("payload",)) == "shared"
    assert _seed(config, profile) == "shared"


@pytest.mark.parametrize("source", ["block", "relationship"])
@pytest.mark.parametrize("deterministic", [None, True], ids=["omitted", "true"])
def test_conflicting_written_nested_namespace_raises_namespace_ambiguity(
    source: str, deterministic: bool | None
) -> None:
    column = _nested(namespace="payload")
    if deterministic is not None:
        column["deterministic"] = deterministic
    config = _config(column, **(_binding() if source == "block" else {}))
    profile = _profile(_relationship()) if source == "relationship" else _profile()
    with pytest.raises(PlanCompileError) as info:
        build_namespace_registry(config, profile)
    assert info.value.code == "namespace_ambiguity"


@pytest.mark.parametrize("source", ["block", "relationship"])
def test_matching_written_nested_namespace_compiles(source: str) -> None:
    config = _config(
        _nested(namespace="payload"), **(_binding("payload") if source == "block" else {})
    )
    profile = _profile(_relationship("payload")) if source == "relationship" else _profile()
    assert _seed(config, profile) == "payload"


def test_a_written_nested_namespace_with_no_binding_is_registered() -> None:
    config = _config(_nested(namespace="payload"))
    registry = build_namespace_registry(config, _profile())
    assert registry.for_column("orders", ("payload",)) == "payload"
    assert _seed(config) == "payload"


def test_a_hash_column_keeps_its_written_namespace_beside_a_block_binding() -> None:
    """The legacy rule: a strategy outside the claim contract is not checked against a binding."""
    column = {"name": "payload", "strategy": "hash", "namespace": "h"}
    config = _config(column, **_binding("other"))
    assert _seed(config) == "h"


def test_an_unwritten_unbound_nested_column_has_no_scope(tmp_path: Path) -> None:
    config = _config(_nested())
    registry = build_namespace_registry(config, _profile())
    assert registry.for_column("orders", ("payload",)) is None
    assert _seed(config) is None
    dump = _dump(_nested(), tmp_path)
    assert "namespace" not in _dump_column(dump) or _dump_column(dump)["namespace"] is None
    assert _compiled_namespace(dump, tmp_path) is None


def _dump(column: dict[str, Any], tmp_path: Path, **top: Any) -> dict[str, Any]:
    raw = {
        "version": 2,
        "global_settings": {},
        "sources": {
            "orders": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "orders.csv"),
            }
        },
        "tables": [{"name": "orders", "columns": [column]}],
        "targets": {"orders": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
        **top,
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _dump_column(dump: dict[str, Any]) -> dict[str, Any]:
    return dump["tables"][0]["columns"][0]


def _compiled_namespace(dump: dict[str, Any], tmp_path: Path) -> str | None:
    pacsv.write_csv(pa.table({"payload": ['{"n": "a"}']}), tmp_path / "orders.csv")
    plan = compile_plan(
        dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    [(_, table_seed)] = plan.seed_envelope.per_table
    return dict(table_seed.per_column)["payload"].namespace


def test_a_block_binding_reaches_the_compiled_nested_seed(tmp_path: Path) -> None:
    dump = _dump(_nested(), tmp_path, namespaces=_binding()["namespaces"])
    assert _compiled_namespace(dump, tmp_path) == "shared"


def test_a_written_nested_namespace_conflicting_with_a_block_fails_compile(tmp_path: Path) -> None:
    dump = _dump(_nested(namespace="payload"), tmp_path, namespaces=_binding()["namespaces"])
    with pytest.raises(PlanCompileError) as info:
        _compiled_namespace(dump, tmp_path)
    assert info.value.code == "namespace_ambiguity"
