"""KEY-ONE E3: an omitted namespace is a default, so a saved profile binding outranks it.

A value-keyed faker that writes no namespace gets `<table>.<column>` in the validated dump.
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
from decoy_engine.relationships import build_namespace_registry
from tests.acceptance.key_one._helpers import one_table_config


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


def _dump(tmp_path: Path, *, id_extra: dict[str, Any] | None = None) -> dict[str, Any]:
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


def test_a_column_no_profile_binds_keeps_the_table_column_default(tmp_path: Path) -> None:
    dump = _dump(tmp_path)
    unbound = Profile(
        schema_version=1,
        tables=_profile().tables,
        relationships=(),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )
    assert dump["tables"][0]["columns"][0]["namespace"] == "customers.id"
    registry = build_namespace_registry(dump, unbound)
    assert registry.for_column("customers", ("id",)) == "customers.id"
