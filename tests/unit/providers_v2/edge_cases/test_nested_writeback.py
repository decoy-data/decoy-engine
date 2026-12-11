"""A nested faker rule on a date or datetime edge-case provider writes ISO text into the cell."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies.nested._leaves import written_leaf
from decoy_engine.providers_v2.edge_cases import EDGE_CASE_SPECS

SPECS = {spec.provider: spec for spec in EDGE_CASE_SPECS}


def _run(provider: str, tmp_path: Path) -> list[Any]:
    cells = [json.dumps({"v": f"real-{i}", "keep": i}) for i in range(40)]
    source = pa.table({"c": pa.array(cells, type=pa.string())})
    path = tmp_path / "t.parquet"
    pq.write_table(source, path)
    column = {
        "name": "c",
        "strategy": "nested",
        "namespace": "ns_nested",
        "provider_config": {
            "rules": [
                {
                    "target": "$.v",
                    "strategy": "faker",
                    "strategy_config": {"provider": provider},
                }
            ]
        },
    }
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
            "tables": [{"name": "t", "columns": [column]}],
            "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
        }
    ).model_dump()
    result = run_pipeline(config, sources={"t": source}, engine_version="edge-test")
    return [json.loads(cell) for cell in result.outputs["t"].column("c").to_pylist()]


@pytest.mark.parametrize("provider", ["edge_case_date", "edge_case_datetime"])
def test_a_nested_temporal_rule_writes_iso_text(provider: str, tmp_path: Path) -> None:
    cells = _run(provider, tmp_path)
    written = {cell["v"] for cell in cells}
    assert [cell["keep"] for cell in cells] == list(range(40))
    assert all(isinstance(v, str) for v in written)
    if provider == "edge_case_date":
        assert written <= {value.isoformat() for value in SPECS[provider].values}
    else:
        assert all(pd.Timestamp(v).tzinfo is not None for v in written)
        assert all(v.endswith("+00:00") for v in written)


def test_a_date_and_an_aware_datetime_are_written_as_iso_text() -> None:
    assert written_leaf(date(2000, 2, 29)) == ("2000-02-29", True)
    offset = timezone(timedelta(hours=5))
    assert written_leaf(datetime(2000, 2, 29, 5, 0, tzinfo=offset)) == (
        "2000-02-29T00:00:00+00:00",
        True,
    )
    assert written_leaf(pd.Timestamp("2000-02-29", tz="UTC"))[0] == "2000-02-29T00:00:00+00:00"
    assert written_leaf(pd.NaT) == (None, True)


@pytest.mark.parametrize(
    "value",
    [
        datetime(2000, 2, 29),
        Decimal("1.5"),
        time(1, 2),
        timedelta(days=1),
        b"x",
    ],
)
def test_a_value_json_cannot_hold_fails_the_row_instead_of_raising(value: Any) -> None:
    assert written_leaf(value) == (value, False)
