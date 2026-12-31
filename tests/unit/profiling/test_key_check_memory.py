"""Running out of memory anywhere in the key check blocks the run under its own reason, on the
output side and on the source side. All values are made up."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pytest

from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _duckdb
from decoy_engine.profiling import _scan_integrity, key_facts
from decoy_engine.profiling._key_loading import KeyCheckMemoryError
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.verification.postmask import (
    SCHEMA_VERSION,
    PostScanBlockedError,
    check_keys,
    from_table,
    key_batches,
    keys_report,
    post_scan_verdict,
)
from tests.unit.execution import _subset_run_support as subset_sup
from tests.unit.execution.post_scan.test_wiring import _blocked, _config, _run

MEMORY = "post_scan.check_out_of_memory"
HINT = "--max-memory"


def _out_of_memory_on(
    monkeypatch: pytest.MonkeyPatch, wanted: Callable[[str], bool], at: int
) -> list[str]:
    """Raise DuckDB's out-of-memory error on the `at`-th statement `wanted` selects, counted from
    1. Returns the selected statements seen."""
    real = _scan_integrity.scratch_native
    seen: list[str] = []

    def native(call: Callable[..., Any], *args: Any) -> Any:
        sql = args[0] if args and isinstance(args[0], str) else ""
        if sql and wanted(sql):
            seen.append(sql)
            if len(seen) == at:

                def fail(*_: Any) -> Any:
                    raise duckdb.OutOfMemoryException("could not allocate block")

                return real(fail, *args)
        return real(call, *args)

    monkeypatch.setattr(_scan_integrity, "scratch_native", native)
    return seen


def _orphan_query(sql: str) -> bool:
    return "NOT EXISTS" in sql


def _child_load(sql: str) -> bool:
    return sql.startswith("INSERT INTO child")


def _distinct_parent(sql: str) -> bool:
    return "DISTINCT" in sql and "NOT EXISTS" not in sql


def _any_count(sql: str) -> bool:
    return sql.startswith("SELECT count(*)")


@pytest.fixture(autouse=True)
def _subset_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(subset_sup.VAR, "ab" * 32)


# The output side is measured first, then the source side, each with its own statements. So the
# first matching statement belongs to the output and a later one to the source baseline.
FAILURES = [
    pytest.param(_orphan_query, 1, id="first-orphan-statement"),
    pytest.param(_orphan_query, 3, id="a-later-part"),
    pytest.param(_child_load, 1, id="loading-the-output-keys"),
    pytest.param(_child_load, 2, id="loading-the-source-keys"),
    pytest.param(_distinct_parent, 1, id="parent-distinct-count"),
    pytest.param(_any_count, 1, id="first-count"),
]


@pytest.mark.parametrize("sink_kind", ["resident", "staged"])
@pytest.mark.parametrize(("wanted", "at"), FAILURES)
def test_running_out_of_memory_blocks_with_its_own_code_and_publishes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sink_kind: str,
    wanted: Callable[[str], bool],
    at: int,
) -> None:
    monkeypatch.setattr(_scan_integrity, "ORPHAN_ROWS_PER_PART", 2, raising=False)
    seen = _out_of_memory_on(monkeypatch, wanted, at)
    out = tmp_path / "published"
    kw = {"sink": ParquetTransactionalSink(out)} if sink_kind == "staged" else {}

    exc = _blocked(lambda: _run(_config(tmp_path), "out_of_core", **kw))

    assert len(seen) >= at, "the failure was never injected"
    assert exc.reason == MEMORY
    assert not out.exists()
    assert not list(tmp_path.glob("*.out.parquet"))


# ----- the other ways exhaustion arrives, and the other callers ----------------------------------


class _Failing:
    """A connection whose `execute` raises `error` for statements starting with `prefix`."""

    def __init__(self, real: Any, prefix: str, error: Exception) -> None:
        self._real, self._prefix, self._error = real, prefix, error

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def execute(self, sql: str, *args: Any) -> Any:
        if sql.startswith(self._prefix):
            raise self._error
        return self._real.execute(sql, *args)


def _break_connection(monkeypatch: pytest.MonkeyPatch, prefix: str, error: Exception) -> None:
    real = _duckdb.connect_duckdb

    def connect(**kwargs: Any) -> Any:
        return _Failing(real(**kwargs), prefix, error)

    monkeypatch.setattr(_duckdb, "connect_duckdb", connect)


def _keys(values: list[str]) -> Any:
    return key_batches(from_table("t", pa.table({"k": pa.array(values, pa.string())})), ["k"])


@pytest.mark.parametrize(
    "error",
    [
        duckdb.TransactionException("Failed to commit: could not allocate block of size 256.0 KiB"),
        duckdb.OutOfMemoryException("failed to allocate data of size 1.0 MiB"),
        MemoryError(),
    ],
    ids=["failed-commit", "allocator", "python"],
)
@pytest.mark.parametrize("prefix", ["CREATE TABLE parent", "INSERT INTO child"])
def test_exhaustion_of_any_class_is_the_memory_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, prefix: str
) -> None:
    _break_connection(monkeypatch, prefix, error)
    with pytest.raises(KeyCheckMemoryError) as caught:
        key_facts(_keys(["a"]), [_keys(["a"])], scratch=tmp_path / "s", memory_limit="128MB")

    exc = caught.value
    assert exc.__cause__ is None and exc.__context__ is None
    assert HINT in str(exc)
    record = reason_from_exception(exc)
    assert record.code == "check_out_of_memory"


def test_at_the_ceiling_the_message_offers_no_larger_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _break_connection(monkeypatch, "INSERT INTO child", MemoryError())
    with pytest.raises(KeyCheckMemoryError) as caught:
        key_facts(_keys(["a"]), [_keys(["a"])], scratch=tmp_path / "s", memory_limit="512MB")

    assert "memory" in str(caught.value) and HINT not in str(caught.value)


def test_a_damaged_scratch_file_is_still_a_read_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _break_connection(monkeypatch, "INSERT INTO child", duckdb.IOException("bad block"))
    with pytest.raises(Exception) as caught:
        key_facts(_keys(["a"]), [_keys(["a"])], scratch=tmp_path / "s", memory_limit="128MB")

    assert type(caught.value).__name__ == "FileAccessReadError"


def _report(tmp_path: Path, limit: str, *, generated_parent: bool = False) -> dict[str, Any]:
    parent = pa.table({"id": pa.array(["a", "b"], pa.string())})
    child = pa.table({"pid": pa.array(["a", "b", "a"], pa.string())})
    output = {"p": from_table("p", parent), "c": from_table("c", child)}
    source = {"c": output["c"]} if generated_parent else dict(output)
    rel = _relationship()
    results = check_keys([rel], source, output, scratch=tmp_path / "k", memory_limit=limit)
    return {"schema_version": SCHEMA_VERSION, "keys": keys_report(results)}


def _relationship() -> Any:
    from decoy_engine.config import parse_relationship_config

    return parse_relationship_config(
        {
            "parent": {"table": "p", "columns": ["id"]},
            "children": [{"table": "c", "columns": ["pid"]}],
            "orphan_policy": "warn",
        },
        prefix="relationship 0 is invalid",
    )


@pytest.mark.parametrize(("limit", "hint"), [("128MB", True), ("512MB", False)])
def test_the_blocked_report_names_memory_and_offers_a_budget_only_where_it_helps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, hint: bool
) -> None:
    _break_connection(monkeypatch, "INSERT INTO child", MemoryError())
    report = _report(tmp_path, limit)

    verdict = post_scan_verdict(report)
    assert verdict.blocking and verdict.codes[0].code == "check_out_of_memory"
    message = PostScanBlockedError(report, verdict).message
    assert "ran out of memory" in message and (HINT in message) is hint


def test_a_generated_parent_whose_inherited_count_runs_out_of_memory_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _out_of_memory_on(monkeypatch, _child_load, at=2)
    report = _report(tmp_path, "128MB", generated_parent=True)

    assert len(seen) >= 2
    verdict = post_scan_verdict(report)
    assert verdict.blocking and verdict.codes[0].code == "check_out_of_memory"


def test_another_failure_on_the_source_side_stays_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _scan_integrity.scratch_native
    loads: list[str] = []

    def native(call: Callable[..., Any], *args: Any) -> Any:
        if args and isinstance(args[0], str) and _child_load(args[0]):
            loads.append(args[0])
            if len(loads) == 2:
                raise RuntimeError("source side only")
        return real(call, *args)

    monkeypatch.setattr(_scan_integrity, "scratch_native", native)
    report = _report(tmp_path, "128MB")

    assert not post_scan_verdict(report).blocking
    assert any(k.get("baseline") == "error" for k in report["keys"])
