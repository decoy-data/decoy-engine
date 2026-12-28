"""GEO-KEEP G2: a column's provider binding is judged with the registry of the run.

A lone column on `composite_name_email` is no output of that composite under the default
registry, so it would keep its source value. A foreign-key child takes its value from the FK
dispatch before the composite handler runs, so the refusal comes from the bindings of the plan
that is executed: no work list is built for a refused plan, on `run_pipeline` or on a plan
handed straight to an adapter. The same name rebound to a scalar backend is an ordinary scalar
column, `truncate keep: head` included, and it changes no neighbouring column.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, compile_plan, reasons, select_execution_adapter
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan import _compile
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.profile import profile_source
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import (
    build_namespace_registry,
    build_relationship_graph,
    check_orphan_fk_policy_completeness,
)
from tests._refusal_text import assert_summary_only
from tests.acceptance._f06_support import run, validate

ROUTES = ("full_frame", "sequential", "out_of_core")


def _files(tmp_path: Path, tables: dict[str, pa.Table]) -> tuple[dict[str, Any], dict[str, Any]]:
    sources, targets = {}, {}
    for name, table in tables.items():
        path = str(tmp_path / f"{name}.parquet")
        pq.write_table(table, path)
        sources[name] = {"type": "file", "format": "parquet", "path": path}
        targets[name] = {"type": "file", "format": "parquet", "path": path + ".out"}
    return sources, targets


def _fk_config(
    tmp_path: Path,
    keys: tuple[str, ...],
    lone: dict[str, Any] | None = None,
    extra: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], dict[str, Any]]:
    """`child.p0` is `lone` (a lone `composite_name_email` column by default) and the first part
    of an FK of `keys`; `extra` adds child columns.

    The second child row is an orphan, kept by `preserve`."""
    parent = pa.table({f"id{i}": pa.array(["1", "2"]) for i in range(len(keys))})
    child = pa.table(
        {
            "cid": pa.array(["a", "b"]),
            **{f"p{i}": pa.array(["1", "SECRET"]) for i in range(len(keys))},
            **{c["name"]: pa.array(["SECRET-x", "SECRET-y"]) for c in extra},
        }
    )
    tables = {"parent": parent, "child": child}
    sources, targets = _files(tmp_path, tables)
    lone = lone or {"name": "p0", "strategy": "faker", "provider": "composite_name_email"}
    rest = [{"name": f"p{i}", "strategy": "hash", "namespace": "ns"} for i in range(1, len(keys))]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": [
            {
                "name": "parent",
                "columns": [
                    {"name": f"id{i}", "strategy": "hash", "namespace": "ns"}
                    for i in range(len(keys))
                ],
            },
            {"name": "child", "columns": [{"name": "cid"}, lone, *rest, *extra]},
        ],
        "targets": targets,
        "relationships": [
            {
                "parent": {"table": "parent", "columns": [f"id{i}" for i in range(len(keys))]},
                "children": [{"table": "child", "columns": [f"p{i}" for i in range(len(keys))]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
        "namespaces": {},
    }
    for table in cfg["tables"]:
        for column in table["columns"]:
            column.setdefault("strategy", "passthrough")
    return cfg, tables


@pytest.mark.parametrize("keys", [("k",), ("k", "j")], ids=["single", "multi"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_lone_composite_fk_child_is_refused_before_any_output(
    tmp_path: Path, route: str, keys: tuple[str, ...]
) -> None:
    cfg, tables = _fk_config(tmp_path, keys)
    with pytest.raises(ExecutionError) as info:
        run(cfg, tables, execution_mode=route, auto_chunk=False)
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
    assert not [t for t in cfg["targets"].values() if Path(t["path"]).exists()]


def _custom(name: str, bundle: Any, coherent: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "faker",
        "provider": "composite_custom",
        "provider_config": {"bundle": bundle},
        **({"coherent_with": coherent} if coherent else {}),
    }


# Both members carry a bundle that writes only `a`, so the FK child `p0` would keep its source.
_A_ONLY = [{"column": "a", "provider": "person_first_name"}]


@pytest.mark.parametrize("route", ROUTES)
def test_a_group_member_its_bundle_does_not_write_is_refused(tmp_path: Path, route: str) -> None:
    cfg, tables = _fk_config(
        tmp_path,
        ("k",),
        lone=_custom("p0", _A_ONLY, ["a"]),
        extra=(_custom("a", _A_ONLY, ["p0"]),),
    )
    with pytest.raises(ExecutionError) as info:
        run(cfg, tables, execution_mode=route, auto_chunk=False)
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
    assert not [t for t in cfg["targets"].values() if Path(t["path"]).exists()]


@pytest.mark.parametrize("bundle", [[{}], "not-a-list"], ids=["no-column", "not-a-list"])
@pytest.mark.parametrize("keys", [("k",), ("k", "j")], ids=["single", "multi"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_lone_fk_child_whose_bundle_cannot_be_named_is_refused(
    tmp_path: Path, route: str, keys: tuple[str, ...], bundle: Any
) -> None:
    cfg, tables = _fk_config(tmp_path, keys, lone=_custom("p0", bundle))
    with pytest.raises(ExecutionError) as info:
        run(cfg, tables, execution_mode=route, auto_chunk=False)
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
    assert not [t for t in cfg["targets"].values() if Path(t["path"]).exists()]


_LONE = {
    "name-email": None,
    "no-column": _custom("p0", [{}]),
}


def _compiled(cfg: dict[str, Any], tables: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """The public plan path: `compile_plan`, then what an adapter needs to run the plan."""
    config = validate(cfg)
    profile = profile_source(config, supplied_sources=tables)
    with pytest.MonkeyPatch.context() as patch:
        # Compile refuses these children for their rule, so the adapter's own check needs it off.
        patch.setattr(_compile, "check_relationship_child_rules", lambda config: None)
        plan = compile_plan(config, profile, decoy_engine_version="g2-test", sources=NO_SOURCES)
    namespaces = build_namespace_registry(config, profile)
    graph = build_relationship_graph(
        profile.relationships,
        namespace_registry=namespaces,
        orphan_policy_lookup=check_orphan_fk_policy_completeness(config, profile.relationships),
    )
    wiring = {
        "registry": get_default_registry(),
        "relationship_graph": graph,
        "namespace_registry": namespaces,
    }
    return plan, wiring


@pytest.mark.parametrize("lone", list(_LONE))
@pytest.mark.parametrize("keys", [("k",), ("k", "j")], ids=["single", "multi"])
def test_a_compiled_plan_handed_to_the_adapter_is_refused(
    tmp_path: Path, keys: tuple[str, ...], lone: str
) -> None:
    """`compile_plan` holds no run registry, so the adapter judges the plan it is given."""
    cfg, tables = _fk_config(tmp_path, keys, lone=_LONE[lone])
    plan, wiring = _compiled(cfg, tables)
    with pytest.raises(ExecutionError) as info:
        select_execution_adapter().run(plan, tables, **wiring)
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)


@pytest.mark.parametrize("keys", [("k",), ("k", "j")], ids=["single", "multi"])
def test_the_sequential_adapter_judges_the_plan_not_the_config_it_is_given(
    tmp_path: Path, keys: tuple[str, ...]
) -> None:
    """A config that does not describe the plan cannot admit it, and no table reaches the sink."""
    cfg, tables = _fk_config(tmp_path, keys)
    plan, wiring = _compiled(cfg, tables)
    written: list[str] = []
    with pytest.raises(ExecutionError) as info:
        select_execution_adapter().run_sequential(
            plan,
            lambda name: tables[name],
            config={},
            sink=lambda name, _table: written.append(name),
            **wiring,
        )
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
    assert written == []


@pytest.mark.parametrize("lone", list(_LONE))
def test_validation_refuses_the_binding_as_a_plan_error(tmp_path: Path, lone: str) -> None:
    cfg, _tables = _fk_config(tmp_path, ("k",), lone=_LONE[lone])
    with pytest.raises(PlanCompileError) as info:
        run_config_only_checks(validate(cfg))
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)


def _scalar_rebound_registry() -> Any:
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_name_email"}
    )
    return base.override("composite_name_email", base.get_adapter("person_first_name"), caps)


def test_a_rebound_scalar_truncate_keeps_its_head(tmp_path: Path) -> None:
    """Under a registry that binds `composite_name_email` to a scalar backend, `keep: head` is
    the truncate setting, not a composite keep list."""
    table = pa.table({"s": pa.array(["abcdef", "uvwxyz"])})
    sources, targets = _files(tmp_path, {"t": table})
    column = {
        "name": "s",
        "strategy": "truncate",
        "provider": "composite_name_email",
        "provider_config": {"length": 2, "keep": "head"},
    }
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": [{"name": "t", "columns": [column]}],
        "targets": targets,
        "relationships": [],
        "namespaces": {},
    }
    result = run(cfg, {"t": table}, registry=_scalar_rebound_registry(), auto_chunk=False)
    assert result.outputs["t"].column("s").to_pylist() == ["ab", "uv"]


class _OwnOptions:
    """A caller's adapter with options of its own, over a scalar backend."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def generate_batch(self, provider: str, *, spec: Any, count: int) -> Any:
        plain = dataclasses.replace(spec, extra={})
        return self._inner.generate_batch("person_first_name", spec=plain, count=count)


def _address_rebound_registry() -> Any:
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_address"}
    )
    adapter = _OwnOptions(base.get_adapter("person_first_name"))
    return base.override("composite_address", adapter, caps)


def test_a_rebound_scalar_leaves_its_neighbour_an_ordinary_passthrough(tmp_path: Path) -> None:
    """Under a registry that binds `composite_address` to a scalar backend, a `keep` list on a
    scalar column is no address keep, so the `state` column beside it is delivered with the type
    of any other passthrough column."""
    table = pa.table(
        {
            "note": pa.array(["abc", "xyz"], pa.large_string()),
            "state": pa.array(["TX", "CA"], pa.large_string()),
            "other": pa.array(["TX", "CA"], pa.large_string()),
        }
    )
    sources, targets = _files(tmp_path, {"t": table})
    columns = [
        {
            "name": "note",
            "strategy": "faker",
            "provider": "composite_address",
            "provider_config": {"keep": ["state"]},
        },
        {"name": "state", "strategy": "passthrough"},
        {"name": "other", "strategy": "passthrough"},
    ]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": [{"name": "t", "columns": columns}],
        "targets": targets,
        "relationships": [],
        "namespaces": {},
    }
    # The pandas route assembles the output, which is where a kept role keeps its source type.
    result = run(
        cfg,
        {"t": table},
        registry=_address_rebound_registry(),
        auto_chunk=False,
        tuning=RunTuning(unified_slice=False),
    )
    out = result.outputs["t"]
    assert out.column("state").to_pylist() == ["TX", "CA"]
    assert out.schema.field("state").type == out.schema.field("other").type == pa.string()
