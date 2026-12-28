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
from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution.out_of_core import run_fk_out_of_core
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.relationships import build_namespace_registry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mixed_keys.test_refusals import CODE, IDS, _job
from tests.acceptance.when_types._job import Sink

TEXT = [str(i) for i in IDS]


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
