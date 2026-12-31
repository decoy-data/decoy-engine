"""Whole numbers and dates stream too, under `fail` and `null`: each cast keeps one Arrow type on
every chunk, and a late bad value publishes nothing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline, stream_precheck
from decoy_engine.execution._errors import DeclaredCastValueError
from decoy_engine.execution.pipeline._lazy_input import resident_fallback_tables
from decoy_engine.profile import build_lazy_source
from tests.unit.execution.run_stream import _support as rs

CHUNK = 7
INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
DATE: dict[str, Any] = {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}}
# A whole chunk of empty cells in the middle, and a sign and a large value beside them.
NUMBERS = [*("1", "-2", "900000000000") * 5, *("",) * 14, *("7", "8") * 5, "7"]
DATES = [*("2020-01-02", "1999-12-31") * 8, *("",) * 14, *("2024-02-29",) * 10]
BAD_AT = 30


def _config(folder: Path, numbers: list[str], dates: list[str], policy: str) -> dict[str, Any]:
    path = folder / "t.csv"
    rows = [f"{i},{n},{d}" for i, (n, d) in enumerate(zip(numbers, dates, strict=True))]
    path.write_text("\n".join(["id,n,d", *rows]) + "\n", encoding="utf-8")
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "n", "strategy": "passthrough", "error_policy": policy, **INTEGER},
        {"name": "d", "strategy": "passthrough", "error_policy": policy, **DATE},
    ]
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": str(path)}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _run(cfg: dict[str, Any], **knobs: Any) -> Any:
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(cfg).items()}
    return run_pipeline(cfg, sources, engine_version=rs.ENGINE_VERSION, **knobs)


def _resident(cfg: dict[str, Any]) -> Any:
    return _run(
        cfg, execution_mode="full_frame", auto_chunk=False, tuning=RunTuning(unified_slice=False)
    )


def _streamed(cfg: dict[str, Any], sink: Any) -> Any:
    return _run(cfg, sink=sink, execution_mode="stream", chunk_size_rows=CHUNK)


@pytest.mark.parametrize("policy", ["fail", "null"])
def test_numbers_and_dates_stream_the_same_types_values_and_counts(
    policy: str, tmp_path: Path
) -> None:
    numbers, dates = list(NUMBERS), list(DATES)
    if policy == "null":
        numbers[BAD_AT], dates[BAD_AT] = "x", "2020-13-40"
    cfg = _config(tmp_path, numbers, dates, policy)
    assert stream_precheck(cfg) is None
    sink, target = rs.real_sink(tmp_path)
    result = _streamed(cfg, sink)

    assert result.outputs == {}
    assert result.quality_metrics["auto_chunk"]["output"]["mode"] == "streamed"
    written = pq.read_table(target / "t.parquet")
    whole = _resident(cfg)
    expected = whole.outputs["t"]
    assert written.schema.types == expected.schema.types
    assert written.to_pydict() == expected.to_pydict()
    assert result.quality_metrics["declared_casting"] == whole.quality_metrics["declared_casting"]


@pytest.mark.parametrize("column", ["n", "d"])
def test_a_late_bad_value_publishes_nothing_and_counts_no_more_than_the_whole_run(
    column: str, tmp_path: Path
) -> None:
    numbers, dates = list(NUMBERS), list(DATES)
    (numbers if column == "n" else dates)[BAD_AT] = "x"
    cfg = _config(tmp_path, numbers, dates, "fail")
    sink, target = rs.real_sink(tmp_path)

    with pytest.raises(DeclaredCastValueError) as streamed:
        _streamed(cfg, sink)
    with pytest.raises(DeclaredCastValueError) as whole:
        _resident(cfg)

    assert not list(target.glob("*.parquet"))
    assert streamed.value.code == whole.value.code
    got, all_of_it = streamed.value.declared_casting_counts, whole.value.declared_casting_counts
    assert got["completeness"] == all_of_it["completeness"] == "partial_before_abort"
    assert got["total_failures"] == all_of_it["total_failures"] == 1
    assert got["total_substitutions"] <= all_of_it["total_substitutions"]


@pytest.mark.parametrize(
    ("declared", "read_whole"), [(INTEGER, frozenset()), ({"logical_type": "decimal"}, {"t"})]
)
def test_a_table_that_can_stream_is_not_read_whole_before_the_run(
    declared: dict[str, Any], read_whole: set[str], tmp_path: Path
) -> None:
    """The auto mode with a resident fallback keeps such a table lazy."""
    cfg = _config(tmp_path, NUMBERS, DATES, "fail")
    column = cfg["tables"][0]["columns"][1]
    column.update(declared)
    if declared["logical_type"] == "decimal":
        column["parse_format"] = {"id": "decimal/plain/v1", "precision": 20, "scale": 0}
        cfg = PipelineConfig.model_validate(cfg).model_dump()
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(cfg).items()}
    got = resident_fallback_tables(
        cfg,
        sources,
        engine_version=rs.ENGINE_VERSION,
        base_dir=None,
        instance_default_locale=None,
        fidelity_report=False,
        post_validation=False,
        vault_writer=None,
    )
    assert got.names == read_whole


def test_an_auto_run_with_a_sink_streams_a_declared_table(tmp_path: Path) -> None:
    """The mode the CLI uses: no execution mode is asked for."""
    cfg = _config(tmp_path, NUMBERS, DATES, "fail")
    sink, target = rs.real_sink(tmp_path)
    result = _run(cfg, sink=sink, chunk_size_rows=CHUNK, auto_chunk_threshold_rows=10)

    assert result.outputs == {}
    assert result.quality_metrics["auto_chunk"]["output"]["mode"] == "streamed"
    assert (
        pq.read_table(target / "t.parquet").to_pydict() == _resident(cfg).outputs["t"].to_pydict()
    )
