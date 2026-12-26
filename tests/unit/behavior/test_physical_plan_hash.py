"""BV-11: the physical `plan_hash` ignores an explicit default version.

The planner hashes the original config apart from `pipeline_config_hash`, and the result is the
`plan_hash` a run returns.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import parse_pipeline_config
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.physical import capture_physical_plan_inputs
from decoy_engine.execution.physical._compiler import compile_physical_plan
from tests.unit.behavior import _support as s


def _inputs(config: dict[str, Any], mode: str) -> Any:
    table = pa.table({"id": ["1", "2"], "ssn": ["111", "222"], "note": ["x", "y"]})
    return capture_physical_plan_inputs(
        config, {"t": table}, engine_version="bv", execution_mode=mode
    )


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
def test_bv11_the_returned_plan_hash_is_the_same_with_no_key_and_with_the_default(
    mode: str, tmp_path: Path
) -> None:
    config = s.mask_config(tmp_path)
    plain = _inputs(config, mode)
    keyed = _inputs(s.with_version(config, "1.0"), mode)
    assert plain.plan_hash() == keyed.plan_hash()
    assert compile_physical_plan(plain).plan_hash == compile_physical_plan(keyed).plan_hash
    assert plain.plan.pipeline_config_hash == keyed.plan.pipeline_config_hash


def test_bv11_a_unified_slice_run_reports_the_same_plan_hash(tmp_path: Path) -> None:
    table = pa.table({"c": pa.array(["a", "b"], type=pa.string())})
    pq.write_table(table, tmp_path / "t.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "tables": [{"name": "t", "columns": [{"name": "c", "strategy": "passthrough"}]}],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
        },
    }
    hashes = []
    for config in (raw, s.with_version(raw, "1.0")):
        dump = parse_pipeline_config(config).model_dump()
        result = run_pipeline(dump, {"t": table}, engine_version="bv")
        hashes.append(result.quality_metrics["unified_slice_activation"]["plan_hash"])
    assert hashes[0] == hashes[1]
