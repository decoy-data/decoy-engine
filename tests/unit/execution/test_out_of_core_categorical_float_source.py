"""MASK-VALUE-KEYED S2 round cap: a float categorical source never reaches the out-of-core kernel.

The full-frame handler takes its missing mask from the column's own `isna()`, which counts a valid
Arrow-extension NaN as a value and an Arrow null as missing. The out-of-core kernel reads Arrow
validity and has no way to see the pandas rule, so the compat gate declines a floating source and
the job reroutes to a route that masks it. Both routes deliver `["X", null]`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import ConfigError
from decoy_engine.execution._pipeline import run_pipeline
from tests._routing_overrides import override_routing

_N = 20


def _config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    nan_then_null = pa.array([float("nan"), None] * (_N // 2), pa.float64())
    frame = pd.DataFrame(
        {
            "id": [f"p{i}" for i in range(_N)],
            "f": pd.Series(pd.arrays.ArrowExtensionArray(nan_then_null)),
        }
    )
    parent = pa.Table.from_pandas(frame, preserve_index=False)
    child = pa.table(
        {
            "cid": pa.array([f"c{i}" for i in range(_N)], pa.string()),
            "parent_id": pa.array([f"p{i}" for i in range(_N)], pa.string()),
        }
    )
    paths = {}
    for name, table in (("parent", parent), ("child", child)):
        paths[name] = str(tmp_path / f"{name}.parquet")
        pq.write_table(table, paths[name])
    config = {
        "version": 2,
        "global_settings": {"job_name": "mvk-s2-float-cat", "seed": 7},
        "sources": {n: {"type": "file", "path": p, "format": "parquet"} for n, p in paths.items()},
        "targets": {
            n: {"type": "file", "path": str(tmp_path / f"{n}.out.parquet"), "format": "parquet"}
            for n in paths
        },
        "tables": [
            {
                "name": "parent",
                "columns": [
                    {"name": "id", "strategy": "hash", "namespace": "ns"},
                    {
                        "name": "f",
                        "strategy": "categorical",
                        "namespace": "ns_f",
                        "deterministic": True,
                        "provider_config": {"categories": ["X"]},
                    },
                ],
            },
            {
                "name": "child",
                "columns": [
                    {"name": "cid", "strategy": "hash", "namespace": "cns"},
                    {"name": "parent_id", "strategy": "hash", "namespace": "ns"},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
    }
    return config, {"parent": parent, "child": child}


@override_routing(byte_estimate=False)
def test_an_arrow_extension_nan_gets_the_same_label_on_the_routed_job_as_on_full_frame(
    tmp_path: Path,
) -> None:
    config, sources = _config(tmp_path)
    full = run_pipeline(config, sources, engine_version="0.1.0", execution_mode="full_frame")
    # A lowered threshold makes the 20-row job large enough to take the out-of-core route when
    # the compat gate admits it.
    auto = run_pipeline(config, sources, engine_version="0.1.0", out_of_core_threshold_rows=10)

    expected = ["X", None] * (_N // 2)
    assert full.outputs["parent"].column("f").to_pylist() == expected
    assert auto.outputs["parent"].column("f").to_pylist() == expected
    # The decline sends the job to a route that masks it: not the out-of-core kernel.
    assert auto.quality_metrics["execution"]["execution_mode"] != "out_of_core"
    # Forcing the route names the recorded decline reason.
    with pytest.raises(ConfigError, match="out_of_core_strategy_unsupported"):
        run_pipeline(config, sources, engine_version="0.1.0", execution_mode="out_of_core")


def _compat(source_types: dict[tuple[str, str], pa.DataType] | None) -> Any:
    from decoy_engine.execution._runner import build_work_list, order_work
    from decoy_engine.execution.out_of_core._compat import check_out_of_core_compatibility
    from decoy_engine.providers_v2 import get_default_registry
    from tests.unit.execution import test_c1b_i_route_regression as base

    plan, graph = base._fk_job(base._cat_seed(deterministic=True))
    work = order_work(build_work_list(plan, get_default_registry()), graph)
    return check_out_of_core_compatibility(plan, work, graph, source_types=source_types)


@pytest.mark.parametrize("typ", [pa.float64(), pa.float32()], ids=["f64", "f32"])
def test_the_compat_gate_declines_a_floating_categorical_source_and_records_why(
    typ: pa.DataType,
) -> None:
    compat = _compat({("parent", "pay"): typ})
    assert not compat.accepted
    assert compat.primary_code == "out_of_core_strategy_unsupported"
    assert any("categorical" in r.message and "pay" in r.message for r in compat.rejections)


@pytest.mark.parametrize(
    "source_types",
    [
        {("parent", "pay"): pa.string(), ("child", "cpay"): pa.string()},
        {("parent", "pay"): pa.int64()},
        None,
    ],
    ids=["string", "integer", "no_schema"],
)
def test_the_compat_gate_admits_a_deterministic_categorical_that_is_not_floating(
    source_types: dict[tuple[str, str], pa.DataType] | None,
) -> None:
    assert _compat(source_types).accepted
