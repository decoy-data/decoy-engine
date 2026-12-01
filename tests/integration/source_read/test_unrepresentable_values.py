"""R2 (SOURCE-READ-BOUNDARY S1b-1 and S1b-2): each routed read ends right, never uncoded.

The source holds a `date32` in year 10000, which pandas cannot hold. A read-only consumer widens a
scalar date to `datetime64[ms]` and reads the real value (S1b-2). A date inside a nested type is
not widened, so every read of it ends in a coded error that names the column and carries no date.
Execution routes keep `widen=False` and fail coded.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import to_pandas_fk_safe
from decoy_engine.execution._pipeline_finalize import compute_fidelity_reports
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.internal.pandas_compat import widened_columns
from decoy_engine.profile._readers import ParquetFileSource
from decoy_engine.profile._readers_resident import ResidentTableSource
from decoy_engine.profiling import profile_columns, sentinels
from decoy_engine.profiling._profile_document import profile_document
from decoy_engine.quality._freetext_advisory import is_string_dtype_label
from decoy_engine.verification.postmask import run_post_mask_tables
from decoy_engine.verification.postmask._blocked import PostScanBlockedError
from decoy_engine.verification.postmask._column_facts import column_facts
from decoy_engine.verification.postmask._stream_input import from_table

_TABLE = pa.table(
    {"id": [1, 2, 3], "d": pa.array([2932897, 19000, 19001], pa.int32()).cast(pa.date32())}
)
_CONFIG: dict[str, Any] = {
    "version": 2,
    "post_scan": {"integrity": True},
    "tables": [{"name": "t", "columns": [{"name": "d", "strategy": "faker"}]}],
}


def _value_free(exc: BaseException) -> None:
    text = f"{exc!s}{exc!r}"
    assert "10000" not in text and "2932897" not in text
    assert exc.__cause__ is None and exc.__context__ is None


def _coded(call: Any, code: str) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        call()
    assert caught.value.code == code
    assert "'d'" in str(caught.value)
    _value_free(caught.value)
    return caught.value


def test_profile_readers_widen_a_scalar_date(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(_TABLE, path)
    for frame in (
        ResidentTableSource(_TABLE).to_frame(),
        ResidentTableSource(_TABLE).sample_frame(2),
        ParquetFileSource(path).to_frame(),
        ParquetFileSource(path).sample_frame(2),
    ):
        assert str(frame["d"].dtype) == "datetime64[ms]"
        assert widened_columns(frame) == {"d": "date32[day]"}


_NESTED = pa.table(
    {
        "id": [1, 2, 3],
        "d": pa.ListArray.from_arrays(
            [0, 1, 2, 3], pa.array([2932897, 19000, 19001], pa.int32()).cast(pa.date32())
        ),
    }
)


def test_a_nested_date_still_reaches_the_profile_callback(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(_NESTED, path)
    code = reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE
    _coded(lambda: ResidentTableSource(_NESTED).to_frame(), code)
    _coded(lambda: ParquetFileSource(path).to_frame(), code)


def test_the_profile_of_a_widened_date_completes() -> None:
    """R2-H4: the sentinel and distribution consumers read a date past year 9999."""
    table = pa.table({"d": pa.array([2932897, 0, 0, 19000, None], pa.int32()).cast(pa.date32())})
    frame = ResidentTableSource(table).to_frame()
    fs = profile_columns(frame, "t").fields[0]
    assert fs.source_arrow_type == "date32[day]" and fs.inferred_type == "date"
    assert [(f.kind, f.value) for f in fs.sentinels] == [("date_sentinel", "1970-01-01")]
    assert fs.distribution is not None and fs.distribution.max == "10000-01-01"
    assert fs.distribution.min == "1970-01-01"
    shown = profile_document(profile_columns(frame, "t"), include_values=False)
    assert "10000" not in str(shown) and shown["fields"][0]["source_arrow_type"] == "date32[day]"
    assert "10000-01-01" in str(profile_document(profile_columns(frame, "t"), include_values=True))


def test_a_parsed_timestamp_past_year_9999_is_never_converted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The parsed branch of the sentinel date reader stops before `to_pydatetime`."""

    class _Far:
        year, converted = 10000, 0

        def to_pydatetime(self) -> None:
            _Far.converted += 1

    monkeypatch.setattr(pd, "to_datetime", lambda *a, **k: _Far())
    assert sentinels._to_date("no iso date here") is None
    assert _Far.converted == 0


def test_a_widened_date_is_not_free_text_and_reaches_the_scan_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The advisory reads a non-string dtype label; the scan's model pass gets `datetime64[ms]`."""
    scan_module = importlib.import_module("decoy_engine.profiling.scan_set")
    seen: list[str] = []

    class _Models:
        def run(self, frame: pd.DataFrame, name: str, position: int) -> dict[str, Any]:
            seen.append(str(frame["d"].dtype))
            return {}

    monkeypatch.setattr(scan_module, "load_pre_scan", lambda *a, **k: (_Models(), []))
    monkeypatch.setattr(scan_module, "log_pre_scan", lambda *a, **k: None)
    path = tmp_path / "t.parquet"
    pq.write_table(_TABLE, path)
    source = {"t": {"type": "file", "format": "parquet", "path": str(path)}}
    result = scan_module.scan_sources(source, strategy="full", pre_scan=object())
    assert seen == ["datetime64[ms]"]
    column = next(c for c in result.tables[0].profile.fields if c.name == "d")
    assert not is_string_dtype_label(column.dtype_raw) and column.avg_length is None


def test_a_widened_time_infers_mixed() -> None:
    table = pa.table({"t": pa.array([1, 2, None], pa.time64("ns"))})
    fs = profile_columns(ResidentTableSource(table).to_frame(), "t").fields[0]
    assert fs.inferred_type == "mixed" and fs.source_arrow_type == "time64[ns]"


def test_execution_conversion_names_the_table_and_column() -> None:
    err = _coded(
        lambda: to_pandas_fk_safe(_TABLE, set(), table_name="t"),
        reasons.runtime.FULL_FRAME_VALUE_UNREPRESENTABLE,
    )
    assert "table 't'" in str(err)


def test_fidelity_report_reads_a_widened_date_and_fails_closed_on_a_nested_one() -> None:
    reports = compute_fidelity_reports(
        {"t": _TABLE}, {"t": _TABLE}, table_kinds={"t": "mask"}, now_iso=None
    )
    assert "t" in reports
    _coded(
        lambda: compute_fidelity_reports(
            {"t": _NESTED}, {"t": _NESTED}, table_kinds={"t": "mask"}, now_iso=None
        ),
        reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE,
    )


def test_post_scan_gate_inspects_a_scalar_date_and_fails_closed_on_a_nested_one() -> None:
    """The gate never passes a column it did not read: an unchanged year-10000 date is read, and
    blocks the run, where a nested one cannot be read and fails with its own code."""
    gate = PostScanGate(_CONFIG, sources={"t": _TABLE})
    with pytest.raises(PostScanBlockedError):
        gate.run_resident({"t": _TABLE}, {"t": _TABLE}, {"t": "mask"})
    gate = PostScanGate(_CONFIG, sources={"t": _NESTED})
    _coded(
        lambda: gate.run_resident({"t": _NESTED}, {"t": _NESTED}, {"t": "mask"}),
        reasons.runtime.POST_SCAN_COLUMN_NOT_INSPECTABLE,
    )


def test_post_mask_inspects_a_scalar_date_and_marks_a_nested_one(tmp_path: Path) -> None:
    code = reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE
    src, out = from_table("t", _TABLE), from_table("t", _TABLE)
    facts = column_facts(src, out, ["id", "d"], scratch=tmp_path, memory_limit="512MB")
    # (a) the output date is read; (b) the unchanged far date reaches the Arrow identity path.
    assert facts["d"].distinct_error is None and facts["d"].identity_error is None
    assert facts["d"].identical_rows == 3 and facts["id"].error is None
    nested = from_table("t", _NESTED)
    facts = column_facts(nested, nested, ["id", "d"], scratch=tmp_path, memory_limit="512MB")
    assert (facts["d"].identity_error, facts["d"].distinct_error) == (code, code)
    report = run_post_mask_tables(
        {"t": nested},
        {"t": nested},
        config=_CONFIG,
        keys=(),
        scratch=tmp_path,
        memory_limit="512MB",
    )
    assert report["error_count"] >= 1
    assert "10000" not in str(report) and "2932897" not in str(report)


def test_unconfigured_not_inspectable_output_column_is_one_error_finding(tmp_path: Path) -> None:
    """No configured strategy, no detectors: the column still must not read as clean."""
    config: dict[str, Any] = {"version": 2, "tables": [{"name": "t", "columns": []}]}
    src = from_table("t", pa.table({"id": [1, 2, 3]}))
    out = from_table("t", _NESTED)
    report = run_post_mask_tables(
        {"t": src}, {"t": out}, config=config, keys=(), scratch=tmp_path, memory_limit="512MB"
    )
    errors = [f for f in report["residual_pii"] if f["severity"] == "error" and f["column"] == "d"]
    assert len(errors) == 1
    assert "postmask_column_not_inspectable" in errors[0]["message"]
    assert "10000" not in str(report)


def test_a_source_only_failure_still_runs_the_output_detectors(tmp_path: Path) -> None:
    emails = pa.array(["a@example.com", "b@example.com", "c@example.com"])
    out = from_table("t", pa.table({"e": emails}))
    src = from_table("t", pa.table({"e": _NESTED.column("d")}))
    fact = column_facts(src, out, ["e"], scratch=tmp_path, memory_limit="512MB")["e"]
    assert fact.identity_error == reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE
    assert fact.detectors  # the output column was still read and checked
