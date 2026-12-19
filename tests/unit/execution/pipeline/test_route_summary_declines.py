"""ROUTE-LABEL-TRUTH 1b-ii-b: `RouteSummary.declines` and `executed_backends` (E4, E5).

Real runs use small tables with a low auto-chunk threshold, so the chunked lane engages
without 120,000 rows. The lane and the evidence it writes are the same.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._unified_slice import DECLINE_KEY
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.pipeline import RouteDecline, RouteSummary, route_summary
from tests.physical.test_unified_slice_faker import Case
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _multi_table_support as mt

NEEDS_COMPANION = pytest.mark.skipif(
    not native_companion_status().ok,
    reason="compiled decoy-engine-native companion unavailable",
)
SENTINEL = "SENTINEL_CELL_VALUE_9f3a"
_DET = {"deterministic": True, "namespace": "ns_f", "pool_size": 30}
FAKER_DOB = {"name": "x", "strategy": "faker", "provider": "person_dob", **_DET}
SHUFFLE = {"name": "x", "strategy": "shuffle"}
REDACT_C = {"name": "c", "strategy": "redact"}
HASH_C = {"name": "c", "strategy": "hash", "namespace": "ns_h"}
CHUNKED: dict[str, Any] = {"auto_chunk_threshold_rows": 10, "chunk_size_rows": 16}


# A deterministic faker draws through the compiled index kernel when the companion is present, and
# the route summary reports the kernel that drew (#1102); without it the reference kernel is the oracle.
FAKER_DRAW = "rust_pool_select" if native_companion_status().ok else "pandas_oracle"


def _table(n: int = 60, *names: str) -> pa.Table:
    return pa.table({m: pa.array([f"{SENTINEL}_{i % 9}" for i in range(n)]) for m in names})


def _dir(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    return path


def _summary_text(code: str) -> str:
    spec = reasons.find("route", code)
    assert spec is not None
    return spec.summary


# ---------------------------------------------------------------------------
# E4: declines
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("column", "code"),
    [
        (SHUFFLE, "kernel_less_whole_column"),
        (FAKER_DOB, "faker_provider_not_native"),
    ],
    ids=["shuffle", "faker"],
)
def test_slice_decline_becomes_a_route_decline(
    tmp_path: Path, column: dict[str, Any], code: str
) -> None:
    run = Case(_dir(tmp_path, "s"), _table(30, "c", "x"), [REDACT_C, column]).run(lane=True)
    got = route_summary(run.quality_metrics)
    assert got.declines == (RouteDecline("t", "x", column["strategy"], code, _summary_text(code)),)
    assert SENTINEL not in repr(got)


def test_synthetic_table_wide_slice_block() -> None:
    block = {
        "code": "fk_relationship",
        "table": "t",
        "column": None,
        "table_wide": True,
        "strategy": None,
    }
    got = route_summary({DECLINE_KEY: block}).declines
    assert got == (
        RouteDecline("t", None, None, "fk_relationship", _summary_text("fk_relationship")),
    )


def test_chunked_decline_reads_records_and_strategy_from_columns(tmp_path: Path) -> None:
    case = Case(_dir(tmp_path, "c"), _table(60, "c", "x"), [REDACT_C, FAKER_DOB])
    run = case.run(lane=True, **CHUNKED)
    assert "chunked_route" in run.quality_metrics
    got = route_summary(run.quality_metrics).declines
    code = "faker_provider_not_native"
    assert got == (RouteDecline("t", "x", "faker", code, _summary_text(code)),)
    assert got[0].strategy == next(
        c["strategy"] for c in run.quality_metrics["chunked_route"]["columns"] if c["column"] == "x"
    )


def _faker_job(tmp_path: Path, names: dict[str, int]) -> tuple[dict[str, Any], dict[str, Any]]:
    def spec(n: int) -> mt.TableSpec:
        col = {"name": "x", "strategy": "faker", "provider": "person_dob", **_DET}
        return [col], _table(n, "x")

    return mt.build_job(tmp_path, {t: spec(n) for t, n in names.items()})


def test_split_with_two_declining_tables_gives_two_entries_in_table_order(
    tmp_path: Path,
) -> None:
    cfg, sources = _faker_job(tmp_path, {"z": mt.BIG, "a": mt.BIG + 5})
    run = run_pipeline(cfg, sources=sources, **mt.kw())
    assert "chunked_route_by_table" in run.quality_metrics
    got = route_summary(run.quality_metrics).declines
    order = [t["table"] for t in run.quality_metrics["auto_chunk"]["tables"]]
    assert [d.table for d in got] == order
    assert len(got) == 2
    assert {d.code for d in got} == {"faker_provider_not_native"}


def test_malformed_decline_records_are_skipped_not_raised() -> None:
    good = {"code": "kernel_less_whole_column", "table": "t", "column": "a", "table_wide": False}
    metrics = {
        "auto_chunk": {"lane": "dispatcher"},
        "chunked_route": {
            "native_admitted": False,
            "reroute_reason": "x",
            "columns": [{"column": "a", "strategy": "shuffle"}],
            "decline_records": [
                {"table": "t", "column": "a", "table_wide": False},
                {"code": "kernel_less_whole_column", "table": "t", "column": 7},
                {"code": "kernel_less_whole_column", "table": "t", "column": []},
                {"code": "kernel_less_whole_column", "table": "t", "column": {}},
                {"code": "not_a_registered_code", "table": "t", "column": "a"},
                "junk",
                good,
            ],
        },
    }
    assert route_summary(metrics).declines == (
        RouteDecline("t", "a", "shuffle", str(good["code"]), _summary_text(str(good["code"]))),
    )


def test_no_decline_means_empty() -> None:
    assert route_summary(None).declines == ()
    assert route_summary({"chunked_route": {"decline_records": []}}).declines == ()


# ---------------------------------------------------------------------------
# E5: executed_backends
# ---------------------------------------------------------------------------


def _chunked(tmp_path: Path, columns: list[dict[str, Any]], names: tuple[str, ...]) -> Any:
    case = Case(_dir(tmp_path, "k"), _table(60, *names), columns)
    return case.run(lane=True, **CHUNKED)


def test_arrow_only_columns_report_arrow_python(tmp_path: Path) -> None:
    columns: list[dict[str, Any]] = [
        {"name": "p", "strategy": "passthrough"},
        {"name": "r", "strategy": "redact"},
        {
            "name": "t",
            "strategy": "truncate",
            "provider_config": {"length": 3, "keep": "head"},
        },
    ]
    run = _chunked(tmp_path, columns, ("p", "r", "t"))
    assert route_summary(run.quality_metrics).executed_backends == ("arrow_python",)


@NEEDS_COMPANION
def test_a_hash_column_adds_the_companion(tmp_path: Path) -> None:
    columns = [
        {"name": "r", "strategy": "redact"},
        {"name": "h", "strategy": "hash", "namespace": "ns_h"},
    ]
    run = _chunked(tmp_path, columns, ("r", "h"))
    assert route_summary(run.quality_metrics).executed_backends == (
        "arrow_python",
        "rust_companion",
    )


def test_a_chunked_oracle_column_reports_pandas_oracle(tmp_path: Path) -> None:
    run = _chunked(tmp_path, [FAKER_DOB], ("x",))
    assert route_summary(run.quality_metrics).executed_backends == (FAKER_DRAW,)


def test_a_full_frame_decline_reports_the_adapter_backend_it_ran(tmp_path: Path) -> None:
    run = Case(_dir(tmp_path, "f"), _table(60, "x", "y"), [FAKER_DOB, {**SHUFFLE, "name": "y"}])
    got = route_summary(run.run(lane=True, **CHUNKED).quality_metrics)
    # No lane evidence, the adapter's own: the shuffle runs the oracle, the faker its draw kernel.
    assert got.executed_backends == tuple(sorted({"pandas_oracle", FAKER_DRAW}))
    assert got.declines  # the slice declined, so the decline is still reported


@NEEDS_COMPANION
def test_an_admitted_slice_reports_its_node_evidence(tmp_path: Path) -> None:
    run = Case(_dir(tmp_path, "a"), _table(30, "c", "r"), [HASH_C, {**REDACT_C, "name": "r"}]).run(
        lane=True
    )
    assert "unified_slice_activation" in run.quality_metrics
    got = route_summary(run.quality_metrics)
    assert got.executed_backends == ("arrow_python", "rust_companion")
    assert got.declines == ()


def _split(tmp_path: Path, small_rows: int) -> Any:
    big_cols = [support.hash_col("h", "ns_h")]
    small_cols = [{"name": "x", "strategy": "faker", "provider": "person_dob", **_DET}]
    cfg, sources = mt.build_job(
        tmp_path,
        {
            "big": (big_cols, _table(mt.BIG, "h")),
            "small": (small_cols, _table(small_rows, "x")),
        },
    )
    return run_pipeline(cfg, sources=sources, **mt.kw())


@NEEDS_COMPANION
def test_partial_split_adds_the_oracle_for_a_nonempty_full_frame_table(tmp_path: Path) -> None:
    run = _split(tmp_path, mt.SMALL)
    tables = {t["table"]: t for t in run.quality_metrics["auto_chunk"]["tables"]}
    assert tables["big"]["dispatched"] is True and tables["small"]["dispatched"] is False
    summary = route_summary(run.quality_metrics)
    assert summary.executed_backends == ("rust_companion", "rust_pool_select")
    assert "big" not in {d.table for d in summary.declines}  # big ran natively


@NEEDS_COMPANION
def test_partial_split_with_an_empty_small_table_stays_compiled_only(tmp_path: Path) -> None:
    run = _split(tmp_path, 0)
    tables = {t["table"]: t for t in run.quality_metrics["auto_chunk"]["tables"]}
    assert tables["small"]["dispatched"] is False and tables["small"]["source_rows"] == 0
    summary = route_summary(run.quality_metrics)
    assert summary.executed_backends == ("rust_companion",)
    assert "big" not in {d.table for d in summary.declines}


@pytest.mark.parametrize(
    ("rows", "expected"),
    # Compat pin changed (ROA E2 r4): an undispatched split table no longer reads as pandas.
    [(None, ()), (0, ()), (5, ())],
    ids=["unknown_rows", "empty", "nonempty"],
)
def test_split_table_source_rows_never_become_a_backend(
    rows: int | None, expected: tuple[str, ...]
) -> None:
    metrics = {
        "auto_chunk": {
            "lane": "dispatcher",
            "tables": [{"table": "s", "dispatched": False, "source_rows": rows}],
        }
    }
    assert route_summary(metrics).executed_backends == expected


def test_malformed_backend_entries_are_ignored() -> None:
    metrics = {
        "chunked_route": {"columns": [{"executed_backend": 3}, "junk", {"executed_backend": "x"}]},
        "unified_slice_activation": {"nodes": {"n": {"executed_backend": None}}},
    }
    assert route_summary(metrics).executed_backends == ("x",)


def test_no_evidence_means_empty_and_values_never_leak(tmp_path: Path) -> None:
    assert route_summary(None).executed_backends == ()
    run = _chunked(tmp_path, [FAKER_DOB], ("x",))
    assert SENTINEL not in json.dumps(repr(route_summary(run.quality_metrics)))


def test_malformed_columns_evidence_never_raises() -> None:
    good = {"code": "kernel_less_whole_column", "table": "t", "column": "a", "table_wide": False}
    for columns in (5, "junk", [[], {}, {"column": []}, {"column": {}}, 3]):
        metrics = {
            "chunked_route": {
                "columns": columns,
                "decline_records": [good],
                "executed_backend": 1,
            }
        }
        got = route_summary(metrics)
        assert [d.code for d in got.declines] == [good["code"]]
        assert got.declines[0].strategy is None
        assert got.executed_backends == ()
    assert route_summary({"auto_chunk": {"tables": 5}}).executed_backends == ()
    assert route_summary({"chunked_route": {"decline_records": 5}}).declines == ()


def test_a_natively_admitted_table_gets_no_entry_from_the_table_wide_slice_block() -> None:
    block = {
        "code": "slice_not_single_mask_table",
        "table": "big",
        "column": None,
        "table_wide": True,
        "strategy": None,
    }
    metrics = {
        "unified_slice_decline": block,
        "auto_chunk": {"tables": [{"table": "big", "dispatched": True, "source_rows": 40}]},
        "chunked_route_by_table": {
            "big": {"table": "big", "native_admitted": True, "decline_records": []}
        },
    }
    assert route_summary(metrics).declines == ()


def test_a_malformed_admitted_table_name_never_raises() -> None:
    block = {
        "code": "slice_not_single_mask_table",
        "table": "big",
        "column": None,
        "table_wide": True,
        "strategy": None,
    }
    for table in ([], {}, 5):
        metrics = {
            "unified_slice_decline": block,
            "chunked_route": {"table": table, "native_admitted": True, "decline_records": []},
        }
        assert [d.table for d in route_summary(metrics).declines] == ["big"]


def test_unhashable_evidence_scalars_never_raise() -> None:
    for bad in ([], {}):
        lane = {"chunked_route": {"native_admitted": True, "columns": [{"planned_backend": bad}]}}
        assert route_summary(lane).native_executed is False
    assert (
        route_summary({"auto_chunk": {"tables": 5}, "chunked_route_by_table": {"t": {}}}).declines
        == ()
    )
    assert (
        route_summary({"resources": {"out_of_core": {"applied": 5}}}).duckdb_threads_applied == ()
    )
    by_table = {"123": {"table": "123", "native_admitted": True, "columns": []}}
    for name in (123, [], {}):
        tables = [{"table": name, "dispatched": True}]
        metrics = {"auto_chunk": {"tables": tables}, "chunked_route_by_table": by_table}
        assert route_summary(metrics).native_executed is None


def test_a_table_the_chunked_lane_declined_without_records_keeps_the_slice_record() -> None:
    block = {
        "code": "slice_not_single_mask_table",
        "table": "big",
        "column": None,
        "table_wide": True,
        "strategy": None,
    }
    metrics = {"unified_slice_decline": block}
    assert [d.table for d in route_summary(metrics).declines] == ["big"]


def test_route_summary_keeps_its_new_fields_optional() -> None:
    import dataclasses

    fields = {f.name: f for f in dataclasses.fields(RouteSummary)}
    for name in ("declines", "executed_backends"):
        assert fields[name].default == ()
