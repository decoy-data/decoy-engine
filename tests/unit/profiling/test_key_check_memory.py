"""Running out of memory anywhere in the key check blocks the run under its own reason, on the
output side and on the source side. All values are made up."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._safe_text import is_memory_failure
from decoy_engine.config import parse_relationship_config
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _duckdb
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.profiling import KeyCheckMemoryError, _scan_integrity, key_facts, scan_sources
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.verification.postmask import (
    SCHEMA_VERSION,
    PostScanBlockedError,
    check_keys,
    from_table,
    key_batches,
    keys_report,
    post_scan_verdict,
    raise_if_ner_blocked,
    run_post_mask,
    with_memory_marker,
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
        duckdb.TransactionException(
            "TransactionContext Error: Failed to commit: could not allocate block of size 256.0 KiB"
        ),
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
    return with_memory_marker(
        {"schema_version": SCHEMA_VERSION, "keys": keys_report(results)}, results
    )


def _relationship() -> Any:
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


# ----- names and words that are not the allocator --------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        duckdb.IOException('No files found: "could not allocate block of size 1 KiB.parquet"'),
        duckdb.TransactionException(
            "TransactionContext Error: conflict on 'failed to allocate data of size 1 KiB'"
        ),
    ],
    ids=["a-file-name", "a-quoted-value"],
)
def test_the_allocator_words_inside_a_name_stay_a_read_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _break_connection(monkeypatch, "INSERT INTO child", error)
    with pytest.raises(Exception) as caught:
        key_facts(_keys(["a"]), [_keys(["a"])], scratch=tmp_path / "s", memory_limit="128MB")

    assert type(caught.value).__name__ == "FileAccessReadError"


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("failed to allocate data of size.parquet"),
        duckdb.TransactionException(
            "TransactionContext Error: Failed to commit: could not allocate block of size 1.0 KiB"
        ),
    ],
    ids=["file-name", "failed-commit"],
)
def test_the_shared_memory_test_reads_no_new_words(error: Exception) -> None:
    assert not is_memory_failure(error)


def test_a_limit_the_check_cannot_read_still_blocks_without_a_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _out_of_memory_on(monkeypatch, _child_load, at=2)  # the source side
    report = _report(tmp_path, "1GB")

    assert len(seen) >= 2
    verdict = post_scan_verdict(report)
    assert verdict.blocking and verdict.codes[0].code == "check_out_of_memory"
    assert HINT not in PostScanBlockedError(report, verdict).message


def test_a_pre_scan_is_told_about_memory_and_nothing_about_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = {}
    for name, column in (("p", "id"), ("c", "pid")):
        path = tmp_path / f"{name}.csv"
        path.write_text(f"{column}\na\nb\n")
        paths[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    _break_connection(monkeypatch, "INSERT INTO child", MemoryError())
    rel = _relationship().model_dump()

    with pytest.raises(KeyCheckMemoryError) as caught:
        scan_sources(paths, relationships=[rel])

    message = str(caught.value)
    assert "ran out of memory" in message
    assert "Post-scan" not in message and "published" not in message


# ----- the frame path ------------------------------------------------------------------------------


def _frames() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    parent = pd.DataFrame({"id": ["a", "b"]})
    child = pd.DataFrame({"pid": ["a", "b", "a"]})
    frames = {"p": parent, "c": child}
    config = {
        "tables": [{"name": "p", "columns": []}, {"name": "c", "columns": []}],
        "relationships": [_relationship().model_dump()],
    }
    return config, dict(frames), dict(frames)


ONE_SIDE = [
    pytest.param(_distinct_parent, 2, id="only-the-source-parent"),
    pytest.param(_orphan_query, 1, id="only-the-child"),
]


@pytest.mark.parametrize("ner", ["warn", "fail"])
@pytest.mark.parametrize(("wanted", "at"), ONE_SIDE)
def test_the_frame_report_is_marked_by_a_key_that_ran_out_and_blocks(
    monkeypatch: pytest.MonkeyPatch, wanted: Callable[[str], bool], at: int, ner: str
) -> None:
    seen = _out_of_memory_on(monkeypatch, wanted, at)
    config, source, output = _frames()

    report = run_post_mask(source, output, config=config)

    assert len(seen) >= at
    assert report["key_check_memory"]["code"] == "check_out_of_memory"
    assert "keys" not in report
    assert post_scan_verdict(report, ner_findings=ner).codes[0].code == "check_out_of_memory"
    with pytest.raises(PostScanBlockedError):
        raise_if_ner_blocked(report, ner_findings=ner)


@pytest.mark.parametrize(("wanted", "at"), ONE_SIDE)
def test_a_deferred_gate_blocks_and_holds_back_what_waits_for_it(
    monkeypatch: pytest.MonkeyPatch, wanted: Callable[[str], bool], at: int
) -> None:
    seen = _out_of_memory_on(monkeypatch, wanted, at)
    config, source, output = _frames()
    config["post_scan"] = {"integrity": True}
    gate = PostScanGate(config, deferred=True)
    tables = {n: pa.Table.from_pandas(f, preserve_index=False) for n, f in output.items()}

    with pytest.raises(PostScanBlockedError) as caught:
        gate.run_resident(tables, tables, {"p": "mask", "c": "mask"})

    assert gate.suite_runs and len(seen) >= at
    assert caught.value.reason == MEMORY


# ----- the later statements ------------------------------------------------------------------------


@pytest.mark.parametrize("call", ["second-orphan-statement", "fetch-after-a-finished-part"])
def test_a_failure_after_a_finished_statement_leaves_no_partial_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    monkeypatch.setattr(_scan_integrity, "ORPHAN_ROWS_PER_PART", 1)
    fetched: list[int] = []
    if call == "second-orphan-statement":
        _out_of_memory_on(monkeypatch, _orphan_query, at=2)
    else:
        real = _scan_integrity.fetch_scalar
        orphan_counts = _out_of_memory_on(monkeypatch, _orphan_query, at=10_000)

        def fetch(cursor: Any) -> Any:
            if len(orphan_counts) >= 3:  # one whole part is in
                fetched.append(1)
                raise MemoryError
            return real(cursor)

        monkeypatch.setattr(_scan_integrity, "fetch_scalar", fetch)
    report = _report(tmp_path, "128MB")

    assert call == "second-orphan-statement" or fetched
    child = next(k for k in report["keys"] if k["table"] == "c")
    assert child["codes"] == [{"namespace": "post_scan", "code": "check_out_of_memory"}]
    assert child["source"] is None and not any(child["output"].values())


# ----- what stops a report-only run, and what the frame report holds ------------------------------


def _deferred_run(
    source: dict[str, pa.Table], output: dict[str, pa.Table], rels: list[Any]
) -> str | None:
    config = {
        "tables": [{"name": n, "columns": []} for n in source],
        "relationships": [r.model_dump() for r in rels],
        "post_scan": {"integrity": True, "ner_findings": "fail"},
    }
    gate = PostScanGate(config, deferred=True)
    try:
        gate.run_resident(output, source, {n: "mask" for n in source})
    except PostScanBlockedError as exc:
        return exc.reason
    return None


_PARENT = pa.table({"id": ["a", "b"]})
_CHILD = pa.table({"pid": ["a", "b", "a"], "other": ["x", "y", "z"]})
_NO_KEY = pa.table({"other": ["x", "y", "z"]})


# main's answers, taken from main at 541bc76ad: nothing but memory changed what stops a run.
@pytest.mark.parametrize(
    ("p", "c", "parents", "reason"),
    [
        (_PARENT, _NO_KEY, ("p",), "post_scan.check_error"),
        (pa.table({"other": ["x", "y"]}), _CHILD, ("p",), "post_scan.check_error"),
        (_PARENT, pa.table({"pid": [["a"], ["b"], ["a"]]}), ("p",), None),
        # `g` is generated (no frames here), and the run doubled a key in the masked parent.
        (pa.table({"id": ["a", "a"]}), _CHILD, ("p", "g"), "post_scan.check_error"),
    ],
    ids=["child-column", "parent-column", "list-typed-child", "masked-and-generated-parent"],
)
def test_a_report_only_run_stops_where_it_did(
    p: pa.Table, c: pa.Table, parents: tuple[str, ...], reason: str | None
) -> None:
    first = _relationship()
    rels = [
        first.model_copy(update={"parent": first.parent.model_copy(update={"table": name})})
        for name in parents
    ]

    assert _deferred_run({"p": _PARENT, "c": _CHILD}, {"p": p, "c": c}, rels) == reason


def _row(
    severity: str, message: str, orphans: int, source: int | None, total: int
) -> dict[str, Any]:
    return {
        "child_column": "pid",
        "child_columns": ["pid"],
        "child_table": "c",
        "message": message,
        "namespace": None,
        "orphan_count": orphans,
        "orphan_rate": orphans / total if total else 0.0,
        "parent_column": "id",
        "parent_columns": ["id"],
        "parent_table": "p",
        "severity": severity,
        "source_orphan_count": source,
        "total_child_rows": total,
    }


def _main_report(counts: tuple[int, int, int], row: dict[str, Any]) -> dict[str, Any]:
    passed, failed, errored = counts
    return {
        "config_sha256": None,
        "detectors": [{"model": None, "source": "regex"}],
        "error_count": errored,
        "fail_count": failed,
        "fk_preservation": [row],
        "pass_count": passed,
        "pass_failed_with": None,
        "policy_validation": [],
        "residual_pii": [],
        "schema_version": "post-scan-integrity/v3",
        "tables_checked": ["p", "c"],
        "warning_count": 0,
    }


FRAME_REPORTS = [
    pytest.param(
        {},
        _main_report((1, 0, 0), _row("info", "all child keys resolve.", 0, 0, 3)),
        id="clean",
    ),
    pytest.param(
        {"p": pd.DataFrame({"id": ["a", "a"]})},
        _main_report(
            (0, 1, 0), _row("fail", "1 orphan row(s); the run introduced orphans.", 1, 0, 3)
        ),
        id="faults",
    ),
    pytest.param(
        {"c": pd.DataFrame({"other": [1, 2, 3]})},
        _main_report(
            (0, 0, 1),
            _row("error", "the key could not be checked (key_column_missing).", 0, None, 0),
        ),
        id="missing-column",
    ),
]


@pytest.mark.parametrize(("changed", "expected"), FRAME_REPORTS)
def test_the_frame_report_without_a_memory_failure_is_unchanged(
    changed: dict[str, Any], expected: dict[str, Any]
) -> None:
    config, source, output = _frames()

    report = run_post_mask(source, {**output, **changed}, config=config)

    report.pop("generated_at")
    assert json.loads(json.dumps(report)) == expected  # as main serialises it
