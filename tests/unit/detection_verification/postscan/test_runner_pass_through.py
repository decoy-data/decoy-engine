"""The post-mask runner lets a coded engine error through and strips every other one."""

from __future__ import annotations

import errno
import logging
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.errors import ConnectorError
from decoy_engine.execution import ExecutionError
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.verification.postmask import _column_facts as column_facts_module
from decoy_engine.verification.postmask import runner
from decoy_engine.verification.postmask._stream_input import TableBatches, from_table
from decoy_engine.verification.postmask.policy_validation import check_policy_validation

CANARY = "CANARY-6a0f"
CHECKS = ["check_residual_pii", "fk_findings", "check_policy_validation"]
SECTIONS = {
    "check_residual_pii": "residual_pii",
    "fk_findings": "fk_preservation",
    "check_policy_validation": "policy_validation",
}


def _raising(error: BaseException) -> Any:
    def check(*args: Any, **kwargs: Any) -> Any:
        raise error

    return check


def _run() -> dict[str, Any]:
    return runner.run_post_mask({}, {}, config={})


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize(
    "error",
    [
        FileAccessReadError("sources.t.path"),
        ExecutionError(code=reasons.runtime.LAZY_SOURCE_CHANGED, message="changed"),
    ],
)
def test_a_coded_error_propagates_as_the_same_object(
    monkeypatch: pytest.MonkeyPatch, check: str, error: BaseException
) -> None:
    monkeypatch.setattr(runner, check, _raising(error))
    with pytest.raises(type(error)) as info:
        _run()
    assert info.value is error


@pytest.mark.parametrize("check", CHECKS)
def test_any_other_error_becomes_an_error_finding_that_names_the_class_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, check: str
) -> None:
    monkeypatch.setattr(runner, check, _raising(RuntimeError(f"cannot read {CANARY}")))
    with caplog.at_level(logging.DEBUG):
        report = _run()
    (finding,) = report[SECTIONS[check]]
    assert finding["severity"] == "error"
    assert "RuntimeError" in finding["message"]
    assert CANARY not in repr(report)
    assert CANARY not in caplog.text
    assert report["error_count"] == 1


def test_a_coded_error_inside_the_policy_comparison_propagates_as_the_same_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raised = FileAccessReadError("sources.t.path")
    calls: list[int] = []

    def compare(*_args: Any) -> Any:
        calls.append(1)
        raise raised

    # The policy check compares through the one authority.
    monkeypatch.setattr(column_facts_module, "identity_facts", compare)
    config = {
        "version": 2,
        "tables": [{"name": "t", "columns": [{"name": "email", "strategy": "hash"}]}],
    }
    source = {"t": pd.DataFrame({"email": ["a1", "a2"]})}
    output = {"t": pd.DataFrame({"email": ["b1", "b2"]})}
    with pytest.raises(FileAccessReadError) as info:
        check_policy_validation(source, output, config)
    assert calls
    assert info.value is raised


@pytest.mark.parametrize(
    "error",
    [MemoryError(), OSError(errno.ENOSPC, CANARY), ConnectorError(CANARY, kind="transient")],
    ids=["memory", "disk_full", "connector"],
)
def test_a_failed_stream_read_in_the_distinct_count_propagates(
    tmp_path: Path, error: BaseException
) -> None:
    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        yield from ()
        raise error

    table = TableBatches("t", pa.schema([("n", pa.int64())]), 1, read)
    with pytest.raises(type(error)):
        column_facts_module._distinct_or_error(table, "n", tmp_path, "256MB")


def test_a_duckdb_memory_failure_in_the_distinct_count_is_an_error_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No detector hits `n`, so a count recorded against the column would leave no finding."""
    error = duckdb.OutOfMemoryException(CANARY)
    monkeypatch.setattr(column_facts_module, "column_distinct", _raising(error))
    output = pa.table({"n": [1, 2, 3]})

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        yield from output.select(list(columns)).to_batches(max_chunksize=batch_rows)

    report = runner.run_post_mask_tables(
        {},
        {"t": TableBatches("t", output.schema, output.num_rows, read)},
        config={},
        keys=[],
        scratch=tmp_path,
        memory_limit="256MB",
    )
    errors = [f for f in report["residual_pii"] if f["severity"] == "error"]
    assert [f["table"] for f in errors] == ["t"]
    assert "OutOfMemoryException" in errors[0]["message"]
    assert CANARY not in repr(report)


def test_a_lookup_error_whose_text_reads_like_a_memory_failure_stays_with_its_column(
    tmp_path: Path,
) -> None:
    name = "digital envelope routines"  # a name the memory classifier matches as text
    table = from_table("t", pa.table([[1], [2]], names=[name, name]))
    assert column_facts_module._distinct_or_error(table, name, tmp_path, "256MB") == (0, "KeyError")
