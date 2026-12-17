"""PER-COLUMN-ROUTING S1: native and Python columns of one table on the chunked lane."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._chunked_output_sink import OutputEvidenceAccumulator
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
    force_whole_oracle,
    hash_col,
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
    by_column = {c["column"]: c for c in agg["columns"]}
    assert "executed_backend" not in by_column["p"], "a passthrough column did no work"
    backends = {name: by_column[name]["executed_backend"] for name in ("a", "b", "f")}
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
    by_column = {c["column"]: c for c in aggregate_chunked_route_evidence(sink)["columns"]}
    assert "executed_backend" not in by_column["p"], "a passthrough column did no work"
    backends = {name: by_column[name]["executed_backend"] for name in ("a", "b", "f")}
    assert backends["f"] == PANDAS_ORACLE
    assert {backends[c] for c in ("a", "b")} == {backends["a"]} != {PANDAS_ORACLE}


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
    """Each column's route, with every native kind (kernel or pool) reported as `native`."""
    return {r.column: "oracle" if r.route == "oracle" else "native" for r in decision.node_routes}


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
    if _routes(evidence[0])["d"] != "native":
        pytest.skip("this companion has no date_shift kernel, so the error is not a native one")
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


def _no_source_label(table: pa.Table, label: str) -> bool:
    """True when no column of `table` holds `label`, not even in a dictionary it still owns."""
    for column in table.columns:
        for chunk in column.chunks:
            held = chunk.dictionary.to_pylist() if isinstance(chunk, pa.DictionaryArray) else []
            if label in held or label in chunk.to_pylist():
                return False
    return True


def test_a_diagnostic_chunk_owns_no_dictionary_or_buffer_of_its_source() -> None:
    """A zero-length slice keeps the source dictionary, so the labels stay readable. The
    diagnostic is built from the schema alone."""
    from decoy_engine.execution.native.chunked._mixed_route import diagnostic_chunk

    masked = pa.table(
        {
            "d": pa.array(["a", "b", "c"]),
            "f": pa.array(["SENTINEL-F0", "SENTINEL-F1", "SENTINEL-F0"]).dictionary_encode(),
        }
    )
    assert not _no_source_label(masked.slice(0, 0), "SENTINEL-F0")  # why a slice is not enough
    diagnostic = diagnostic_chunk(masked)
    assert diagnostic.schema.equals(masked.schema)
    assert diagnostic.num_rows == 0
    assert _no_source_label(diagnostic, "SENTINEL-F0")


def test_the_failing_chunk_of_a_dictionary_table_reaches_the_sink_without_its_labels() -> None:
    """End to end: a Python column that arrives dictionary-encoded rides through the native half
    with its source dictionary, and a native sibling's row error fails the chunk."""
    from tests.native._chunked_date_shift_support import ds_col

    src = pa.table(
        {
            "d": pa.array(["2020-03-15"] * 9 + ["not-a-date"] + ["2020-03-15"] * 4),
            "f": pa.array(["SENTINEL-F" + str(i % 3) for i in range(14)]).dictionary_encode(),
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
    if _routes(evidence[0]) != {"d": "native", "f": "oracle"}:
        pytest.skip("this companion cannot admit the native half of a dictionary table")
    failing = [r for r in sink if r.row_errors]
    assert len(failing) == 1
    diagnostic = failing[0].outputs[TABLE]
    assert diagnostic.num_rows == 0
    assert _no_source_label(diagnostic, "SENTINEL-F0")


@pytest.mark.serial
def test_python_columns_report_their_timings_and_preserved_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run card of a mixed table says what the whole-oracle run card says for a Python
    column: its elapsed time and the rows it preserved."""
    from tests.native._chunked_date_shift_support import ds_col

    far = "9999-12-31"
    dates = ["2020-03-15", far, "2020-04-01", "2020-05-05"] * 3
    src = pa.table(
        {
            "d": pa.array(dates, pa.large_string()),
            "s": pa.array([f"value{i}" for i in range(len(dates))]),
        }
    )
    d = ds_col("d")
    d["provider_config"]["preserve_values"] = [far]
    config = make_config([d, truncate("s", 3)])

    def evidence() -> dict[str, Any]:
        sink: list[Any] = []
        list(
            run_mask_chunked(
                config,
                split(src, 5),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                chunk_result_sink=sink,
            )
        )
        agg = aggregate_chunked_route_evidence(sink)
        streamed = OutputEvidenceAccumulator()
        for result in sink:
            streamed.append(result)
        assert streamed.route_evidence() == agg
        return {"agg": agg, "cols": {c["column"]: c for c in agg["columns"]}}

    mixed = evidence()
    assert mixed["agg"]["mixed"] is True
    assert mixed["cols"]["d"]["preserved_rows"] == 3
    assert mixed["cols"]["d"]["elapsed_ms"] > 0
    force_whole_oracle(monkeypatch)
    whole = evidence()
    assert "mixed" not in whole["agg"]
    assert whole["cols"]["d"]["preserved_rows"] == mixed["cols"]["d"]["preserved_rows"]
    assert whole["cols"]["d"]["elapsed_ms"] > 0


def test_a_native_hash_of_an_int64_column_keeps_its_string_type_in_a_mixed_table() -> None:
    config = make_config([*_columns()[:3], hash_col("p")])
    expected = _oracle(config)
    mixed, _, decision = _mixed(config)
    routes = {n.column: n.route for n in decision.node_routes}
    assert routes["f"] == "oracle" and routes["p"] != "oracle"
    assert _source().schema.field("p").type == pa.int64()
    assert not pa.types.is_integer(mixed.schema.field("p").type)
    assert mixed.schema.field("p").type == expected.schema.field("p").type
    assert mixed.column("p").equals(expected.column("p"))
