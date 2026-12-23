"""ROA E2: the label and the native view come from one engine function each.

Plan: docs/plans/2026-12-14-route-output-agree.md, slice E2, route x backend table. Each row
builds the evidence a writer of that route leaves in `quality_metrics` and reads the answer from
`route_summary`. Q2 option A (backend vocabulary) is the shipped rule. The option B column stays
as data: switching options changes `NATIVE_STATE_VOCABULARY` and nothing else.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.execution.pipeline import _route_plan as rp
from decoy_engine.execution.pipeline import route_summary
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution import _r3_scenarios as sc
from tests.unit.execution.pipeline.test_route_plan import _generate_and_mask, _run, _single_chunked

NATIVE = "rust_companion"
ARROW = "arrow_python"
PYTHON = "pandas_oracle"


def _cols(*backends: str) -> list[dict[str, Any]]:
    return [
        {"column": f"c{i}", "strategy": "x", "planned_backend": b, "executed_backend": b}
        for i, b in enumerate(backends)
    ]


def _full_frame_slice(*backends: str) -> dict[str, Any]:
    return {
        "execution": {"execution_mode": "full_frame", "route_reason": "single_table"},
        "unified_slice_activation": {"nodes": {f"n{i}": c for i, c in enumerate(_cols(*backends))}},
    }


def _legacy(*backends: str) -> dict[str, Any]:
    return {
        "execution": {"execution_mode": "full_frame", "route_reason": "single_table"},
        "full_frame_backends": {"columns": _cols(*backends)},
    }


def _chunked(*backends: str) -> dict[str, Any]:
    return {
        "execution": {"execution_mode": "full_frame", "route_reason": "single_table"},
        "auto_chunk": {"lane": "dispatcher", "lane_reason": None},
        "chunked_route": {"table": "t", "native_admitted": True, "columns": _cols(*backends)},
    }


def _bounded(route: str, *backends: str) -> dict[str, Any]:
    key = f"{'sequential' if route == 'sequential' else 'out_of_core'}_hash"
    entries = [
        {"table": "t", "column": f"c{i}", "executed_backend": b} for i, b in enumerate(backends)
    ]
    return {"execution": {"execution_mode": route, "route_reason": "fk"}, key: entries}


def _mixed_route(*backends: str) -> dict[str, Any]:
    return {
        "execution": {"execution_mode": "mixed", "route_reason": "mixed_generate_mask_chunked"},
        "unified_slice_activation": {"nodes": {f"n{i}": c for i, c in enumerate(_cols(*backends))}},
    }


def _none(route: str) -> dict[str, Any]:
    return {"execution": {"execution_mode": route, "route_reason": "x"}}


# (id, metrics, label, applicable, state A, state B)
ROWS = [
    (
        "ff-slice-compiled",
        _full_frame_slice(NATIVE),
        "full_frame (native)",
        True,
        "native",
        "native",
    ),
    (
        "ff-slice-arrow",
        _full_frame_slice(ARROW),
        "full_frame (arrow)",
        True,
        "arrow",
        "unified_slice",
    ),
    ("ff-legacy", _legacy(PYTHON), "full_frame (python)", True, "python", "pandas"),
    ("chunked-compiled", _chunked(NATIVE), "chunked (native)", True, "native", "native"),
    ("chunked-arrow", _chunked(ARROW), "chunked (arrow)", True, "arrow", "pandas"),
    ("chunked-mixed", _chunked(NATIVE, PYTHON), "chunked (mixed)", True, "mixed", "native"),
    (
        "sequential-compiled",
        _bounded("sequential", NATIVE),
        "sequential (native)",
        True,
        "native",
        "native",
    ),
    (
        "sequential-arrow",
        _bounded("sequential", ARROW),
        "sequential (arrow)",
        True,
        "arrow",
        "pandas",
    ),
    (
        "ooc-python",
        _bounded("out_of_core", PYTHON),
        "out_of_core (python)",
        True,
        "python",
        "pandas",
    ),
    ("mixed-mixed", _mixed_route(NATIVE, PYTHON), "mixed (mixed)", True, "mixed", "native"),
    ("none-full-frame", _none("full_frame"), "full_frame", False, None, None),
    ("none-sequential", _none("sequential"), "sequential (not observed)", None, None, None),
]
IDS = [r[0] for r in ROWS]


@pytest.mark.parametrize(("metrics", "label"), [(r[1], r[2]) for r in ROWS], ids=IDS)
def test_the_label_is_route_and_executed_backend(metrics: dict[str, Any], label: str) -> None:
    assert route_summary(metrics).label == label


@pytest.mark.parametrize(
    ("metrics", "applicable", "state"), [(r[1], r[3], r[4]) for r in ROWS], ids=IDS
)
def test_the_native_view_under_the_backend_vocabulary(
    metrics: dict[str, Any], applicable: bool, state: str | None
) -> None:
    summary = route_summary(metrics)
    assert (summary.native_applicable, summary.native_state) == (applicable, state)
    assert summary.native_applicable is (
        None if summary.backend_mix == "not_observed" else summary.backend_mix is not None
    )


@pytest.mark.parametrize(("metrics", "state"), [(r[1], r[5]) for r in ROWS], ids=IDS)
def test_the_native_view_under_the_legacy_vocabulary(
    monkeypatch: pytest.MonkeyPatch, metrics: dict[str, Any], state: str | None
) -> None:
    monkeypatch.setattr(rp, "NATIVE_STATE_VOCABULARY", "legacy")
    assert route_summary(metrics).native_state == state


def test_a_transition_names_both_routes_in_the_label() -> None:
    metrics = _legacy(PYTHON)
    metrics["execution"]["route_reason"] = "mixed_runtime_declined:generation-shape-unsupported"
    metrics["route_plan"] = {
        "job_type": "both",
        "route": "mixed",
        "route_reason": "mixed_generate_mask_chunked",
        "lane": None,
        "transitions": [
            {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"}
        ],
    }
    summary = route_summary(metrics)
    assert summary.label == "full_frame (python), planned mixed: mixed_runtime_declined"
    assert summary.planned_route == "mixed"
    assert summary.planned_reason_code == "mixed_generate_mask_chunked"
    assert summary.transitions == (
        {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"},
    )
    assert summary.route == "full_frame"


def test_the_label_route_is_the_run_record_route() -> None:
    from decoy_engine.run_result._build import _route as run_record_route

    for metrics in (_chunked(NATIVE), _full_frame_slice(NATIVE), _bounded("sequential", ARROW)):
        view = route_summary(metrics)
        assert view.label is not None
        assert view.label.split(" ")[0] == run_record_route(view, False, None, None).execution_mode


def test_the_label_never_infers_a_backend_from_a_missing_block() -> None:
    assert route_summary(_none("full_frame")).label == "full_frame"
    assert route_summary({}).label == "unknown"


def test_a_declaration_only_run_has_no_native_view() -> None:
    metrics = _bounded("sequential")
    metrics["sequential_hash"] = [
        {
            "table": "t",
            "column": "k",
            "executed_backend": "python_scalar",
            "path": "fk_key_declined",
        }
    ]
    summary = route_summary(metrics)
    assert (summary.native_applicable, summary.native_state, summary.label) == (
        None,
        None,
        "sequential (not observed)",
    )


def test_a_planned_route_is_absent_without_a_route_plan_block() -> None:
    summary = route_summary(_chunked(NATIVE))
    assert (summary.planned_route, summary.planned_reason_code, summary.lane) == (None, None, None)
    assert summary.transitions == ()


def test_the_lane_is_the_planned_lane() -> None:
    metrics = _chunked(NATIVE)
    metrics["route_plan"] = {
        "job_type": "mask",
        "route": "full_frame",
        "route_reason": "single_table",
        "lane": "chunked",
        "transitions": [],
    }
    summary = route_summary(metrics)
    assert (summary.lane, summary.planned_route) == ("chunked", "chunked")


# -- real runs: the legacy full-frame path writes its own backend evidence ----------------------


def _tables(tmp_path: Path, rows: dict[str, int]) -> tuple[dict[str, Any], dict[str, Any]]:
    specs = {
        name: (
            [support.redact_col("r")],
            pa.table({"r": pa.array([f"{name}{i}" for i in range(n)], pa.string())}),
        )
        for name, n in rows.items()
    }
    return mt.build_job(tmp_path, specs)


def _metrics_of(cfg: dict[str, Any], sources: Any, **kw: Any) -> dict[str, Any]:
    result, _ = _run(cfg, sources, **mt.kw(native_threads=1, **kw))
    metrics: dict[str, Any] = result.quality_metrics
    return metrics


def _evidence(metrics: dict[str, Any]) -> dict[tuple[str, str], str]:
    block = metrics["full_frame_backends"]
    assert set(block) == {"columns"}
    return {(c["table"], c["column"]): c["executed_backend"] for c in block["columns"]}


def test_a_legacy_full_frame_run_records_the_backend_it_ran(tmp_path: Path) -> None:
    cfg, sources = _tables(tmp_path, {"a": mt.SMALL, "b": mt.SMALL, "c": mt.SMALL})
    metrics = _metrics_of(cfg, sources)
    assert _evidence(metrics) == {(t, "r"): "pandas_oracle" for t in "abc"}
    summary = route_summary(metrics)
    assert (summary.backend_mix, summary.label) == ("python", "full_frame (python)")
    assert (summary.native_applicable, summary.native_state) == (True, "python")


def test_a_partial_split_records_only_the_whole_frame_group(tmp_path: Path) -> None:
    cfg, sources = _tables(tmp_path, {"a": mt.BIG, "b": mt.SMALL})
    metrics = _metrics_of(cfg, sources)
    assert metrics["auto_chunk"]["tables"]  # a split ran
    assert _evidence(metrics) == {("b", "r"): "pandas_oracle"}


def test_a_fully_dispatched_split_has_no_full_frame_evidence(tmp_path: Path) -> None:
    cfg, sources = _tables(tmp_path, {n: mt.BIG for n in "abc"})
    assert "full_frame_backends" not in _metrics_of(cfg, sources)


def test_a_single_table_lane_has_no_full_frame_evidence(tmp_path: Path) -> None:
    metrics = _single_chunked(tmp_path)[0].quality_metrics
    assert "full_frame_backends" not in metrics
    # The legacy lane masks every column on pandas, so the backend word is fixed.
    assert route_summary(metrics).label == "chunked (python)"


def test_the_unified_slice_and_the_legacy_adapter_never_both_write_evidence(
    tmp_path: Path,
) -> None:
    cfg, table = sc.single_table(tmp_path)
    metrics = _run(cfg, {"t": table})[0].quality_metrics
    assert ("unified_slice_activation" in metrics) != ("full_frame_backends" in metrics)


def test_a_generated_table_and_an_empty_table_are_not_evidence(tmp_path: Path) -> None:
    metrics = _generate_and_mask(tmp_path)[0].quality_metrics
    assert {t for t, _ in _evidence(metrics)} == {"parent", "child"}
    (tmp_path / "empty").mkdir()
    cfg, sources = _tables(tmp_path / "empty", {"a": mt.SMALL, "b": 0})
    assert {t for t, _ in _evidence(_metrics_of(cfg, sources))} == {"a"}


def test_a_stored_transition_with_free_text_never_reaches_the_summary() -> None:
    plan = {
        "job_type": "both",
        "route": "mixed",
        "route_reason": "not a registered code",
        "lane": None,
        "transitions": [
            {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined:/p"},
            {"from_route": "mixed", "to_route": "/private/input.csv", "code": "other"},
            {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"},
        ],
    }
    summary = route_summary({**_legacy(PYTHON), "route_plan": plan})
    assert summary.transitions == (
        {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"},
    )
    assert summary.planned_reason_code is None
    assert summary.label == "full_frame (python), planned mixed: mixed_runtime_declined"


def test_a_plan_naming_no_known_route_reads_as_absent() -> None:
    plan = {"route": "/private/input.csv", "route_reason": "x", "lane": "x", "transitions": []}
    summary = route_summary({**_legacy(PYTHON), "route_plan": plan})
    assert (summary.planned_route, summary.lane, summary.transitions) == (None, None, ())


def test_a_stream_run_has_no_full_frame_evidence(tmp_path: Path) -> None:
    from decoy_engine.execution import run_pipeline
    from decoy_engine.profile._readers import LazySource
    from tests.unit.execution.run_stream import _support as rs

    cfg, resident = _tables(tmp_path, {n: mt.BIG for n in "abc"})
    lazy = {n: LazySource(tmp_path / f"{n}.parquet") for n in resident}
    sink, _ = rs.real_sink(tmp_path)
    result = run_pipeline(
        cfg,
        sources=lazy,
        sink=sink,
        engine_version=sc.ENGINE_VERSION,
        execution_mode="stream",
        chunk_size_rows=5,
        native_threads=1,
    )
    assert "full_frame_backends" not in result.quality_metrics
    assert (route_summary(result.quality_metrics).label or "").startswith("chunked")


_FALLBACK_PLAN = {
    "job_type": "both",
    "route": "mixed",
    "route_reason": "mixed_generate_mask_chunked",
    "lane": None,
    "transitions": [
        {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"}
    ],
}


def test_a_summary_with_a_fallback_is_still_hashable() -> None:
    plain = route_summary(_legacy(PYTHON))
    fallback = route_summary({**_legacy(PYTHON), "route_plan": _FALLBACK_PLAN})
    assert isinstance(hash(plain), int)
    assert isinstance(hash(fallback), int)
    assert fallback.transitions != plain.transitions


@pytest.mark.parametrize("bad", [[], {}, 7, None, ["mixed"], {"a": 1}])
def test_a_malformed_stored_route_never_crashes_the_summary(bad: Any) -> None:
    plan = {**_FALLBACK_PLAN, "route": bad}
    assert route_summary({**_legacy(PYTHON), "route_plan": plan}).planned_route is None
    siblings = [
        {"from_route": bad, "to_route": "full_frame", "code": "mixed_runtime_declined"},
        {"from_route": "mixed", "to_route": bad, "code": "mixed_runtime_declined"},
        {"from_route": "mixed", "to_route": "full_frame", "code": bad},
        *_FALLBACK_PLAN["transitions"],
    ]
    kept = route_summary(
        {**_legacy(PYTHON), "route_plan": {**_FALLBACK_PLAN, "transitions": siblings}}
    )
    assert kept.transitions == tuple(_FALLBACK_PLAN["transitions"])


def test_an_unknown_route_or_backend_word_never_reaches_the_label() -> None:
    metrics = _legacy(PYTHON)
    metrics["execution"]["execution_mode"] = "/private/input.csv"
    assert route_summary(metrics).label == "unknown (python)"
    forged = {
        "execution": {"execution_mode": "full_frame", "route_reason": "single_table"},
        "full_frame_backends": {"columns": [{"executed_backend": "made_up_backend"}]},
    }
    summary = route_summary(forged)
    assert (summary.backend_mix, summary.label) == (None, "full_frame")


# -- the adapter's own dispatch point is the witness -------------------------------------------

_FAKER = {
    "name": "x",
    "strategy": "faker",
    "provider": "person_dob",
    "deterministic": True,
    "namespace": "ns_f",
    "pool_size": 30,
}


def _legacy_metrics(
    tmp_path: Path, columns: list[dict[str, Any]], table: pa.Table, **kw: Any
) -> dict[str, Any]:
    from decoy_engine.execution import run_pipeline

    path = support.write_source(table, tmp_path / "in.parquet")
    cfg = support.make_cfg(columns, path=path)
    result = run_pipeline(
        cfg,
        {support.TABLE: table},
        engine_version="roa-e2",
        execution_mode="full_frame",
        tuning=RunTuning(unified_slice=False),
        native_threads=1,
        **kw,
    )
    metrics: dict[str, Any] = result.quality_metrics
    return metrics


def _words(n: int = 12) -> pa.Table:
    return pa.table({"x": pa.array([f"v{i}" for i in range(n)]), "n": pa.array(range(n))})


class _CompiledStandIn:
    """The compiled index kernel's place: the reference derivation under the compiled identity."""

    def __init__(self) -> None:
        from decoy_engine.generation.pool._sampler import reference_index_kernel

        self._ref = reference_index_kernel()

    def derive_index_batch(self, values: Any, **kw: Any) -> Any:
        return self._ref.derive_index_batch(values, **kw)


def test_the_same_job_records_the_kernel_that_drew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.generation.pool import _sampler

    (tmp_path / "r").mkdir()
    (tmp_path / "c").mkdir()
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: None)
    reference = _legacy_metrics(tmp_path / "r", [_FAKER, support.pass_col("n")], _words())
    assert _evidence(reference) == {(support.TABLE, "x"): "pandas_oracle"}
    assert route_summary(reference).label == "full_frame (python)"

    stand_in = _CompiledStandIn()
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: stand_in)
    compiled = _legacy_metrics(tmp_path / "c", [_FAKER, support.pass_col("n")], _words())
    assert _evidence(compiled) == {(support.TABLE, "x"): "rust_pool_select"}
    summary = route_summary(compiled)
    assert (summary.compiled_kernel_ran, summary.label) == (True, "full_frame (native)")


def test_a_when_that_selects_no_row_is_not_evidence(tmp_path: Path) -> None:
    gated = dict(support.redact_col("x"), when="n > 1000")
    metrics = _legacy_metrics(tmp_path, [gated, support.pass_col("n")], _words())
    assert "full_frame_backends" not in metrics
    summary = route_summary(metrics)
    assert (summary.label, summary.native_applicable, summary.native_state) == (
        "full_frame",
        False,
        None,
    )


def test_a_when_that_selects_some_rows_is_evidence(tmp_path: Path) -> None:
    gated = dict(support.redact_col("x"), when="n > 3")
    metrics = _legacy_metrics(tmp_path, [gated, support.pass_col("n")], _words())
    assert _evidence(metrics) == {(support.TABLE, "x"): "pandas_oracle"}


def test_masking_that_ran_is_evidence_after_quarantine_drops_every_row(tmp_path: Path) -> None:
    from tests.unit.execution import _r3_scenarios as r3

    cfg, table = r3.bad_date_table(tmp_path, quarantine=tmp_path / "q.jsonl")
    bad = pa.table({"d": pa.array(["not-a-date"] * table.num_rows), "k": table.column("k")})
    from decoy_engine.execution import run_pipeline

    result = run_pipeline(
        cfg,
        {"t": bad},
        engine_version="roa-e2",
        tuning=RunTuning(unified_slice=False),
        native_threads=1,
    )
    assert result.outputs["t"].num_rows == 0
    assert _evidence(result.quality_metrics) == {("t", "d"): "pandas_oracle"}
