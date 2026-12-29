"""The runners that take a compiled plan judge the key types of the tables they are given.

A plan is compiled for tables whose keys match; the runner then gets another parent table.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError
from decoy_engine.execution import (
    PandasExecutionAdapter,
    _pipeline_generate_mask,
    _pipeline_mixed_route,
)
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import run_fk_out_of_core
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.plan.checks._relationship_keys import refuse_unmatchable_keys
from decoy_engine.relationships import build_namespace_registry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mixed_keys.test_refusals import CODE, IDS, _job, _run, _with_computed_parent
from tests.acceptance.when_types._job import Sink

TEXT = [str(i) for i in IDS]


def _edge(folder: Path) -> Any:
    config = _job(folder, "csv", "csv")
    tables = {
        "customers": pa.table({"cust_id": TEXT, "who": list("abc")}),
        "orders": pa.table({"cust_id": TEXT, "item": list("xyz")}),
    }
    inputs = capture_physical_plan_inputs(config, tables, engine_version="e")
    return inputs, tables


@pytest.mark.parametrize("missing", ["customers", "orders"])
def test_a_runner_that_leaves_out_a_table_of_an_edge_is_an_error(
    missing: str, tmp_path: Path
) -> None:
    """Only a type that is unknown passes. A table with no schema is a fault of the runner."""
    inputs, tables = _edge(tmp_path)
    schemas = {name: table.schema for name, table in tables.items() if name != missing}
    with pytest.raises(AssertionError, match="no schema for a table of a relationship"):
        refuse_unmatchable_keys(inputs.graph.edges, schemas)


@pytest.mark.parametrize(
    ("module", "route"),
    [(_pipeline_generate_mask, "full_frame"), (_pipeline_mixed_route, "chunked")],
)
def test_the_pipeline_does_not_go_on_without_a_schema(
    module: Any, route: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _with_computed_parent(tmp_path, "parquet")
    asked = module.edge_schemas

    def without_child(*args: Any, **kwargs: Any) -> dict[str, pa.Schema]:
        return {n: s for n, s in asked(*args, **kwargs).items() if n != "orders"}

    monkeypatch.setattr(module, "edge_schemas", without_child)
    sink = Sink()
    with pytest.raises(AssertionError, match="no schema for a table of a relationship"):
        _run(config, route, sink=sink)
    assert sink.written == []


def test_the_out_of_core_runner_asks_for_every_table_of_an_edge(tmp_path: Path) -> None:
    inputs, tables = _edge(tmp_path)
    with pytest.raises(ExecutionError) as caught:
        _out_of_core(inputs, {"orders": tables["orders"]}, Sink())
    assert caught.value.code == "out_of_core_source_missing"


def _resident(inputs: Any, tables: dict[str, pa.Table], _sink: Sink) -> Any:
    return PandasExecutionAdapter().run(
        inputs.plan,
        tables,
        registry=inputs.registry,
        relationship_graph=inputs.graph,
        namespace_registry=build_namespace_registry(inputs.config, inputs.profile),
        key_provider=THROWAWAY_KEY_PROVIDER,
    )


def _out_of_core(inputs: Any, tables: dict[str, pa.Table], sink: Sink) -> Any:
    return run_fk_out_of_core(
        inputs.plan,
        tables,
        registry=inputs.registry,
        relationship_graph=inputs.graph,
        key_provider=THROWAWAY_KEY_PROVIDER,
        config=inputs.config,
        sink=sink,
    )


def _sequential(inputs: Any, tables: dict[str, pa.Table], _sink: Sink) -> Any:
    return PandasExecutionAdapter().run_sequential(
        inputs.plan,
        tables.__getitem__,
        config=inputs.config,
        registry=inputs.registry,
        relationship_graph=inputs.graph,
        namespace_registry=build_namespace_registry(inputs.config, inputs.profile),
        key_provider=THROWAWAY_KEY_PROVIDER,
    )


RUNNERS: dict[str, Callable[..., Any]] = {
    "resident": _resident,
    "out_of_core": _out_of_core,
    "sequential": _sequential,
}


@pytest.mark.parametrize("policy", ["warn", "preserve"])
@pytest.mark.parametrize("runner", RUNNERS)
def test_a_runner_refuses_tables_whose_keys_never_match(
    runner: str, policy: str, tmp_path: Path
) -> None:
    config = _job(tmp_path, "csv", "csv", policy=policy)
    child = pa.table({"cust_id": TEXT, "item": list("xyz")})
    good = {"customers": pa.table({"cust_id": TEXT, "who": list("abc")}), "orders": child}
    inputs = capture_physical_plan_inputs(config, good, engine_version="e")
    RUNNERS[runner](inputs, good, Sink())
    bad = {**good, "customers": pa.table({"cust_id": IDS, "who": list("abc")})}
    sink = Sink()
    with pytest.raises(PlanCompileError) as caught:
        RUNNERS[runner](inputs, bad, sink)
    assert caught.value.code == CODE
    assert "Hand the column over as text" in str(caught.value)
    assert sink.written == []
