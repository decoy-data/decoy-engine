"""E6b: a node that copies a failed column sees the cell as missing, so the copy neither leaks the
raw value nor stops assembly. The retained original goes to quarantine under the failed column only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from tests._routing_overrides import override_routing
from tests.integration.row_errors._jobs import (
    BIG,
    BIG_DIGITS,
    int_corpus,
    int_fk_config,
    jsonl,
)
from tests.integration.test_fk_sequential_row_error_leak import _sources
from tests.integration.test_row_errors_e2e import _code_set_config, _write_source
from tests.native._chunked_date_shift_support import (
    FORCE,
    ds_col,
    make_config,
    passthrough,
    run_outcome,
    source,
    with_force,
)
from tests.native._chunked_entry_support import force_oracle, force_whole_oracle

_DERIVED = {"name": "c", "strategy": "derived", "provider_config": {"expression": "code"}}


def _copy_job(tmp_path: Path, *, covered: bool) -> tuple[dict[str, Any], dict[str, pa.Table], Path]:
    table = pa.table(
        {"code": pa.array([101, BIG, None], pa.int64()), "c": pa.array([0, 0, 0], pa.int64())}
    )
    qpath = tmp_path / "quarantine.jsonl"
    cfg = _code_set_config(
        _write_source(tmp_path, table),
        str(tmp_path / "t.out.parquet"),
        int_corpus(tmp_path),
        quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]}
        if covered
        else None,
    )
    cfg["tables"][0]["columns"].append(dict(_DERIVED))
    return cfg, {"t": table}, qpath


def test_full_frame_covered_row_keeps_the_exact_cell_only_under_the_failed_column(
    tmp_path: Path,
) -> None:
    cfg, sources, qpath = _copy_job(tmp_path, covered=True)
    result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    out = result.outputs["t"]
    assert out.column("code").to_pylist() == ["102", None]
    assert out.column("c").to_pylist() == ["102", None]
    [entry] = jsonl(qpath)
    assert entry["code"] == BIG and entry["c"] is None
    assert BIG_DIGITS not in str(out.to_pylist())


def test_full_frame_uncovered_row_raises_before_publication(tmp_path: Path) -> None:
    cfg, sources, qpath = _copy_job(tmp_path, covered=False)
    with pytest.raises(RowErrorsFailedError) as exc:
        run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert [(r.column, r.row_index) for r in exc.value.records] == [("code", 1)]
    assert not (tmp_path / "t.out.parquet").exists() and not qpath.exists()


@override_routing(byte_estimate=False)
def test_sequential_covered_row_keeps_the_exact_cell_only_under_the_failed_column(
    tmp_path: Path,
) -> None:
    import pyarrow.parquet as pq

    qpath = tmp_path / "quarantine.jsonl"
    config = int_fk_config(
        tmp_path,
        quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]},
        derived_copy=True,
    )
    sink = ParquetTransactionalSink(tmp_path / "out")
    run_pipeline(config, _sources(config), engine_version="0.1.0", sink=sink)
    out = pq.read_table(tmp_path / "out" / "parent.parquet")
    assert out.column("c").to_pylist() == ["102", None]
    [entry] = jsonl(qpath)
    assert entry["code"] == BIG and entry["c"] is None


# -- the chunked oracle route: the failing chunk reaches the caller's sink ---------------------
#
# `derived` is not chunk safe, so no later node of a chunked table copies a failed cell. The
# drain still decides what the sink receives: with the chunk step's own clear switched off, the
# failed cell is already null.

_SECRET = "PRIVATE-9071"


def test_the_oracle_chunk_sink_holds_a_null_failed_cell_without_the_chunk_clear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.execution.chunked import _oracle_step

    force_whole_oracle(monkeypatch)
    monkeypatch.setattr(_oracle_step, "clear_failed_cells", lambda table, _positions: table)
    chunk = with_force(source(["2020-01-02", _SECRET, "2020-03-04"]))
    outcome = run_outcome(make_config([ds_col(), passthrough("p"), force_oracle(FORCE)]), [chunk])
    assert isinstance(outcome.error, RowErrorsFailedError), outcome.error
    cells = [v for r in outcome.sink for t in r.outputs.values() for v in t.column("d").to_pylist()]
    assert cells[1] is None and _SECRET not in cells
