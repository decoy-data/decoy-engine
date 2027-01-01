"""A linked job with a filter, a formatted date on every route, a table without a source, and
the ways a run changes a table's row count. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine._execution_error import ExecutionError
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.pipeline.post_scan import PostScanGate
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.native import _declared_casting_support as support
from tests.unit.declared_casting import test_date_shift_output_format as dates
from tests.unit.execution._transform_testkit import fk_config, fk_tables, single_table_config
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _failed
from tests.unit.execution.test_engine_transforms_routes import _run

CHECKED = {"integrity": True}


def _filtered(folder: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    parent, child = fk_tables()
    config = fk_config(
        folder, parent, child, child_transforms=[{"op": "filter", "expression": "qty > 3"}]
    )
    config["post_scan"] = dict(CHECKED)
    return config, {"parent": parent, "child": child}


def _unhashed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HashStrategyHandler, "run", lambda self, df, c, p, ctx: (df, []))


def test_a_linked_job_with_a_filter_publishes_in_memory(tmp_path: Path) -> None:
    config, sources = _filtered(tmp_path)

    result = _run(config, sources, execution_mode="sequential")

    report = result.quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]
    assert 0 < result.outputs["child"].num_rows < sources["child"].num_rows


def test_a_linked_job_with_a_filter_still_finds_an_unchanged_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _filtered(tmp_path)
    _unhashed(monkeypatch)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(config, sources, execution_mode="sequential")

    assert {"id", "cid", "parent_id"} <= _failed(blocked.value.report)


def test_a_linked_job_with_a_filter_into_a_sink_is_refused(tmp_path: Path) -> None:
    """The staged check reads the raw source, whose rows a filter moves."""
    config, sources = _filtered(tmp_path)
    sink = ParquetTransactionalSink(tmp_path / "out")

    with pytest.raises(ExecutionError) as refused:
        _run(config, sources, execution_mode="sequential", sink=sink)

    assert refused.value.code == "post_scan_integrity_transforms_unsupported"
    assert not list((tmp_path / "out").glob("*.parquet"))


OPS = {
    "filter": [{"op": "filter", "expression": "n >= 2"}],
    "sort": [{"op": "sort", "by": ["n"], "ascending": False}],
    "limit": [{"op": "limit", "n": 4}],
    "dedupe": [{"op": "dedupe", "columns": ["k"]}],
    "drop_column": [{"op": "drop_column", "columns": ["extra"]}],
}


@pytest.mark.parametrize("op", OPS)
def test_a_table_whose_rows_a_transform_changes_publishes(op: str, tmp_path: Path) -> None:
    table = pa.table(
        {
            "n": pa.array(list(range(12)), pa.int64()),
            "k": pa.array([f"k{i % 5}" for i in range(12)]),
            "extra": pa.array(["e"] * 12),
            "s": pa.array([f"secret{i}" for i in range(12)]),
        }
    )
    config = single_table_config(tmp_path, table, transforms=OPS[op])
    config["post_scan"] = dict(CHECKED)

    result = _run(config, {"t": table})

    report = result.quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]


def _date_routes(folder: Path, route: str) -> Any:
    one = {"full_frame": {}, "collected": {"auto_chunk_threshold_rows": 10}}
    if route in one:
        return support.one_table(folder, False, **one[route])
    return dates._linked(folder, False, **dates._LINKED[route])


def _checked(monkeypatch: pytest.MonkeyPatch, write: dict[str, Any]) -> None:
    # The jobs are built in two modules; both get the output check and the date column written.
    for module in (dates, support):
        real_config, real_column = module.config, module.date_column
        monkeypatch.setattr(
            module,
            "config",
            lambda *a, _real=real_config, **k: {**_real(*a, **k), "post_scan": dict(CHECKED)},
        )
        monkeypatch.setattr(
            module, "date_column", lambda *, _real=real_column, **k: _real(write, **k)
        )


DATE_ROUTES = ("full_frame", "collected", "sequential", "small_budget")
WRITES = {"another-format": support.WRITE, "as-parsed": {**support.WRITE, "format": "%d/%m/%Y"}}


@pytest.mark.parametrize("write", WRITES)
@pytest.mark.parametrize("route", DATE_ROUTES)
def test_an_unchanged_formatted_date_blocks(
    route: str, write: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _checked(monkeypatch, WRITES[write])
    monkeypatch.setattr(DateShiftStrategyHandler, "run", lambda self, df, c, p, ctx: (df, []))

    with dates.without_companion(), pytest.raises(PostScanBlockedError) as blocked:
        _date_routes(tmp_path, route)

    assert "seen" in _failed(blocked.value.report)


@pytest.mark.parametrize("write", WRITES)
@pytest.mark.parametrize("route", DATE_ROUTES)
def test_a_shifted_formatted_date_publishes(
    route: str, write: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _checked(monkeypatch, WRITES[write])

    result = _date_routes(tmp_path, route)

    assert not result.quality_metrics["post_scan_integrity"]["verdict"]["blocking"]


def test_a_masked_table_without_a_source_blocks() -> None:
    out = pa.table({"s": ["aa", "bb"]})
    config = {
        "post_scan": dict(CHECKED),
        "tables": [{"name": n, "columns": [{"name": "s", "strategy": "hash"}]} for n in ("t", "u")],
    }
    source = {"t": pa.table({"s": ["a", "b"]})}
    gate = PostScanGate(config, sources=source)

    with pytest.raises(PostScanBlockedError):
        gate.run_resident({"t": out, "u": out}, source, {"t": "mask", "u": "mask"})

    assert gate.report is not None
    assert gate.report["pass_failed_with"] == "post_scan_table_without_a_source"
