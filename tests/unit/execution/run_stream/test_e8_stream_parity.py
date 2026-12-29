"""RUN-STREAM E8 STREAM-PARITY: the strict stream keeps what base `--chunked` keeps.

Plan: docs/plans/2026-11-25-run-stream.md rev 5.3, section 17.14 (C2, C3, C5, C9) and 17.15
(`stream_tables`). Each cell is one place where `run_pipeline(execution_mode="stream")` and the
base chunked run differ today, so a CLI that moves `--chunked` onto the strict stream does not
change an output byte, a schema or a refusal.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import _arrow_types, output_schema, reasons
from decoy_engine.execution import (
    _chunked_output_sink,
    run_mask_pipeline_chunked,
    run_pipeline,
    stream_precheck,
)
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.profile._readers import LazySource
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.acceptance._f06_support import ISO_DATE, column, config, validate
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution.run_stream import _support as rs


def _run(cfg: dict[str, Any], sources: dict[str, Any], sink: Any, **extra: Any) -> tuple[str, Any]:
    """`("ran", result)` or `("refused", error)`, so a cell asserts the outcome by name."""
    try:
        return "ran", rs.run_stream(cfg, sources, sink, **extra)
    except ExecutionError as exc:
        return "refused", exc


def _said(outcome: tuple[str, Any]) -> str:
    kind, value = outcome
    return f"{kind}: {getattr(value, 'code', '')} {getattr(value, 'message', '')}"


def _base_first_schema(cfg: dict[str, Any], path: Path, chunk: int) -> pa.Schema:
    """The schema of the first chunk base `--chunked` hands its writer."""
    pf = pq.ParquetFile(path)
    chunks = (pa.Table.from_batches([b]) for b in pf.iter_batches(batch_size=chunk))
    masked = run_mask_pipeline_chunked(
        cfg,
        chunks,
        table=support.TABLE,
        engine_version=rs.ENGINE_VERSION,
        source_schema=pf.schema_arrow,
    )
    return next(iter(masked)).schema


# -- C2: a large_string passthrough column keeps base's width ---------------------------------


def _wide_text_table(width: int) -> pa.Table:
    return pa.table(
        {
            "r": pa.array([f"v{i}" for i in range(10)], pa.string()),
            "p": pa.array([f"{'p' * width}{i}" for i in range(10)], pa.large_string()),
        }
    )


def test_large_string_passthrough_with_short_values_is_narrowed_as_base(tmp_path: Path) -> None:
    cfg, lazy = rs.single_table_job(tmp_path, _wide_text_table(1))
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(cfg, {support.TABLE: lazy}, sink, chunk_size_rows=4)
    assert outcome[0] == "ran", _said(outcome)
    want = _base_first_schema(cfg, tmp_path / "t.parquet", 4)
    got = pq.read_schema(target / "t.parquet")
    assert want.field("p").type == pa.string()
    assert got.field("p").type == pa.string()
    assert got.equals(want)


def test_large_string_stays_wide_when_a_value_needs_it_as_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A single value past the 32-bit offset limit cannot narrow, so base keeps `large_string`.
    monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", 8)
    cfg, lazy = rs.single_table_job(tmp_path, _wide_text_table(20))
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(cfg, {support.TABLE: lazy}, sink, chunk_size_rows=4)
    assert outcome[0] == "ran", _said(outcome)
    want = _base_first_schema(cfg, tmp_path / "t.parquet", 4)
    got = pq.read_schema(target / "t.parquet")
    assert want.field("p").type == pa.large_string()
    assert got.equals(want)


def test_a_plain_sink_run_keeps_the_source_text_width(tmp_path: Path) -> None:
    """Only a run that requires streaming follows base: an `auto` run with a sink keeps the
    source `large_string` field, as it did before E8."""
    cfg, lazy = rs.single_table_job(tmp_path, _wide_text_table(1))
    sink, target = rs.real_sink(tmp_path)
    run_pipeline(
        cfg,
        sources={support.TABLE: lazy},
        sink=sink,
        engine_version=rs.ENGINE_VERSION,
        chunk_size_rows=4,
        auto_chunk_threshold_rows=1,
    )
    assert pq.read_schema(target / "t.parquet").field("p").type == pa.large_string()


# -- C3: an empty source keeps the footer metadata base keeps ---------------------------------


def _pandas_authored_empty_table() -> pa.Table:
    schema = pa.schema(
        [
            pa.field("r", pa.string()),
            pa.field("p", pa.string(), metadata={b"owner": b"FIELD-NOTE-8314"}),
        ]
    )
    empty = pa.Table.from_pandas(pd.DataFrame({"r": [], "p": []}), schema=schema)
    return empty.replace_schema_metadata({**(empty.schema.metadata or {}), b"note": b"NOTE-8314"})


def test_empty_source_footer_metadata_goes_through_output_schema_as_base(tmp_path: Path) -> None:
    cfg, lazy = rs.single_table_job(tmp_path, _pandas_authored_empty_table())
    src = tmp_path / "t.parquet"
    source_meta = pq.read_schema(src).metadata or {}
    assert b"pandas" in source_meta and b"note" in source_meta  # the fixture carries both
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(cfg, {support.TABLE: lazy}, sink)
    assert outcome[0] == "ran", _said(outcome)
    got = pq.read_schema(target / "t.parquet")
    want = output_schema(pq.read_schema(src))  # what base `--chunked` hands its writer
    got_meta = got.metadata or {}
    assert got_meta.get(b"pandas") == (want.metadata or {}).get(b"pandas") is not None
    assert b"note" not in got_meta
    assert got.field("p").metadata is None


# -- C5: the strict route applies stream-capability checks, not auto-route preferences --------


def _fpe_join_group_job(tmp_path: Path) -> tuple[dict[str, Any], LazySource, pa.Table]:
    table = pa.table(
        {
            "phone": pa.array([f"{i:09d}" for i in range(40)]),
            "mobile": pa.array([f"{i + 7:09d}" for i in range(40)]),
        }
    )
    cols = [
        {
            "name": name,
            "strategy": "fpe",
            "namespace": "phone_ns",
            "provider_config": {"charset": "digits", "fpe_join_group": "phone_e164"},
        }
        for name in ("phone", "mobile")
    ]
    cfg, lazy = rs.single_table_job(tmp_path, table, cols)
    return cfg, lazy, table


def _streams_as_the_resident_run(
    tmp_path: Path, cfg: dict[str, Any], lazy: LazySource, table: pa.Table
) -> None:
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(cfg, {support.TABLE: lazy}, sink, chunk_size_rows=7)
    assert outcome[0] == "ran", _said(outcome)
    got = pq.read_table(target / "t.parquet")
    assert got.equals(rs.reference(cfg, table).cast(got.schema))


def test_fpe_join_group_streams_as_base_runs_it(tmp_path: Path) -> None:
    _streams_as_the_resident_run(tmp_path, *_fpe_join_group_job(tmp_path))


def test_a_when_predicate_streams_as_base_runs_it(tmp_path: Path) -> None:
    table = pa.table(
        {
            "val": pa.array([f"v{i}" for i in range(40)]),
            "amount": pa.array(range(40), pa.int64()),
        }
    )
    cols = [
        {"name": "val", "strategy": "hash", "namespace": "ns", "when": "amount > 3"},
        support.pass_col("amount"),
    ]
    cfg, lazy = rs.single_table_job(tmp_path, table, cols)
    _streams_as_the_resident_run(tmp_path, cfg, lazy, table)


def test_the_preference_vetoes_still_hold_under_auto(tmp_path: Path) -> None:
    """The same fpe job under `auto` stays on the full-frame route and keeps its warning."""
    cfg, _lazy, table = _fpe_join_group_job(tmp_path)
    result = run_pipeline(
        cfg,
        sources={support.TABLE: table},
        engine_version=rs.ENGINE_VERSION,
        chunk_size_rows=7,
        auto_chunk_threshold_rows=1,
    )
    assert result.quality_metrics["auto_chunk"]["mode"] == "full_frame"
    assert any(w.code == "fpe_join_group_active" for w in result.warnings)


def test_a_data_dependent_source_gate_still_refuses_a_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E8 drops the two named auto-route preferences only: a source whose output type would
    depend on the chunk (bucketize over a decimal column) is still refused."""
    table = pa.table(
        {"val": pa.array([1, None] * 10, pa.decimal128(5, 2)), "p": pa.array(range(20))}
    )
    cols = [
        {"name": "val", "strategy": "bucketize", "provider_config": {"width": 50}},
        support.pass_col("p"),
    ]
    cfg, lazy = rs.single_table_job(tmp_path, table, cols)
    sink, target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    kind, error = _run(cfg, {support.TABLE: lazy}, sink)
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert error.message == str(reasons.safe_reason_summary(error.code.namespace, error.code))
    assert len(declines) == 1 and "bucketize_source_not_null_free_numeric" in declines[0]
    assert sink.calls == [] and not target.exists()


@pytest.mark.parametrize("cells", [pa.int64(), pa.float64()], ids=str)
@pytest.mark.parametrize(
    "empty", [range(0, 9), range(0, 20, 3), range(20)], ids=["first", "some", "all"]
)
@pytest.mark.parametrize(
    ("strategy", "options"), [("bucketize", {"width": 50}), ("top_code", {"preset": "hipaa_age"})]
)
def test_a_number_column_with_empty_cells_streams_to_the_resident_file(
    tmp_path: Path, strategy: str, options: dict[str, Any], empty: range, cells: pa.DataType
) -> None:
    values = pa.array([None if i in empty else i * 7 for i in range(20)], cells)
    table = pa.table({"val": values, "p": pa.array(range(20))})
    cols = [
        {"name": "val", "strategy": strategy, "provider_config": options},
        support.pass_col("p"),
    ]
    cfg, lazy = rs.single_table_job(tmp_path, table, cols)
    sink, target = rs.real_sink(tmp_path)
    kind, result = _run(cfg, {support.TABLE: lazy}, sink, chunk_size_rows=4)
    assert kind == "ran", result
    written = pq.read_table(next(target.rglob("*.parquet")))
    resident = rs.reference(cfg, table)
    assert written.schema.field("val").type == resident.schema.field("val").type
    assert written.to_pydict() == resident.to_pydict()


# -- C9: one value-free precheck, called before profiling --------------------------------------


def _declared_job(tmp_path: Path) -> tuple[dict[str, Any], LazySource]:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"start": pa.array(["2020-01-02"] * 10)}), path)
    cols = [column("start", logical_type="date", parse_format=ISO_DATE, error_policy="null")]
    cfg = validate(config(cols, source_path=str(path), table=support.TABLE))
    cfg["sources"][support.TABLE]["format"] = "parquet"
    return cfg, LazySource(path)


def test_precheck_names_declared_casting_and_nothing_else(tmp_path: Path) -> None:
    declared, _ = _declared_job(tmp_path)
    (tmp_path / "plain").mkdir()
    plain, _lazy = rs.single_table_job(tmp_path / "plain", rs.two_column_table(3))
    assert stream_precheck(declared) == reasons.route.DECLARED_CASTING
    assert stream_precheck(plain) is None


def test_precheck_and_the_output_mode_decision_give_the_same_reason(tmp_path: Path) -> None:
    declared, _ = _declared_job(tmp_path)
    sink, _target = rs.engine_sink(tmp_path)
    mode, why = _chunked_output_sink.decide_output_mode(
        sink=sink,
        dispatcher_enabled=True,
        config=declared,
        fidelity_report=False,
        post_validation=False,
    )
    assert (mode, why) == ("resident", stream_precheck(declared))


def test_declared_casting_is_refused_before_the_source_is_profiled_or_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine.profile as profile

    cfg, lazy = _declared_job(tmp_path)
    profiled: list[str] = []
    real_profile = profile.profile_source

    def spy_profile(*args: Any, **kwargs: Any) -> Any:
        profiled.append("profile_source")
        return real_profile(*args, **kwargs)

    monkeypatch.setattr(profile, "profile_source", spy_profile)
    reads: list[str] = []
    for name in ("open_batches", "iter_batches", "to_table"):
        real = getattr(LazySource, name)

        def spy(src: Any, *args: Any, _real: Any = real, _name: str = name, **kw: Any) -> Any:
            reads.append(_name)
            return _real(src, *args, **kw)

        monkeypatch.setattr(LazySource, name, spy)
    sink, target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    kind, error = _run(cfg, {support.TABLE: lazy}, sink)
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert error.message == str(reasons.safe_reason_summary(error.code.namespace, error.code))
    assert len(declines) == 1 and reasons.route.DECLARED_CASTING in declines[0]
    assert profiled == [] and reads == []
    assert sink.calls == [] and not target.exists()


# -- stream_tables: only the listed tables are read, masked and handed to the sink -------------


def _two_tables(tmp_path: Path, rows: int = 12) -> tuple[dict[str, Any], dict[str, Any]]:
    cfg, resident = mt.build_job(
        tmp_path,
        {
            "a": (mt.std_columns("ns_a"), mt.string_table(rows, "a")),
            "b": (mt.std_columns("ns_b"), mt.string_table(rows, "b")),
        },
    )
    lazy = {n: LazySource(tmp_path / f"{n}.parquet") for n in resident}
    return cfg, {"resident": resident, "lazy": lazy}


def test_only_the_listed_table_streams_and_the_others_are_never_written(tmp_path: Path) -> None:
    cfg, srcs = _two_tables(tmp_path)
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(
        cfg, {"a": srcs["lazy"]["a"]}, sink, chunk_size_rows=5, stream_tables=frozenset({"a"})
    )
    assert outcome[0] == "ran", _said(outcome)
    tables = outcome[1].quality_metrics["auto_chunk"]["tables"]
    assert [(t["table"], t["dispatched"]) for t in tables] == [("a", True)]
    assert {c[1] for c in sink.calls if c[0] == "write_batches"} == {"a"}
    assert (target / "a.parquet").exists() and not (target / "b.parquet").exists()
    got = pq.read_table(target / "a.parquet")
    want = mt.single_reference(cfg, srcs["resident"], "a", **mt.off_kw()).outputs["a"]
    assert got.equals(want.cast(got.schema))
    assert rs.row_groups(target / "a.parquet") == rs.expected_groups(12, 5)


def test_a_narrowed_run_never_opens_an_unselected_source(tmp_path: Path) -> None:
    cfg, srcs = _two_tables(tmp_path)
    (tmp_path / "b.parquet").unlink()
    sink, target = rs.real_sink(tmp_path)
    outcome = _run(
        cfg, {"a": srcs["lazy"]["a"]}, sink, chunk_size_rows=5, stream_tables=frozenset({"a"})
    )
    assert outcome[0] == "ran", _said(outcome)
    assert (target / "a.parquet").exists() and not (target / "b.parquet").exists()


def test_profile_source_narrowed_never_prepares_an_unselected_descriptor(tmp_path: Path) -> None:
    from decoy_engine.profile import profile_source

    cfg, _ = _two_tables(tmp_path)
    (tmp_path / "b.parquet").unlink()
    profile = profile_source(cfg, seed=1, only_tables=frozenset({"a"}))
    assert [t.name for t in profile.tables] == ["a"]


def test_a_declaration_prepared_for_one_table_refuses_a_wider_profile(tmp_path: Path) -> None:
    from decoy_engine.profile import DeclarationRequest, prepare_declared_sources, profile_source

    cfg, _ = _two_tables(tmp_path)
    only_a = frozenset({"a"})
    declared = prepare_declared_sources(DeclarationRequest.for_descriptors(cfg, only_a))
    assert [
        t.name for t in profile_source(cfg, seed=1, declared=declared, only_tables=only_a).tables
    ] == ["a"]
    with pytest.raises(ValueError, match="declared"):
        profile_source(cfg, seed=1, declared=declared)
    with pytest.raises(ValueError, match="declared"):
        profile_source(cfg, seed=1, declared=declared, only_tables=frozenset({"a", "b"}))


def test_an_empty_selection_is_refused_before_any_source_is_read(tmp_path: Path) -> None:
    cfg, _ = _two_tables(tmp_path)
    (tmp_path / "b.parquet").unlink()
    sink, target = rs.real_sink(tmp_path)
    kind, error = _run(cfg, {}, sink, stream_tables=frozenset())
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert sink.calls == [] and not target.exists()


def test_admission_uses_the_full_config_so_an_unlisted_table_can_still_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, srcs = _two_tables(tmp_path)
    cfg["tables"][1]["columns"][0] = {"name": "h", "strategy": "shuffle", "namespace": "ns_b"}
    sink, target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    kind, error = _run(cfg, {"a": srcs["lazy"]["a"]}, sink, stream_tables=frozenset({"a"}))
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert error.message == str(reasons.safe_reason_summary(error.code.namespace, error.code))
    # The decline is the compatibility gate on unlisted `b`, not a missing source for it.
    assert len(declines) == 1
    assert "'b'" in declines[0] and "strategy_not_chunk_safe" in declines[0]
    assert "no source" not in declines[0]
    assert sink.calls == [] and not target.exists()


def test_a_listed_table_without_a_source_is_still_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, srcs = _two_tables(tmp_path)
    sink, target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    kind, error = _run(cfg, {"a": srcs["lazy"]["a"]}, sink, stream_tables=frozenset({"a", "b"}))
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert error.message == str(reasons.safe_reason_summary(error.code.namespace, error.code))
    assert declines == ["table 'b' cannot stream: no loaded source frame for table 'b'"]
    assert sink.calls == [] and not target.exists()


def test_a_targeted_fk_child_streams_without_its_targetless_parent(tmp_path: Path) -> None:
    # The engine's own sink class reads its staged files back at commit, so the key check must
    # skip a relationship whose parent is outside `stream_tables`.
    cfg, lazy, tables = rs.fk_job(tmp_path)
    sink, target = rs.engine_sink(tmp_path)
    outcome = _run(
        cfg,
        {"orders": lazy["orders"]},
        sink,
        chunk_size_rows=7,
        stream_tables=frozenset({"orders"}),
    )
    assert outcome[0] == "ran", _said(outcome)
    assert (target / "orders.parquet").exists() and not (target / "customers.parquet").exists()
    want = run_pipeline(
        cfg, sources=tables, engine_version=rs.ENGINE_VERSION, auto_chunk=False
    ).outputs["orders"]
    got = pq.read_table(target / "orders.parquet")
    assert got.equals(want.cast(got.schema))


def test_a_selected_parent_alone_still_refuses_duplicate_keys_before_commit(
    tmp_path: Path,
) -> None:
    # 17 distinct ids through a one-hex-digit token must collide (16 values at most). The key
    # check of the parent runs for a parent-only selection exactly as it does for a full run.
    cfg, lazy, _ = rs.fk_job(tmp_path, rows=17)
    for table in cfg["tables"]:
        table["columns"][0]["provider_config"] = {"truncate": 1}
    full_sink, full_target = rs.engine_sink(tmp_path, "full")
    with pytest.raises(PostScanBlockedError) as full:
        rs.run_stream(cfg, lazy, full_sink, chunk_size_rows=7)
    sink, target = rs.engine_sink(tmp_path, "narrow")
    with pytest.raises(PostScanBlockedError) as narrowed:
        rs.run_stream(
            cfg,
            {"customers": lazy["customers"]},
            sink,
            chunk_size_rows=7,
            stream_tables=frozenset({"customers"}),
        )
    assert str(narrowed.value) == str(full.value)
    assert not list(target.glob("*.parquet")) and not list(full_target.glob("*.parquet"))


def test_a_narrowed_run_does_not_take_the_out_of_core_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The out-of-core route masks every table of the job, so it cannot honour a narrower set:
    the run is refused rather than masking a table nobody listed."""
    cfg, lazy, _ = rs.fk_job(tmp_path, orphan_policy="preserve")
    sink, target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    kind, error = _run(cfg, {"orders": lazy["orders"]}, sink, stream_tables=frozenset({"orders"}))
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert error.message == str(reasons.safe_reason_summary(error.code.namespace, error.code))
    assert len(declines) == 1 and "stream_tables" in declines[0]
    assert sink.calls == [] and not target.exists()


@pytest.mark.parametrize(
    "tables",
    [frozenset({"nope"}), frozenset({"t", "nope"}), ["t"], {"t"}, "t", frozenset({1})],
    ids=["unknown", "partly-unknown", "list", "set", "str", "non-str-member"],
)
def test_a_bad_stream_tables_is_an_invalid_knob_before_any_read(
    tmp_path: Path, tables: Any
) -> None:
    cfg, lazy = rs.single_table_job(tmp_path, rs.two_column_table(5))
    sink, target = rs.real_sink(tmp_path)
    with pytest.raises(ExecutionError) as caught:
        rs.run_stream(cfg, {support.TABLE: lazy}, sink, stream_tables=tables)
    assert caught.value.code == reasons.runtime.INVALID_EXECUTION_KNOB
    assert sink.calls == [] and not target.exists()


def test_stream_tables_outside_a_stream_run_is_refused_not_ignored(tmp_path: Path) -> None:
    cfg, lazy = rs.single_table_job(tmp_path, rs.two_column_table(5))
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(
            cfg,
            sources={support.TABLE: lazy},
            engine_version=rs.ENGINE_VERSION,
            stream_tables=frozenset({support.TABLE}),
        )
    assert caught.value.code == reasons.runtime.INVALID_EXECUTION_KNOB


def test_an_empty_stream_tables_names_no_table_to_stream(tmp_path: Path) -> None:
    cfg, lazy = rs.single_table_job(tmp_path, rs.two_column_table(5))
    sink, target = rs.real_sink(tmp_path)
    kind, error = _run(cfg, {support.TABLE: lazy}, sink, stream_tables=frozenset())
    assert kind == "refused"
    assert error.code == reasons.runtime.STREAMING_UNAVAILABLE
    assert sink.calls == [] and not target.exists()


def test_classify_job_keeps_its_size_only_keyword() -> None:
    """`classify_job` is exported: `ignore_size_threshold` still means the size gate alone."""
    import inspect

    from decoy_engine.execution import classify_job

    params = inspect.signature(classify_job).parameters
    assert {"ignore_size_threshold", "stream_required"} <= set(params)
