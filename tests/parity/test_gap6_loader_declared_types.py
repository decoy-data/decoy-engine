"""A `source_loader` that returns other types than `source_loader_schemas` declares is refused.

Routing trusts the declared schemas to clear the FK dtype hazard, so the loader wrapper has to
hold the loaded tables to them. Without that, boolean keys declared as int64 reach the
out-of-core join, which casts them to int64 and commits `[1, 0]` where the oracle keeps booleans.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import ParquetTransactionalSink
from tests.parity.test_gap6_prefer_bounded_fk import _GB, _key_job, _mode, _run


def _loader_run(config: dict, declared: dict, loaded: dict, target: Path):
    return _run(
        config,
        {},
        source_loader=loaded.__getitem__,
        source_loader_schemas={n: t.schema for n, t in declared.items()},
        sink=ParquetTransactionalSink(target),
        tuning=RunTuning(byte_estimate_routing=False),
        out_of_core_threshold_rows=1,
        out_of_core_budget_bytes=_GB,
    )


def test_loader_returning_undeclared_types_is_refused_and_publishes_nothing(
    tmp_path: Path,
) -> None:
    keys = pa.array([1, 0], type=pa.int64())
    config, declared = _key_job(tmp_path, keys, keys)
    loaded = {
        name: table.set_column(0, table.column_names[0], pa.array([True, False]))
        for name, table in declared.items()
    }
    target = tmp_path / "published"
    with pytest.raises(PipelineValidationError) as exc:
        _loader_run(config, declared, loaded, target)
    assert exc.value.code == "source_file.declared_column_missing"
    assert "True" not in str(exc.value)
    assert not (target / "child.parquet").exists()


def test_loader_returning_declared_types_still_runs_out_of_core(tmp_path: Path) -> None:
    keys = pa.array([1, 0], type=pa.int64())
    config, declared = _key_job(tmp_path, keys, keys)
    result = _loader_run(config, declared, dict(declared), tmp_path / "published")
    assert _mode(result)[0] == "out_of_core"
