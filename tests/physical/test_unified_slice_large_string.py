"""LARGE-STRING-CAST S3a: a targeted `large_string` column runs on the unified slice.

Plan: docs/plans/2026-12-04-large-string-cast-s3.md revision 4, acceptance tests AT-1 to AT-6.
The unified slice narrows every `large_string` column a string-domain rule targets to `string`
before it builds the pandas frame, so the table no longer declines with
`slice_frame_round_trip_mismatch`. The oracle for every comparison is the same job with
`unified_slice_enabled=False` on the original `large_string` source.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._unified_slice import DECLINE_KEY, QUALITY_METRICS_KEY
from decoy_engine.execution.native._companion_status import native_kernel_availability
from decoy_engine.execution.physical import _shadow_snapshot
from decoy_engine.execution.physical._shadow_coordinator import ShadowCoordinator
from decoy_engine.execution.pipeline import _text_boundary
from tests.native._chunked_entry_support import key_provider
from tests.unit.execution._auto_chunk_support import (
    TABLE,
    faker_col,
    hash_col,
    make_cfg,
    pass_col,
    redact_col,
    truncate_col,
    write_source,
)

N = 2000
_AVAIL = native_kernel_availability()
_NEEDS_COMPANION = pytest.mark.skipif(
    not (_AVAIL.crypto and _AVAIL.index and _AVAIL.fpe),
    reason="compiled decoy-engine-native companion unavailable",
)


def _text(i: int) -> str:
    return f"call 555-12{i % 90:02d} or user{i}@x.io"


def _date(i: int) -> str:
    return f"20{10 + i % 14:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}"


def _digits(i: int) -> str:
    return f"{100_000_000 + i * 7919 % 800_000_000}"


def _col(name: str, strategy: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


# strategy -> (column builder, cell value for row i). One row per strategy of plan section 5.1.
_CELLS: dict[str, tuple[Callable[[str], dict[str, Any]], Callable[[int], str]]] = {
    "redact": (redact_col, _text),
    "truncate": (truncate_col, _text),
    "text_redact": (lambda n: _col(n, "text_redact"), _text),
    "text_mask": (lambda n: _col(n, "text_mask"), _text),
    "hash": (hash_col, _text),
    "faker": (faker_col, _text),
    "categorical": (
        lambda n: _col(
            n,
            "categorical",
            namespace="ns_cat",
            deterministic=True,
            provider_config={"categories": ["red", "green", "blue"]},
        ),
        _text,
    ),
    "bucket_perturb": (
        lambda n: _col(
            n,
            "bucket_perturb",
            namespace="ns_bp",
            provider_config={"bucket": "month", "date_format": "%Y-%m-%d"},
        ),
        _date,
    ),
    "date_shift": (
        lambda n: _col(
            n, "date_shift", namespace="ns_ds", provider_config={"date_format": "%Y-%m-%d"}
        ),
        _date,
    ),
    "fpe": (
        lambda n: _col(n, "fpe", namespace="ns_fpe", provider_config={"charset": "digits"}),
        _digits,
    ),
}
_COMPANION_FREE = {"redact", "truncate", "text_redact", "text_mask"}
_STRATEGY_PARAMS = [
    pytest.param(s, marks=() if s in _COMPANION_FREE else _NEEDS_COMPANION, id=s) for s in _CELLS
]


def _values(strategy: str, kind: str) -> list[str | None]:
    cell = _CELLS[strategy][1]
    if kind == "all_null":
        return [None] * N
    if kind == "nulls":
        return [None if i % 7 == 0 else cell(i) for i in range(N)]
    return [cell(i) for i in range(N)]


def _source(strategy: str, kind: str = "plain") -> pa.Table:
    values = _values(strategy, kind)
    if kind == "multi_chunk":
        half = N // 2
        target = pa.chunked_array(
            [pa.array(values[:half], pa.large_string()), pa.array(values[half:], pa.large_string())]
        )
    else:
        target = pa.chunked_array([pa.array(values, pa.large_string())])
    return pa.table({"c": target, "p": pa.array(list(range(N)), pa.int64())})


def _run(tmp_path: Path, source: pa.Table, column: dict[str, Any], *, unified: bool) -> Any:
    sub = tmp_path / ("on" if unified else "off")
    sub.mkdir(exist_ok=True)
    path = write_source(source.replace_schema_metadata(None), sub / "t.parquet")
    return run_pipeline(
        make_cfg([column, pass_col("p")], path=path),
        sources={TABLE: source},
        engine_version="lsc-s3a",
        key_provider=key_provider(),
        auto_chunk=False,
        tuning=RunTuning(unified_slice=unified),
    )


def _assert_same_table(on: pa.Table, off: pa.Table) -> None:
    assert on.schema.equals(off.schema, check_metadata=True)
    assert on.equals(off, check_metadata=True)


# AT-1: every strategy of section 5.1 takes the unified route and equals the oracle.


@pytest.mark.parametrize("strategy", _STRATEGY_PARAMS)
def test_at1_each_strategy_admits_and_equals_the_oracle(tmp_path: Path, strategy: str) -> None:
    source = _source(strategy)
    column = _CELLS[strategy][0]("c")
    on = _run(tmp_path, source, column, unified=True)
    assert QUALITY_METRICS_KEY in on.quality_metrics, on.quality_metrics.get(DECLINE_KEY)
    off = _run(tmp_path, source, column, unified=False)
    assert QUALITY_METRICS_KEY not in off.quality_metrics
    _assert_same_table(on.outputs[TABLE], off.outputs[TABLE])
    assert on.outputs[TABLE].schema.field("c").type == pa.string()


# AT-2: nulls, a multi-chunk source, and an all-null target keep the oracle's output.


@pytest.mark.parametrize("kind", ["nulls", "multi_chunk", "all_null"])
@pytest.mark.parametrize("strategy", _STRATEGY_PARAMS)
def test_at2_edge_inputs_equal_the_oracle(tmp_path: Path, strategy: str, kind: str) -> None:
    source = _source(strategy, kind)
    column = _CELLS[strategy][0]("c")
    on = _run(tmp_path, source, column, unified=True)
    # The round-trip comparison skips an all-null column, so output equality alone could pass
    # through the fallback. The unified evidence must be present for every cell.
    assert QUALITY_METRICS_KEY in on.quality_metrics, on.quality_metrics.get(DECLINE_KEY)
    off = _run(tmp_path, source, column, unified=False)
    _assert_same_table(on.outputs[TABLE], off.outputs[TABLE])


@pytest.mark.parametrize(
    "strategy",
    [pytest.param(s, marks=_NEEDS_COMPANION, id=s) for s in ("date_shift", "bucket_perturb")],
)
def test_at2_empty_string_date_is_a_row_error_on_both_routes(
    tmp_path: Path, strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty string is a non-null, unparseable date: both routes raise the same row errors."""
    values = _values(strategy, "plain")
    values[3] = ""
    target = pa.array(values, pa.large_string())
    source = pa.table({"c": target, "p": pa.array(list(range(N)), pa.int64())})
    column = _CELLS[strategy][0]("c")
    ran: list[bool] = []
    real_run = ShadowCoordinator.run

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        ran.append(True)
        return real_run(self, *args, **kwargs)

    monkeypatch.setattr(ShadowCoordinator, "run", spy)
    with pytest.raises(RowErrorsFailedError) as on_exc:
        _run(tmp_path, source, column, unified=True)
    assert ran, "the coordinator never ran: the table declined before the unified route"
    ran.clear()
    with pytest.raises(RowErrorsFailedError) as off_exc:
        _run(tmp_path, source, column, unified=False)
    assert not ran
    assert on_exc.value.records == off_exc.value.records
    assert on_exc.value.records


# AT-3: the compiled binding, the resident gate and the snapshot all see `string`.


@_NEEDS_COMPANION
def test_at3_binding_resident_gate_and_snapshot_see_string(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, list[pa.DataType]] = {"binding": [], "resident": [], "snapshot": []}
    real_gate = admission.resident_contract_admission
    real_capture = _shadow_snapshot.capture_shadow_snapshot

    def gate(physical_plan: Any, *, source: pa.Table, **kwargs: Any) -> Any:
        seen["resident"].append(source.schema.field("c").type)
        for table in physical_plan.tables:
            for node in table.nodes:
                if node.execution is not None and "c" in node.execution.input_schema.names:
                    seen["binding"].append(node.execution.input_schema.field("c").type)
        return real_gate(physical_plan, source=source, **kwargs)

    def capture(sources: dict[str, pa.Table], *args: Any, **kwargs: Any) -> Any:
        seen["snapshot"].append(sources[TABLE].schema.field("c").type)
        return real_capture(sources, *args, **kwargs)

    monkeypatch.setattr(admission, "resident_contract_admission", gate)
    monkeypatch.setattr(_shadow_snapshot, "capture_shadow_snapshot", capture)
    column = _CELLS["hash"][0]("c")
    on = _run(tmp_path, _source("hash"), column, unified=True)
    assert QUALITY_METRICS_KEY in on.quality_metrics
    for place, types in seen.items():
        assert types, place
        assert set(types) == {pa.string()}, place


# AT-4: a narrowing failure falls back to the existing decline and the oracle.


def test_at4_narrowing_failure_declines_with_the_existing_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[pa.DataType] = []

    def refusing(array: pa.Array) -> pa.Array:
        calls.append(array.type)
        raise pa.ArrowInvalid("string would overflow 32-bit offsets")

    monkeypatch.setattr(_text_boundary, "narrow_text", refusing, raising=False)
    source = _source("redact")
    column = _CELLS["redact"][0]("c")
    on = _run(tmp_path, source, column, unified=True)
    assert calls, "the spy was not called: nothing narrowed the targeted column"
    assert set(calls) == {pa.large_string()}
    assert QUALITY_METRICS_KEY not in on.quality_metrics
    payload = on.quality_metrics[DECLINE_KEY]
    assert payload == {
        "code": "slice_frame_round_trip_mismatch",
        "table": TABLE,
        "column": None,
        "table_wide": True,
        "strategy": None,
    }
    json.dumps(payload)
    monkeypatch.undo()
    off = _run(tmp_path, source, column, unified=False)
    _assert_same_table(on.outputs[TABLE], off.outputs[TABLE])


def test_at4_a_fitting_array_really_narrows_with_equal_values() -> None:
    source = _source("redact")
    narrowed = _text_boundary.narrow_targeted_text(source, {"c"})
    assert narrowed.schema.field("c").type == pa.string()
    assert narrowed.column("c").to_pylist() == source.column("c").to_pylist()
    assert narrowed.column("p").equals(source.column("p"))
    assert source.schema.field("c").type == pa.large_string()


# AT-5: controls that pass before and after.


def test_at5a_an_untargeted_large_string_column_keeps_todays_behavior(tmp_path: Path) -> None:
    source = pa.table(
        {
            "c": pa.array([_text(i) for i in range(N)], pa.string()),
            "u": pa.array([_text(i) for i in range(N)], pa.large_string()),
        }
    )
    columns = [redact_col("c"), pass_col("u")]
    path = write_source(source.replace_schema_metadata(None), tmp_path / "t.parquet")
    results = [
        run_pipeline(
            make_cfg(columns, path=path),
            sources={TABLE: source},
            engine_version="lsc-s3a",
            key_provider=key_provider(),
            auto_chunk=False,
            tuning=RunTuning(unified_slice=flag),
        )
        for flag in (True, False)
    ]
    assert QUALITY_METRICS_KEY in results[0].quality_metrics
    on, off = (r.outputs[TABLE] for r in results)
    assert on.schema.field("u").type == off.schema.field("u").type
    assert on.column("u").to_pylist() == off.column("u").to_pylist()


def test_at5b_a_targeted_column_with_its_own_when_keeps_the_decline(tmp_path: Path) -> None:
    source = _source("redact")
    column = {**redact_col("c"), "when": "p > 5"}
    on = _run(tmp_path, source, column, unified=True)
    off = _run(tmp_path, source, column, unified=False)
    assert QUALITY_METRICS_KEY not in on.quality_metrics
    _assert_same_table(on.outputs[TABLE], off.outputs[TABLE])


# AT-6: the caller's inputs are never changed.


def test_at6_the_callers_sources_keep_the_original_table(tmp_path: Path) -> None:
    source = _source("redact")
    sources = {TABLE: source}
    path = write_source(source.replace_schema_metadata(None), tmp_path / "t.parquet")
    result = run_pipeline(
        make_cfg([redact_col("c"), pass_col("p")], path=path),
        sources=sources,
        engine_version="lsc-s3a",
        key_provider=key_provider(),
        auto_chunk=False,
        tuning=RunTuning(unified_slice=True),
    )
    assert QUALITY_METRICS_KEY in result.quality_metrics
    assert sources[TABLE] is source
    assert source.schema.field("c").type == pa.large_string()
    assert source.column("c").to_pylist() == _values("redact", "plain")


def test_at6_the_helper_returns_a_new_table_and_leaves_its_input() -> None:
    source = _source("redact")
    before = source.schema
    narrowed = _text_boundary.narrow_targeted_text(source, {"c"})
    assert narrowed is not source
    assert source.schema.equals(before)
    # Nothing to narrow: the very same object comes back.
    string_table = pa.table({"c": pa.array(["a"], pa.string())})
    assert _text_boundary.narrow_targeted_text(string_table, {"c"}) is string_table
    assert _text_boundary.narrow_targeted_text(source, set()) is source
