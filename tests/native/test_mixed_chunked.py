"""PER-COLUMN-ROUTING S1: native and Python columns of one table on the chunked lane."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._operator_registry import PANDAS_ORACLE
from decoy_engine.execution.native._chunked_entry import aggregate_chunked_route_evidence
from decoy_engine.execution.native._dispatch import (
    NativeRouteEvidence,
    run_native_or_oracle_chunked,
)
from decoy_engine.plan._errors import PlanCompileError
from tests._declared_schema import chunked_entry_kwargs
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    force_oracle,
    key_provider,
    make_config,
    passthrough,
    split,
    truncate,
)

pytestmark = NEEDS_COMPANION

_ROWS = 30


def _source() -> pa.Table:
    return pa.table(
        {
            "a": pa.array([f"user{i % 7}@x.com" for i in range(_ROWS)], pa.string()),
            "b": pa.array(
                [None if i % 5 == 3 else f"abcdef{i}" for i in range(_ROWS)], pa.string()
            ),
            "f": pa.array(["2020-03-15"] * _ROWS, pa.string()),
            "p": pa.array(range(_ROWS), pa.int64()),
        }
    )


def _columns(*extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [truncate("a", 5), truncate("b", 3), force_oracle("f"), passthrough("p"), *extra]


def _mixed(
    config: dict[str, Any], size: int = 7, entry: Any = run_mask_chunked
) -> tuple[pa.Table, list[Any], NativeRouteEvidence]:
    sink: list[Any] = []
    evidence: list[NativeRouteEvidence] = []
    out = list(
        entry(
            config,
            split(_source(), size),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            chunk_result_sink=sink,
            route_evidence_sink=evidence,
        )
    )
    return pa.concat_tables(out), sink, evidence[0]


def _oracle(config: dict[str, Any]) -> pa.Table:
    out = run_mask_pipeline_chunked(
        config,
        split(_source(), 7),
        table=TABLE,
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        **chunked_entry_kwargs(run_mask_pipeline_chunked, config, TABLE),
    )
    return pa.concat_tables(list(out))


def _with_f_passthrough(columns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [passthrough("f") if c["name"] == "f" else c for c in columns]


def test_mixed_table_values_equal_each_columns_reference() -> None:
    config = make_config(_columns())
    mixed, sink, decision = _mixed(config)
    assert decision.native_admitted
    assert {n.column: n.route for n in decision.node_routes}["f"] == "oracle"
    agg = aggregate_chunked_route_evidence(sink)
    assert agg["mixed"] is True
    backends = {c["column"]: c["executed_backend"] for c in agg["columns"]}
    assert backends["f"] == PANDAS_ORACLE
    assert backends["a"] != PANDAS_ORACLE and backends["b"] != PANDAS_ORACLE
    assert mixed.column_names == _source().column_names
    native_ref = _mixed(make_config(_with_f_passthrough(_columns())))[0]
    for name in ("a", "b", "p"):
        assert (
            mixed.column(name)
            .cast(native_ref.schema.field(name).type)
            .equals(native_ref.column(name))
        ), name
    oracle = _oracle(config)
    assert mixed.column("f").cast(oracle.schema.field("f").type).equals(oracle.column("f"))


def test_native_columns_of_a_table_with_a_python_column_report_native_evidence() -> None:
    """The behavior this slice adds: before it, one Python-only column sent the whole table to
    the oracle and every column reported `pandas_oracle`."""
    _, sink, decision = _mixed(make_config(_columns()))
    assert decision.native_admitted
    backends = {
        c["column"]: c["executed_backend"]
        for c in aggregate_chunked_route_evidence(sink)["columns"]
    }
    assert backends["f"] == PANDAS_ORACLE
    assert {backends[c] for c in ("a", "b", "p")} == {backends["a"]} != {PANDAS_ORACLE}


def test_same_values_for_any_chunk_size() -> None:
    config = make_config(_columns())
    small = _mixed(config, size=7)[0]
    large = _mixed(config, size=11)[0]
    for name in small.column_names:
        assert small.column(name).equals(large.column(name)), name


def test_legacy_entry_keeps_the_whole_table_on_the_oracle() -> None:
    config = make_config(_columns())
    sink: list[NativeRouteEvidence] = []
    list(
        run_native_or_oracle_chunked(
            config,
            split(_source(), 7),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            route_evidence_sink=sink,
        )
    )
    assert not sink[0].native_admitted


def test_both_lanes_move_drivers_through_the_one_function(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.execution.pipeline import _column_partition

    calls: list[int] = []
    real = _column_partition.group_drivers_into_python

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(_column_partition, "group_drivers_into_python", spy)
    _mixed(make_config(_columns()))
    assert calls


def _bucket(name: str) -> dict[str, Any]:
    from tests._column_shapes import INT_DECL

    return {
        "name": name,
        "strategy": "bucketize",
        "provider_config": {"width": 10, "format": "range"},
        **INT_DECL,
    }


def _bucket_source() -> pa.Table:
    return pa.table(
        {
            "a": pa.array([f"user{i}" for i in range(_ROWS)], pa.string()),
            "n": pa.array([str(i) if i != 15 else "oops-sentinel" for i in range(_ROWS)]),
        }
    )


def _routes(decision: NativeRouteEvidence) -> dict[str, str]:
    return {r.column: r.route for r in decision.node_routes}


def test_row_error_in_a_python_column_raises_before_the_chunk_is_yielded() -> None:
    """P14: the Python half keeps the fail-closed row-error contract; nothing is yielded for
    the failing chunk and the error names the column, never the value."""
    config = make_config([truncate("a", 3), _bucket("n")])
    yielded: list[pa.Table] = []
    evidence: list[NativeRouteEvidence] = []
    with pytest.raises(RowErrorsFailedError) as err:
        for out in run_mask_chunked(
            config,
            split(_bucket_source(), 7),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            route_evidence_sink=evidence,
        ):
            yielded.append(out)
    assert len(yielded) == 2  # chunks 0 and 1 are clean; chunk 2 holds row 15
    assert "oops-sentinel" not in str(err.value)
    assert {r.column for r in err.value.records} == {"n"}
    # The table ran mixed: `n` on the oracle, `a` native. A whole-oracle fallback fails here.
    assert evidence[0].native_admitted
    assert _routes(evidence[0]) == {"a": "native", "n": "oracle"}


def test_python_half_row_error_reports_a_diagnostics_only_chunk() -> None:
    """Item 1, Python-half direction: the failing chunk reaches the sink with its row errors
    and no rows, so no source value of any column is in it."""
    src = _bucket_source().set_column(
        0, "a", pa.array(["SENTINEL-A" + str(i) for i in range(_ROWS)])
    )
    sink: list[Any] = []
    with pytest.raises(RowErrorsFailedError):
        list(
            run_mask_chunked(
                make_config([truncate("a", 3), _bucket("n")]),
                split(src, 7),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                chunk_result_sink=sink,
            )
        )
    failing = [r for r in sink if r.row_errors]
    assert len(failing) == 1
    assert failing[0].outputs[TABLE].num_rows == 0
    assert "oops-sentinel" not in repr(failing[0])


def test_native_half_row_error_never_exposes_the_python_columns() -> None:
    """Item 1, native-half direction: a native `date_shift` format error fails the chunk before
    the Python half runs. The reported chunk holds no rows, so the Python column's source value
    cannot reach the sink."""
    from tests.native._chunked_date_shift_support import ds_col

    rows = 14
    src = pa.table(
        {
            "d": pa.array(["2020-03-15"] * 9 + ["not-a-date"] + ["2020-03-15"] * 4),
            "f": pa.array(["SENTINEL-F" + str(i) for i in range(rows)]),
        }
    )
    sink: list[Any] = []
    evidence: list[NativeRouteEvidence] = []
    with pytest.raises(RowErrorsFailedError):
        list(
            run_mask_chunked(
                make_config([ds_col("d"), force_oracle("f")]),
                split(src, 7),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                chunk_result_sink=sink,
                route_evidence_sink=evidence,
            )
        )
    assert _routes(evidence[0]) == {"d": "native", "f": "oracle"}
    failing = [r for r in sink if r.row_errors]
    assert len(failing) == 1
    assert failing[0].outputs[TABLE].num_rows == 0
    assert "SENTINEL" not in repr(failing[0])
    assert all("SENTINEL" not in repr(r.outputs[TABLE].to_pylist()) for r in sink)


def test_guard_column_in_native_half_still_checked_on_the_full_chunk() -> None:
    """P9 control: a native column absent from the Python sub-chunk does not trip a guard."""
    config = make_config(_columns())
    mixed, _, decision = _mixed(config, size=5)
    assert decision.native_admitted
    assert mixed.num_rows == _ROWS


def test_foreign_key_table_is_not_mixed() -> None:
    """P8: a table in a relationship never reaches the partition on the chunked lane; the FK
    gate refuses it first, as it does today."""
    parent = {"name": "parent", "columns": [passthrough("id")]}
    config = make_config(
        [passthrough("id"), truncate("b", 3), force_oracle("f")],
        extra_tables=[parent],
        relationships=[
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": TABLE, "columns": ["id"]}],
                "orphan_policy": "remap",
            }
        ],
    )
    with pytest.raises(PlanCompileError) as err:
        list(
            run_mask_chunked(
                config,
                split(_source().rename_columns(["id", "b", "f", "p"]), 7),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
            )
        )
    assert err.value.code == "chunked_fk_parent_strategy_not_self_mask_safe"


def _run_outcome(entry: Any, config: dict[str, Any], source: pa.Table, size: int = 7) -> Any:
    """The output table, or the refusal's code when the run raises."""
    try:
        kwargs = (
            chunked_entry_kwargs(entry, config, TABLE) if entry is run_mask_pipeline_chunked else {}
        )
        return pa.concat_tables(
            list(
                entry(
                    config,
                    split(source, size),
                    table=TABLE,
                    engine_version=ENGINE_VERSION,
                    key_provider=key_provider(),
                    **kwargs,
                )
            )
        )
    except Exception as exc:
        return getattr(exc, "code", type(exc).__name__)


def test_error_policy_gives_the_projection_outcome_of_the_oracle_route() -> None:
    """P15: the Python half never raises `undeclared_output_columns` for its own sub-table, and
    a source column no rule names is handled as the all-oracle route handles it."""
    gs = {"unconfigured_column_policy": "error"}
    config = make_config(_columns(), global_settings=gs)
    declared = _run_outcome(run_mask_chunked, config, _source())
    assert isinstance(declared, pa.Table)
    assert declared.column_names == _source().column_names
    extra = _source().append_column("u", pa.array(range(_ROWS), pa.int64()))
    assert _run_outcome(run_mask_chunked, config, extra) == _run_outcome(
        run_mask_pipeline_chunked, config, extra
    )


def _dgrn(name: str, anchor: str) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "windowed_date",
        "provider_config": {"anchor": anchor, "max_days": 10},
    }


def test_position_keyed_python_column_is_chunk_size_invariant_and_equals_the_oracle() -> None:
    """P13: the Python half gets the global row offset, so chunk size does not change values."""
    rows = 40
    source = pa.table(
        {
            "a": pa.array([f"user{i}" for i in range(rows)], pa.string()),
            "k": pa.array(["2020-03-15"] * rows, pa.string()),
            "v": pa.array(["2020-03-15"] * rows, pa.string()),
        }
    )
    config = make_config([truncate("a", 3), passthrough("k"), _dgrn("v", "k")])
    small = _run_outcome(run_mask_chunked, config, source, size=7)
    large = _run_outcome(run_mask_chunked, config, source, size=13)
    oracle = _run_outcome(run_mask_pipeline_chunked, config, source, size=7)
    evidence: list[NativeRouteEvidence] = []
    list(
        run_mask_chunked(
            config,
            split(source, 7),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            route_evidence_sink=evidence,
        )
    )
    # The table ran mixed: a whole-oracle fallback would make this test compare the oracle to itself.
    assert evidence[0].native_admitted
    assert _routes(evidence[0])["v"] == "oracle" and _routes(evidence[0])["a"] == "native"
    assert isinstance(small, pa.Table), small
    assert small.column("v").equals(large.column("v"))
    assert isinstance(oracle, pa.Table), oracle
    assert small.column("v").cast(oracle.schema.field("v").type).equals(oracle.column("v"))


def test_every_retry_keeps_its_decline_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4: a retry that moves another column to Python still reports why."""
    import dataclasses

    from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode, column_decline
    from decoy_engine.execution.native.chunked import _mixed_route

    real = _mixed_route.plan_native_route
    calls: list[int] = []

    def declining_first_pass(*args: Any, **kwargs: Any) -> Any:
        pre = real(*args, **kwargs)
        calls.append(1)
        if len(calls) > 1:
            return pre
        extra = column_decline(RouteDeclineCode.OTHER, TABLE, "b")
        evidence = dataclasses.replace(
            pre.evidence,
            native_admitted=False,
            decline_records=(*pre.evidence.decline_records, extra),
        )
        return dataclasses.replace(pre, evidence=evidence)

    monkeypatch.setattr(_mixed_route, "plan_native_route", declining_first_pass)
    _, _, decision = _mixed(make_config(_columns()))
    assert len(calls) == 2
    assert _routes(decision) == {"a": "native", "p": "native", "b": "oracle", "f": "oracle"}
    declined = [r.column for r in decision.decline_records]
    assert declined == ["f", "b"]
