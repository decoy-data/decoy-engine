"""A warning that counts cells reports the whole table's count on the chunked lane.

The chunked and the full-frame run of the same data report the same warnings with the same
totals, whatever the split of the counted cells over the chunks: none, one or many in a chunk,
and a chunk with no rows. Warnings without a count still come once, and the order is the order
in which the chunks first emit them.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ExecutionResult, run_mask_pipeline_chunked
from decoy_engine.execution._chunked import aggregate_chunk_warnings
from decoy_engine.execution._chunked_output_sink import OutputEvidenceAccumulator
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.execution.native import _dispatch, _fpe_ext
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.native._crypto_reference import reference_fpe
from decoy_engine.execution.native.chunked._mixed_route import merge_python_result

TABLE = "t"
ENGINE = "0.1.0"


def _config(columns: list[dict[str, Any]], path: str) -> dict[str, Any]:
    return {
        "global_settings": {"seed": 42},
        "sources": {TABLE: {"type": "file", "format": "parquet", "path": path}},
        "tables": [{"name": TABLE, "columns": columns}],
    }


# Four chunks: no counted cell, one, many, and a chunk with no rows.
def _chunks(plain: list[Any], counted: list[Any], extra: dict[str, list[Any]] | None = None):
    rows = [
        [plain[0], plain[1], plain[0]],
        [plain[0], counted[0], plain[1]],
        [counted[1], counted[2], counted[0], plain[1]],
        [],
    ]
    out = []
    for values in rows:
        data = {"v": pa.array(values, pa.int64() if isinstance(plain[0], int) else pa.string())}
        for name, pool in (extra or {}).items():
            data[name] = pa.array([pool[i % len(pool)] for i in range(len(values))], pa.string())
        out.append(pa.table(data))
    return out


CASES: dict[str, tuple[dict[str, Any], list[Any], list[Any], str, dict[str, list[Any]]]] = {
    "email_mask": (
        {"strategy": "email_mask", "namespace": "n", "provider_config": {"keep": "domain"}},
        ["a@x.example", "b@y.example"],
        ["nobody", "x@", "@y"],
        "email_mask_malformed_values",
        {},
    ),
    "ip_prefix": (
        {
            "strategy": "ip_prefix",
            "namespace": "n",
            "provider_config": {"keep_bits_v4": 16, "keep_bits_v6": 48},
        },
        ["10.0.0.1", "192.168.1.20"],
        ["nobody", "1.2.3", "300.1.1.1"],
        "ip_prefix_malformed_values",
        {},
    ),
    "top_code": (
        {
            "strategy": "top_code",
            "provider_config": {"cap": 89, "over_label": "90+", "floor": 10, "under_label": "u"},
        },
        [20, 30],
        [95, 101, 3],
        "top_code_generalized",
        {},
    ),
    "date_shift_group": (
        {
            "strategy": "date_shift",
            "namespace": "n",
            "provider_config": {
                "min_days": -5,
                "max_days": 5,
                "group_by": "g",
                "date_format": "%Y-%m-%d",
            },
        },
        ["2020-01-02", "2021-03-04"],
        ["2020-05-05", "2020-06-06", "2020-07-07"],
        "date_shift_group_value_empty",
        {},
    ),
    "fpe_partial": (
        {"strategy": "fpe", "namespace": "n", "provider_config": {"charset": "digits"}},
        ["123456789", "987654321"],
        ["M000000001", "M000000002", "M000000003"],
        "fpe_partial_plaintext_disclosure",
        {},
    ),
    "text_mask": (
        {
            "strategy": "text_mask",
            "namespace": "n",
            "provider_config": {"sub_floor_span": "redact", "unmatched_span_policy": "passthrough"},
        },
        ["hello", "world"],
        ["zip 12345", "zip 23456 and 34567", "ssn 123-45-6789 zip 45678"],
        "text_mask_sub_floor_span_handled",
        {},
    ),
}


def _case(name: str) -> tuple[dict[str, Any], list[pa.Table], str]:
    column, plain, counted, code, _ = CASES[name]
    column = {"name": "v", **column}
    extra = None
    chunks = _chunks(plain, counted, extra)
    if name == "date_shift_group":
        # The group value is empty exactly on the rows that hold a "counted" value.
        chunks = [
            c.append_column(
                "g",
                pa.array(
                    ["" if v in counted else "k" for v in c.column("v").to_pylist()], pa.string()
                ),
            )
            for c in chunks
        ]
    columns = [column]
    if "g" in chunks[0].column_names:
        columns.append({"name": "g", "strategy": "passthrough"})
    return columns, chunks, code


def _run_both(columns: list[dict[str, Any]], chunks: list[pa.Table], tmp_path: Any):
    table = pa.concat_tables(chunks)
    path = str(tmp_path / "source.parquet")
    pq.write_table(table, path)
    config = _config(columns, path)
    full = run_pipeline(config, sources={TABLE: table}, engine_version=ENGINE, auto_chunk=False)
    sink: list[Any] = []
    out = list(
        run_mask_pipeline_chunked(
            config,
            list(chunks),
            table=TABLE,
            engine_version=ENGINE,
            source_schema=table.schema,
            chunk_result_sink=sink,
        )
    )
    return full, out, sink


def _streamed(sink: list[Any]) -> tuple[Any, ...]:
    accumulator = OutputEvidenceAccumulator()
    for result in sink:
        accumulator.append(result)
    return accumulator.warnings()


@pytest.mark.parametrize("name", list(CASES))
def test_chunked_reports_the_full_frame_warnings_and_totals(name: str, tmp_path: Any) -> None:
    columns, chunks, code = _case(name)
    full, out, sink = _run_both(columns, chunks, tmp_path)
    assert [w.code for w in full.warnings if w.code == code] == [code]
    assert aggregate_chunk_warnings(sink) == full.warnings
    assert _streamed(sink) == full.warnings
    # Folding changes the report only.
    joined = pa.concat_tables([t for t in out if t.num_rows])
    assert joined.column("v").to_pylist() == full.outputs[TABLE].column("v").to_pylist()


def test_the_totals_are_those_of_every_counted_cell(tmp_path: Any) -> None:
    columns, chunks, _ = _case("email_mask")
    _, _, sink = _run_both(columns, chunks, tmp_path)
    (warning,) = aggregate_chunk_warnings(sink)
    assert warning.detail == {"malformed_count": 4}


def test_an_fpe_total_counts_the_chunks_that_warn_about_nothing(tmp_path: Any) -> None:
    columns, chunks, _ = _case("fpe_partial")
    _, _, sink = _run_both(columns, chunks, tmp_path)
    (warning,) = aggregate_chunk_warnings(sink)
    assert (warning.detail["affected_values"], warning.detail["total_values"]) == (4, 10)


def test_the_text_mask_breakdown_adds_up_per_detector(tmp_path: Any) -> None:
    columns, chunks, _ = _case("text_mask")
    full, _, sink = _run_both(columns, chunks, tmp_path)
    (warning,) = aggregate_chunk_warnings(sink)
    (expected,) = full.warnings
    assert warning.detail["by_detector"] == expected.detail["by_detector"]
    by_detector = dict(p.split("=") for p in expected.detail["by_detector"].split(", "))
    assert {k: warning.detail[f"handled_{k}"] for k in by_detector} == {
        k: int(v) for k, v in by_detector.items()
    }
    assert warning.detail["total"] == sum(int(v) for v in by_detector.values())


def test_the_auto_chunk_lane_reports_the_full_frame_warnings(tmp_path: Any) -> None:
    columns, chunks, _ = _case("fpe_partial")
    table = pa.concat_tables(chunks)
    path = str(tmp_path / "source.parquet")
    pq.write_table(table, path)
    config = _config(columns, path)
    common: dict[str, Any] = {"sources": {TABLE: table}, "engine_version": ENGINE}
    full = run_pipeline(config, auto_chunk=False, **common)
    chunked = run_pipeline(config, auto_chunk_threshold_rows=1, chunk_size_rows=3, **common)
    assert "auto_chunk" in chunked.quality_metrics
    assert chunked.warnings == full.warnings


def test_equal_warnings_without_a_count_come_once_in_first_emission_order(tmp_path: Any) -> None:
    columns = [
        {
            "name": "v",
            "strategy": "fpe",
            "namespace": "n",
            "provider_config": {"charset": "digits", "fpe_join_group": "g1"},
        }
    ]
    columns.append({**columns[0], "name": "w"})
    chunks = [
        c.append_column("w", c.column("v"))
        for c in _chunks(["123456789", "987654321"], ["M000000001", "M000000002", "M000000003"])
    ]
    full, _, sink = _run_both(columns, chunks, tmp_path)
    merged = aggregate_chunk_warnings(sink)
    # The first chunk holds no counted cell, so both join warnings come first.
    assert [(w.code, w.column) for w in merged] == [
        ("fpe_join_group_active", "v"),
        ("fpe_join_group_active", "w"),
        ("fpe_partial_plaintext_disclosure", "v"),
        ("fpe_partial_plaintext_disclosure", "w"),
    ]
    key = lambda w: (w.code, w.column)
    assert sorted(merged, key=key) == sorted(full.warnings, key=key)


def test_the_native_leg_counts_the_checked_values(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The reference kernel stands in for the compiled one, so the native leg runs anywhere.
    reference = reference_fpe()

    class Kernel:
        def run(self, values: Any, *, forward: bool, native_threads: Any, **kwargs: Any) -> Any:
            assert forward
            return reference.encrypt_batch(values, **kwargs)

    for module in (_dispatch, _fpe_ext):
        monkeypatch.setattr(module, "load_compiled_fpe_kernel", Kernel)
    columns, chunks, _ = _case("fpe_partial")
    table = pa.concat_tables(chunks)
    path = str(tmp_path / "source.parquet")
    pq.write_table(table, path)
    sink: list[Any] = []
    evidence: list[Any] = []
    list(
        run_mask_chunked(
            _config(columns, path),
            list(chunks),
            table=TABLE,
            engine_version=ENGINE,
            chunk_result_sink=sink,
            route_evidence_sink=evidence,
        )
    )
    assert evidence[0].native_admitted, evidence[0].reroute_reason
    (warning,) = aggregate_chunk_warnings(sink)
    assert (warning.detail["affected_values"], warning.detail["total_values"]) == (4, 10)


def test_the_two_halves_of_a_split_chunk_keep_both_columns_checked_values() -> None:
    native = ExecutionResult(outputs={}, quality_metrics={"checked_values": {"a": 3}})
    python = ExecutionResult(outputs={}, quality_metrics={"checked_values": {"b": 4}})
    merged = merge_python_result(native, python)
    assert merged.quality_metrics["checked_values"] == {"a": 3, "b": 4}
