"""§PANDAS-RANGE-ERROR: the full-frame pandas oracle converts every source
column to pandas up front. A value pandas cannot hold -- a date beyond year
9999, a sub-microsecond time64 -- used to crash there with an uncoded error
naming no column. `run_full_frame_route` now attributes it to its source column
and raises a coded `ExecutionError(code="full_frame_value_unrepresentable")`.

The attribution is error-path only: a run whose values all fit pandas is
byte-identical to before. The native (Rust) route keeps columns in Arrow and
never hits this limit, which is why the default path is unaffected.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine import RunTuning, run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.io import SourceDateUnrepresentableError

_EV = "full-frame-range-test"


def _cfg(tmp_path, columns: list[dict]) -> dict:
    # The config source path must exist; the real data is supplied in-memory via
    # `sources=` (these temporal values do not round-trip through CSV), so the
    # stub only needs the right column names.
    names = ",".join(c["name"] for c in columns)
    (tmp_path / "t.csv").write_text(names + "\n")
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {
                "t": {
                    "type": "file",
                    "format": "csv",
                    "has_header": True,
                    "path": str(tmp_path / "t.csv"),
                }
            },
            "tables": [{"name": "t", "columns": columns}],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
        }
    ).model_dump()


def _run(tmp_path, columns: list[dict], src: pa.Table):
    return run_pipeline(_cfg(tmp_path, columns), sources={"t": src}, engine_version=_EV)


# A masked sibling forces the oracle to run (a table with nothing to mask never
# converts to pandas).
_MASK_SIBLING = {"name": "name", "strategy": "hash", "namespace": "n"}


def _touched(name: str) -> dict:
    # An untouched column stays in Arrow (UF-S2) and is never converted to pandas, so only a
    # column a rule changes can hit the pandas limit.
    return {"name": name, "strategy": "nullify"}


def test_far_date_raises_coded_error_naming_the_column(tmp_path) -> None:
    # date32 at ~year 12921 (+4,000,000 days): valid in Arrow, outside years 1 to 9999. The source
    # check refuses it before pandas sees it, so the date code replaces the conversion code.
    src = pa.table({"d": pa.array([4_000_000, 4_000_001], pa.date32()), "name": ["alice", "bob"]})
    with pytest.raises(SourceDateUnrepresentableError) as exc:
        _run(tmp_path, [_touched("d"), _MASK_SIBLING], src)
    assert exc.value.code == "source_date_unrepresentable"
    assert (exc.value.table, exc.value.column, exc.value.count) == ("t", "d", 2)
    assert "'d'" in str(exc.value) and "'t'" in str(exc.value)


def test_sub_microsecond_time_raises_coded_error(tmp_path) -> None:
    # time64[ns] with a non-zero nanosecond part: pandas cannot represent it.
    src = pa.table({"tod": pa.array([1, 2], pa.time64("ns")), "name": ["alice", "bob"]})
    with pytest.raises(ExecutionError) as exc:
        _run(tmp_path, [_touched("tod"), _MASK_SIBLING], src)
    assert exc.value.code == "full_frame_value_unrepresentable"
    assert exc.value.column == "tod"  # the column rides on the field, not in the text


def test_holdable_values_run_unchanged(tmp_path) -> None:
    # A date well inside pandas' range plus a sub-microsecond-free time: no false
    # positive, the run completes and the passthrough values are preserved.
    src = pa.table(
        {
            "d": pa.array([20_000, 20_001], pa.date32()),  # ~year 2024
            "tod": pa.array([1_000, 2_000], pa.time64("us")),  # whole microseconds
            "name": ["alice", "bob"],
        }
    )
    out = _run(
        tmp_path,
        [
            {"name": "d", "strategy": "passthrough"},
            {"name": "tod", "strategy": "passthrough"},
            _MASK_SIBLING,
        ],
        src,
    ).outputs["t"]
    assert out.num_rows == 2
    # passthrough columns are byte-identical to the source
    assert out.column("d").to_pylist() == src.column("d").to_pylist()
    assert out.column("tod").to_pylist() == src.column("tod").to_pylist()


# ---------------------------------------------------------------------------------------------
# PREFLIGHT-ARROW-PROFILE AT-7: the coded error carries no exception chain. The pyarrow error
# quotes the value, and a traceback renders `__context__`, so the code raises it after the
# handler that diagnosed the failure has ended.

import traceback  # noqa: E402
from pathlib import Path  # noqa: E402

import pyarrow.parquet as pq  # noqa: E402

_UNALIGNED = 45_296_123_456_789  # 12:34:56.123456789
_FAR_DAYS = 3_000_000  # year 10183


def _sources() -> dict[str, pa.Table]:
    return {
        "time64_ns": pa.table(
            {"t": pa.array([1000, _UNALIGNED], pa.time64("ns")), "name": ["alice", "bob"]}
        ),
        "date_year_10183": pa.table(
            {"t": pa.array([1, _FAR_DAYS], pa.date32()), "name": ["alice", "bob"]}
        ),
    }


def _parquet_cfg(tmp_path: Path, table: pa.Table) -> dict:
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
            "tables": [
                {
                    "name": "t",
                    "columns": [_touched("t"), _MASK_SIBLING],
                }
            ],
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
            },
        }
    ).model_dump()


def _assert_chain_free(exc: Exception, code: str = "full_frame_value_unrepresentable") -> None:
    assert getattr(exc, "code", None) == code
    assert exc.__context__ is None
    assert exc.__cause__ is None
    rendered = "".join(traceback.format_exception(exc))
    for marker in (str(_UNALIGNED), "45296", "123456789", str(_FAR_DAYS), "10183"):
        assert marker not in rendered


def _run_shape(tmp_path, source: str, shape: str, expected: type[Exception]) -> Exception:
    from decoy_engine.profile import LazySource

    table = _sources()[source]
    cfg = _parquet_cfg(tmp_path, table)
    supplied = (
        {"t": LazySource(Path(cfg["sources"]["t"]["path"]))}
        if shape != "resident"
        else {"t": table}
    )
    extra = (
        {"tuning": RunTuning(resident_fallback=True)} if shape == "lazy_resident_fallback" else {}
    )
    with pytest.raises(expected) as caught:
        run_pipeline(cfg, sources=supplied, engine_version=_EV, **extra)
    return caught.value


@pytest.mark.parametrize("shape", ["lazy", "lazy_resident_fallback", "resident"])
def test_at7_full_frame_error_has_no_exception_chain(tmp_path, shape: str) -> None:
    _assert_chain_free(_run_shape(tmp_path, "time64_ns", shape, ExecutionError))


@pytest.mark.parametrize("shape", ["lazy", "lazy_resident_fallback", "resident"])
def test_at7_far_date_is_refused_at_the_source_without_a_chain(tmp_path, shape: str) -> None:
    exc = _run_shape(tmp_path, "date_year_10183", shape, SourceDateUnrepresentableError)
    _assert_chain_free(exc, "source_date_unrepresentable")
