"""A lazy table with a pending transform is not priced into the full-frame input sum.

Such a table is read, transformed and shrunk in turn, so its raw bytes never sit in memory with
the other tables'. Summing every footer would refuse a job whose real peak fits.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, reasons
from decoy_engine.execution import _pipeline_full_frame as full_frame
from decoy_engine.execution import out_of_core as ooc
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import lazy_spec, lower_bound_bytes
from decoy_engine.profile._readers import LazySource
from tests.unit.execution._transform_testkit import validated

pytestmark = pytest.mark.filterwarnings("ignore")

TABLES = ("a", "b", "c", "d")
ROWS = 2_000
UNVERIFIED = reasons.route.NONFK_FULL_FRAME_UNVERIFIED


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, LazySource]]:
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 11},
        "sources": {},
        "tables": [],
        "targets": {},
    }
    lazy: dict[str, LazySource] = {}
    for name in TABLES:
        path = tmp_path / f"{name}_in.parquet"
        pq.write_table(pa.table({"s": [f"{name}-value-{i}" for i in range(ROWS)]}), path)
        raw["sources"][name] = {"type": "file", "format": "parquet", "path": str(path)}
        raw["tables"].append(
            {
                "name": name,
                "columns": [{"name": "s", "strategy": "redact"}],
                "transforms": [{"op": "limit", "n": 1}],
            }
        )
        raw["targets"][name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp_path / f"{name}_out.parquet"),
        }
        lazy[name] = LazySource(path)
    return validated(raw), lazy


@pytest.mark.serial
def test_lazy_tables_with_a_limit_transform_run_below_the_raw_sum(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg, lazy = _job(tmp_path)
    facts = [src.footer_facts() for src in lazy.values()]
    raw_sum = lower_bound_bytes([lazy_spec(f.num_rows, f.schema) for f in facts])
    single = lower_bound_bytes([lazy_spec(facts[0].num_rows, facts[0].schema)])
    kill = raw_sum - 1
    assert kill > single
    monkeypatch.setattr(ooc, "detect_effective_memory_bytes", lambda: kill)
    monkeypatch.setattr(rf, "kill_ceiling", lambda: kill)
    monkeypatch.setattr(rf, "_static_estimate", lambda ctx, names: 1)
    decisions: list[Any] = []
    real = full_frame.run_full_frame_route

    def spy(ctx: Any, decision: Any, **kwargs: Any) -> Any:
        decisions.append(decision)
        return real(ctx, decision, **kwargs)

    monkeypatch.setattr(full_frame, "run_full_frame_route", spy)
    result = run_pipeline(
        cfg,
        lazy,
        engine_version="m3-test",
        tuning=RunTuning(resident_fallback=True, probe_routing=False),
        auto_chunk=False,
    )
    assert {name: result.outputs[name].num_rows for name in TABLES} == dict.fromkeys(TABLES, 1)
    fit = decisions[-1].resident_fit
    assert (fit.verdict, fit.code) == ("UNKNOWN", UNVERIFIED)
    assert fit.lower_bound_bytes == 0
