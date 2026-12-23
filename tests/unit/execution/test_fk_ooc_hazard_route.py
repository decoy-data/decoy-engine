"""FK-OOC-HAZARD-ROUTE: a multi-parent FK job whose parents mask to different key types.

Out-of-core cannot merge such parents into one key relation, so it rejects the job at run
time with `out_of_core_fk_key_dtype_unsupported`, after the parent tables are written. The
router must therefore never pick it for a hazard job, whatever the size estimate says, and
the physical-plan explanation must say the same. A forced `out_of_core` run refuses before
anything is published.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _pipeline_routing_signals as signals
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.physical import capture_physical_plan_inputs
from decoy_engine.execution.physical._compiler import select_driver
from decoy_engine.execution.physical._types import DriverId
from decoy_engine.profile._readers import LazySource
from tests.unit.execution import _auto_chunk_support as support

_VERSION = "fk-ooc-hazard-route"
_HAZARD = "out_of_core_fk_key_dtype_hazard"
_CODE = "out_of_core_fk_key_dtype_unsupported"
_TABLES = {
    "P1": pa.table({"k": pa.array([1, 2, 3], pa.int64())}),
    "P2": pa.table({"k": pa.array([2.0, 3.0, 4.0], pa.float64())}),
    "X": pa.table({"ref": pa.array([1, 2, 3, 4], pa.int64())}),
}
_PASS = {"strategy": "passthrough"}


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, LazySource]]:
    paths = {n: support.write_source(t, tmp_path / f"{n}.parquet") for n, t in _TABLES.items()}
    cfg = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {
                n: {"type": "file", "format": "parquet", "path": p} for n, p in paths.items()
            },
            "tables": [
                {"name": "P1", "columns": [{"name": "k", **_PASS}]},
                {"name": "P2", "columns": [{"name": "k", **_PASS}]},
                {"name": "X", "columns": [{"name": "ref", **_PASS}]},
            ],
            "relationships": [
                {
                    "parent": {"table": parent, "columns": ["k"]},
                    "children": [{"table": "X", "columns": ["ref"]}],
                    "orphan_policy": "preserve",
                    "namespace": "ns_x",
                }
                for parent in ("P1", "P2")
            ],
            "targets": {
                n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in _TABLES
            },
        }
    ).model_dump()
    return cfg, {n: LazySource(Path(p)) for n, p in paths.items()}


# (case id, fits estimate, byte-estimate routing on, out-of-core threshold rows)
_CASES = [
    pytest.param(True, True, 5_000_000, id="a_fits"),
    pytest.param(False, True, 5_000_000, id="b_no_fit"),
    pytest.param(None, True, 5_000_000, id="c_unpriceable"),
    pytest.param(None, False, 1, id="d_row_threshold"),
]


def _force_estimate(monkeypatch: pytest.MonkeyPatch, fits: bool | None) -> None:
    monkeypatch.setattr(signals, "admission_signals", lambda *a, **k: (fits, None, False, None))


@pytest.mark.parametrize(("fits", "byte_routing", "threshold"), _CASES)
def test_auto_hazard_job_runs_sequential_with_child_keys_equal_to_parent_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fits: bool | None,
    byte_routing: bool,
    threshold: int,
) -> None:
    cfg, sources = _job(tmp_path)
    _force_estimate(monkeypatch, fits)
    sink = ParquetTransactionalSink(tmp_path / "out")
    result = run_pipeline(
        cfg,
        sources=sources,
        sink=sink,
        engine_version=_VERSION,
        tuning=RunTuning(byte_estimate_routing=byte_routing),
        out_of_core_threshold_rows=threshold,
    )
    assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
    out = tmp_path / "out"
    parents = {
        v
        for name in ("P1", "P2")
        for v in pq.read_table(out / f"{name}.parquet").column("k").to_pylist()
    }
    child = pq.read_table(out / "X.parquet").column("ref").to_pylist()
    assert child and {float(v) for v in child} <= {float(v) for v in parents}


@pytest.mark.parametrize(("fits", "byte_routing", "threshold"), _CASES)
def test_explanation_reports_the_hazard_and_never_out_of_core_ready(
    tmp_path: Path, fits: bool | None, byte_routing: bool, threshold: int
) -> None:
    cfg, sources = _job(tmp_path)
    inputs = capture_physical_plan_inputs(cfg, sources, engine_version=_VERSION)
    assert inputs.out_of_core_facts.fk_ooc_dtype_hazard is True
    facts = dataclasses.replace(
        inputs.out_of_core_facts,
        full_frame_fits_estimate=fits,
        probe_recovers_full_frame=None,
        largest_table_rows=10,
    )
    inputs = dataclasses.replace(
        inputs,
        out_of_core_facts=facts,
        use_byte_estimate_routing=byte_routing,
        out_of_core_threshold_rows=threshold,
    )
    selection = select_driver(inputs)
    assert selection.driver is DriverId.SEQUENTIAL
    ooc = [a for a in selection.rejected_alternatives if a.driver is DriverId.OUT_OF_CORE]
    assert [a.reason for a in ooc] == [_HAZARD]


def test_forced_out_of_core_refuses_and_publishes_nothing(tmp_path: Path) -> None:
    cfg, sources = _job(tmp_path)
    target = tmp_path / "out"
    sink = ParquetTransactionalSink(target)
    with pytest.raises(ExecutionError) as exc:
        run_pipeline(
            cfg,
            sources=sources,
            sink=sink,
            engine_version=_VERSION,
            execution_mode="out_of_core",
        )
    assert str(exc.value.code) == _CODE
    assert not target.exists() or list(target.rglob("*.parquet")) == []


@pytest.mark.parametrize(
    ("fits", "byte_routing"),
    [pytest.param(True, True, id="fits"), pytest.param(None, False, id="byte_routing_off")],
)
def test_vault_job_explanation_names_the_hazard_not_the_fit_or_the_vault(
    tmp_path: Path, fits: bool | None, byte_routing: bool
) -> None:
    cfg, sources = _job(tmp_path)
    inputs = capture_physical_plan_inputs(cfg, sources, engine_version=_VERSION)
    facts = dataclasses.replace(
        inputs.out_of_core_facts,
        full_frame_fits_estimate=fits,
        probe_recovers_full_frame=None,
        largest_table_rows=10,
    )
    inputs = dataclasses.replace(
        inputs,
        out_of_core_facts=facts,
        use_byte_estimate_routing=byte_routing,
        vault_writer_present=True,
    )
    selection = select_driver(inputs)
    ooc = [a for a in selection.rejected_alternatives if a.driver is DriverId.OUT_OF_CORE]
    assert [a.reason for a in ooc] == [_HAZARD]
