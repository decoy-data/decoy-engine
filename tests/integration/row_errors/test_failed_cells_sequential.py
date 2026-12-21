"""E6b: the sequential route keeps the failed cell for its quarantine entry."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from tests._routing_overrides import override_routing
from tests.integration.row_errors._jobs import BIG, int_fk_config
from tests.integration.test_fk_sequential_row_error_leak import _sources


class TestSequentialFailedIntegerCell:
    @override_routing(byte_estimate=False)
    def test_covered_row_is_quarantined_with_its_exact_integer(self, tmp_path: Path) -> None:
        qpath = tmp_path / "quarantine.jsonl"
        config = int_fk_config(
            tmp_path,
            quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]},
        )
        sink = ParquetTransactionalSink(tmp_path / "out")
        result = run_pipeline(config, _sources(config), engine_version="0.1.0", sink=sink)
        assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
        out = pq.read_table(tmp_path / "out" / "parent.parquet")
        assert out.schema.field("code").type == pa.string()
        assert out.column("code").to_pylist() == ["102", None]
        [entry] = [json.loads(x) for x in qpath.read_text().splitlines()]
        assert entry["code"] == BIG and entry["_source_table"] == "parent"
        assert "9007199254740993" in qpath.read_text()

    @override_routing(byte_estimate=False)
    def test_uncovered_row_publishes_nothing(self, tmp_path: Path) -> None:
        config = int_fk_config(tmp_path, quarantine=None)
        target = tmp_path / "out2"
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(
                config,
                _sources(config),
                engine_version="0.1.0",
                sink=ParquetTransactionalSink(target),
            )
        [rec] = [r for r in exc.value.records if r.table == "parent"]
        assert (rec.column, rec.row_index, rec.trigger) == ("code", 1, "mask_error")
        assert not target.exists()
        assert "9007199254740993" not in str(exc.value)
