"""The gate judges a table when its route hands it over, and a table nobody judged blocks by
name. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import run_pipeline
from decoy_engine.execution.pipeline.post_scan import PostScanGate, _judge
from decoy_engine.verification.postmask import PostScanBlockedError
from decoy_engine.verification.postmask._table_facts import NOT_JUDGED, TableResult
from tests.unit.execution._transform_testkit import fk_config, fk_tables
from tests.unit.execution.post_scan.test_gate_source_spelling import _run

CONFIG = {
    "post_scan": {"integrity": True},
    "tables": [{"name": "t", "columns": [{"name": "s", "strategy": "hash"}]}],
}
KINDS = {"t": "mask"}


def _gate() -> PostScanGate:
    gate = PostScanGate(CONFIG, collected=True, table_kinds=KINDS)
    assert gate.judges_tables()
    return gate


def _blocked(gate: PostScanGate, outputs: dict[str, pa.Table]) -> Any:
    with pytest.raises(PostScanBlockedError):
        gate.run_resident(outputs, {}, KINDS)
    assert gate.report is not None
    return gate.report["pass_failed_with"]


def test_a_mask_table_nobody_judged_blocks_by_name() -> None:
    assert _blocked(_gate(), {"t": pa.table({"s": ["x", "y"]})}) == NOT_JUDGED


def test_a_table_judged_with_its_rows_passes() -> None:
    gate = _gate()
    gate.judge_collected(
        "t", pa.table({"s": ["a", "b", "c"]}), pa.table({"s": ["x", "y", "z"]}), None, []
    )
    gate.run_resident({"t": pa.table({"s": ["x", "y", "z"]})}, {}, KINDS)
    assert gate.report is not None and not gate.report["verdict"]["blocking"]


@pytest.mark.parametrize("published", [2, 4], ids=["short", "long"])
def test_rows_that_do_not_add_up_with_the_recorded_removal_block(published: int) -> None:
    gate = _gate()
    src = pa.table({"s": ["a", "b", "c", "d"]})
    out = pa.table({"s": [f"x{i}" for i in range(published)]})
    gate.judge_collected("t", src, out, None, [0])
    assert _blocked(gate, {"t": out}) == "post_scan_rows_do_not_line_up"


def test_every_row_removed_is_judged_and_passes() -> None:
    gate = _gate()
    src = pa.table({"s": ["a", "b"]})
    gate.judge_collected("t", src, src.slice(0, 0), None, [0, 1])
    gate.run_resident({"t": src.slice(0, 0)}, {}, KINDS)
    assert gate.report is not None and not gate.report["verdict"]["blocking"]


def test_a_half_filled_result_cannot_be_made() -> None:
    with pytest.raises(ValueError):
        TableResult()
    with pytest.raises(ValueError):
        TableResult(failed="x")  # a failure names a problem too
    with pytest.raises(ValueError):
        TableResult(facts={})  # facts need an output beside them


def _two_table_gate() -> tuple[PostScanGate, dict[str, str]]:
    config = {
        "post_scan": {"integrity": True},
        "tables": [{"name": n, "columns": [{"name": "s", "strategy": "hash"}]} for n in ("t", "u")],
    }
    kinds = {"t": "mask", "u": "mask"}
    gate = PostScanGate(config, collected=True, table_kinds=kinds)
    gate.judges_tables()
    return gate, kinds


def _healthy(gate: PostScanGate, name: str) -> pa.Table:
    gate.judge_collected(name, pa.table({"s": ["a", "b"]}), pa.table({"s": ["x", "y"]}), None, [])
    return pa.table({"s": ["x", "y"]})


INCOMPLETE = ("no_result", "no_output", "named_failure", "count_mismatch", "judge_raises")


@pytest.mark.parametrize("kind", INCOMPLETE)
def test_every_kind_of_incomplete_result_blocks_beside_a_healthy_table(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate, kinds = _two_table_gate()
    outputs = {"t": _healthy(gate, "t")}
    if kind == "no_result":
        outputs["u"] = pa.table({"s": ["x", "y"]})
        expected = NOT_JUDGED
    elif kind == "no_output":
        _healthy(gate, "u")
        expected = NOT_JUDGED
    elif kind == "named_failure":
        gate._tables.results["u"] = TableResult.failure("SomeError")
        outputs["u"] = pa.table({"s": ["x", "y"]})
        expected = "SomeError"
    elif kind == "count_mismatch":
        out = pa.table({"s": ["x"]})
        gate.judge_collected("u", pa.table({"s": ["a", "b"]}), out, None, [])
        outputs["u"] = out
        expected = "post_scan_rows_do_not_line_up"
    else:

        def boom(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("a cell could not be read")

        monkeypatch.setattr(_judge, "judge_frames", boom)
        _healthy(gate, "u")
        outputs["u"] = pa.table({"s": ["x", "y"]})
        expected = "RuntimeError"

    with pytest.raises(PostScanBlockedError):
        gate.run_resident(outputs, {}, kinds)

    assert gate.report is not None and gate.report["pass_failed_with"] == expected
    assert "a cell" not in repr(gate.report)


def test_a_table_the_judge_fails_on_blocks_the_sequential_route_beside_a_healthy_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _judge.judge_frames

    def judge(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "c":
            raise RuntimeError("a cell could not be read")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(_judge, "judge_frames", judge)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(tmp_path, "sequential", sink=False)

    assert blocked.value.report["pass_failed_with"] == "RuntimeError"
    assert "a cell" not in repr(blocked.value.report)


# One clean linked job for each feature that changes a row count, on each route it can take.
CHILD_OPS = {
    "filter": [{"op": "filter", "expression": "qty > 3"}],
    "limit": [{"op": "limit", "n": 7}],
    "dedupe": [{"op": "dedupe", "columns": ["parent_id"]}],
    "sort": [{"op": "sort", "by": ["qty"], "ascending": False}],
}
LINKED_ROUTES = {
    "full_frame": {"execution_mode": "full_frame", "auto_chunk": False},
    "sequential": {"execution_mode": "sequential"},
    "collected_chunks": {"auto_chunk_threshold_rows": 5, "chunk_size_rows": 5},
}
POLICIES = ("preserve", "remap", "warn", "fail")


def _linked(folder: Path, ops: list[dict[str, Any]], policy: str) -> tuple[Any, Any]:
    parent, child = fk_tables()
    config = fk_config(folder, parent, child, child_transforms=ops)
    config["post_scan"] = {"integrity": True}
    config["relationships"][0]["orphan_policy"] = policy
    return config, {"parent": parent, "child": child}


@pytest.mark.parametrize("route", LINKED_ROUTES)
@pytest.mark.parametrize("op", CHILD_OPS)
def test_a_clean_linked_job_with_a_row_changing_op_publishes(
    op: str, route: str, tmp_path: Path
) -> None:
    config, sources = _linked(tmp_path, CHILD_OPS[op], "preserve")

    result = run_pipeline(config, sources, engine_version="clean", **LINKED_ROUTES[route])

    report = result.quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]


@pytest.mark.parametrize("route", LINKED_ROUTES)
@pytest.mark.parametrize("policy", POLICIES)
def test_a_clean_linked_job_publishes_under_each_orphan_policy(
    policy: str, route: str, tmp_path: Path
) -> None:
    config, sources = _linked(tmp_path, [], policy)

    result = run_pipeline(config, sources, engine_version="clean", **LINKED_ROUTES[route])

    report = result.quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]


def _resident_gate() -> PostScanGate:
    return PostScanGate(CONFIG, table_kinds=KINDS, sources={"t": pa.table({"s": ["a", "b", "c"]})})


PIECES = {
    "no_source": ({}, "post_scan_table_without_a_source"),
    "source_without_the_column": ({"t": pa.table({"z": ["a", "b", "c"]})}, None),
    "other_row_count": ({"t": pa.table({"s": ["a", "b", "c", "d"]})}, None),
}


@pytest.mark.parametrize("piece", PIECES)
def test_a_resident_table_missing_a_piece_is_never_reported_clean(piece: str) -> None:
    sources, reason = PIECES[piece]
    gate = PostScanGate(CONFIG, table_kinds=KINDS, sources=sources)

    with pytest.raises(PostScanBlockedError):
        gate.run_resident({"t": pa.table({"s": ["x", "y", "z"]})}, sources, KINDS)

    assert gate.report is not None and gate.report["verdict"]["blocking"]
    if reason is not None:
        assert gate.report["pass_failed_with"] == reason


def test_a_deferred_gate_is_not_clean_it_says_so() -> None:
    gate = PostScanGate(CONFIG, table_kinds=KINDS, sources={}, deferred=True)
    gate.run_resident({"t": pa.table({"s": ["x", "y", "z"]})}, {}, KINDS)
    assert gate.deferred and gate.ran


def test_a_second_verdict_call_raises_the_stored_block_again() -> None:
    gate = _gate()
    outputs = {"t": pa.table({"s": ["x", "y", "z"]})}
    with pytest.raises(PostScanBlockedError):
        gate.run_resident(outputs, {}, KINDS)  # no result for `t`
    with pytest.raises(PostScanBlockedError):
        gate.verdict_before_seal(outputs)
    with pytest.raises(PostScanBlockedError):
        gate.before_commit(None)
