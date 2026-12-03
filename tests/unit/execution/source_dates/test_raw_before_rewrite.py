"""AT-M8 (a) and the (b) control: a date is judged on the raw input, before anything rewrites it.

(a) A `dedupe` transform turns `date64` ticks 0 and 1 into one pandas day and drops a row, so a
check after the transform never sees the 1 ms tick. The check runs on the resident table before
`apply_resident_table`. (b) On the chunked oracle the adapter sees a carried column only as an
all-null placeholder, so the raw chunk is judged in `oracle_chunk_step`, before the adapter runs.
The year 10000 case of (b) and (c) needs the cell domain and lands in S5a-2.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import decoy_engine.execution._transforms_prepare as transforms_prepare
from decoy_engine import run_mask_pipeline_chunked
from decoy_engine.declared_casting import (
    LocalProtectedQuarantineSink,
    ProtectedQuarantineRuntime,
)
from decoy_engine.execution import PandasExecutionAdapter, run_pipeline
from decoy_engine.io import SourceDateTypeUnsupportedError
from tests._declared_schema import declared_schema
from tests.acceptance._f06_support import INT64, PROTECTED_QUARANTINE, column
from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider
from tests.unit.execution.source_dates._support import TABLE, clean, config
from tests.unit.execution.source_dates.test_door2_reach import TIME_OF_DAY, Spy, f12


def test_a_dedupe_transform_does_not_hide_a_time_of_day(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = config()
    cfg["tables"][0]["transforms"] = [{"op": "dedupe", "columns": ["c"]}]
    applied = Spy(monkeypatch, transforms_prepare, "apply_resident_table")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        run_pipeline(
            cfg,
            {TABLE: f12()},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
        )
    assert str(caught.value) == TIME_OF_DAY
    assert applied.calls == 0


def test_loader_dedupe_checks_the_raw_date(tmp_path: Path) -> None:
    path = tmp_path / "profile.parquet"
    pq.write_table(clean(), path)
    cfg = config(path=str(path))
    cfg["tables"][0]["transforms"] = [{"op": "dedupe", "columns": ["c"]}]
    raw = f12()
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        run_pipeline(
            cfg,
            {},
            source_loader=lambda name: raw,
            source_loader_schemas={TABLE: raw.schema},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
        )
    assert str(caught.value) == TIME_OF_DAY


def test_sibling_quarantine_checks_the_raw_date(tmp_path: Path) -> None:
    cfg = config()
    cfg["tables"][0]["columns"].append(
        column("n", logical_type="integer", parse_format=INT64, error_policy="quarantine")
    )
    cfg["protected_quarantine"] = PROTECTED_QUARANTINE
    raw = f12().append_column("n", pa.array(["1", "bad"]))
    sink = LocalProtectedQuarantineSink(tmp_path / "quarantine", key_provider=key_provider())
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        run_pipeline(
            cfg,
            {TABLE: raw},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
            quarantine_runtime=ProtectedQuarantineRuntime(sink=sink, owner="o", run_id="r"),
        )
    assert str(caught.value) == TIME_OF_DAY


def test_the_transform_control_applies_the_transform(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = config()
    cfg["tables"][0]["transforms"] = [{"op": "dedupe", "columns": ["c"]}]
    applied = Spy(monkeypatch, transforms_prepare, "apply_resident_table")
    run_pipeline(
        cfg,
        {TABLE: clean()},
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
    )
    assert applied.calls == 1


def _oracle(chunks: list[Any]) -> list[Any]:
    cfg = config()
    return list(
        run_mask_pipeline_chunked(
            cfg,
            chunks,
            table=TABLE,
            source_schema=declared_schema(cfg, TABLE),
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )


def test_a_raw_chunk_is_judged_before_the_adapter_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_runs = Spy(monkeypatch, PandasExecutionAdapter, "run")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _oracle([f12(), clean()])
    assert str(caught.value) == TIME_OF_DAY
    assert adapter_runs.calls == 0


def test_the_adapter_spy_is_live_on_the_clean_control(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter_runs = Spy(monkeypatch, PandasExecutionAdapter, "run")
    assert _oracle([clean(), clean()])
    assert adapter_runs.calls >= 1
