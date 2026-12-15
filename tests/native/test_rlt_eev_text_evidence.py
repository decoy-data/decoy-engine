"""ROUTE-LABEL-TRUTH E-EV: text span columns report the compiled backend only for a compiled call.

Both strategies plan `rust_companion` and report it only when the compiled splice produced a
cell. The text_mask columns here use a redact-only config, which the splice reproduces. Each case runs a real lane and asserts, from the same run, the calls the
kernel saw, the per-column backends, `compiled_kernel_executed` and the summary fields.

"Active" cells install a recording stand-in for the span kernel (it declines every cell, so
the Python path produces the bytes) and run on any box. The `real` cells use the compiled
companion and skip without it. "Bypassed" cells make the loader return no kernel.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native import _kernels_scalar
from decoy_engine.execution.native._chunked_entry import aggregate_chunked_route_evidence
from decoy_engine.execution.native._chunked_evidence import merge_executed_backend
from decoy_engine.execution.native._text_redact_kernel import (
    load_text_redact_kernel,
    load_text_span_splice,
)
from decoy_engine.execution.pipeline import route_summary
from tests.native._b8_support import Run, run_one
from tests.native._c6b_i_support import CORPUS as MASK_CORPUS
from tests.native._c6b_i_support import tm_col
from tests.native._c6c_i_support import CORPUS as REDACT_CORPUS
from tests.native._c6c_i_support import tr_col
from tests.native._chunked_entry_support import NEEDS_COMPANION, make_config, passthrough, split
from tests.physical.test_unified_route_evidence import lane_nodes

MASK_CONFIG: dict[str, Any] = {
    "detectors": ["email"],
    "per_detector_strategy": {"email": "redact"},
    "unmatched_span_policy": "passthrough",
}
STRATEGIES = {"text_redact": tr_col, "text_mask": lambda: tm_col(**MASK_CONFIG)}
# text_mask fails closed on a sub-floor span, so each strategy gets its own safe corpus.
CORPORA = {"text_redact": REDACT_CORPUS, "text_mask": MASK_CORPUS}
REAL_KERNEL = load_text_redact_kernel() is not None


class EntryCounter:
    """Wraps the real additive splice entry and counts its calls, so a `real` cell has a witness."""

    def __init__(self, entry: Any) -> None:
        self.entry = entry
        self.batches: list[int] = []

    def __call__(self, chunk: Any, **kwargs: Any) -> Any:
        self.batches.append(len(chunk))
        return self.entry(chunk, **kwargs)


class SpanKernel:
    """Counts `text_redact_candidates` calls and declines every cell (Python path)."""

    def __init__(self) -> None:
        self.batches: list[int] = []

    def text_redact_candidates(self, values: Any, ids: Any, version: int) -> list[None]:
        self.batches.append(len(values))
        return [None] * len(values)


def install(
    monkeypatch: pytest.MonkeyPatch, mode: str, strategy: str
) -> SpanKernel | EntryCounter | None:
    if mode == "real":
        if not REAL_KERNEL:
            pytest.skip("compiled decoy-engine-native companion unavailable")
        if load_text_span_splice() is None:
            pytest.skip("companion without text_span_splice")
        counter = EntryCounter(load_text_span_splice())
        monkeypatch.setattr(_kernels_scalar, "load_text_span_splice", lambda: counter)
        return counter
    kernel = SpanKernel() if mode == "active" else None
    monkeypatch.setattr(_kernels_scalar, "load_text_redact_kernel", lambda: kernel)
    # The stand-in has candidates only, so text_redact takes its legacy (idle) path.
    monkeypatch.setattr(_kernels_scalar, "load_text_span_splice", lambda: None)
    monkeypatch.setattr(_kernels_scalar, "load_splice_kernel", lambda: None)
    return kernel


MODES = ["active", "bypassed", "real"]


def _planned(strategy: str) -> str:
    return "rust_companion"


def _expected(strategy: str, mode: str) -> tuple[str, bool, str]:
    """(executed backend, compiled, backend_mix) for a column that has rows.

    A candidates-only run splices nothing in Rust, so it is idle."""
    if mode in ("bypassed", "active"):
        return "arrow_python", False, "arrow"
    return "rust_companion", True, "compiled"


def _source(values: list[str | None]) -> pa.Table:
    return pa.table(
        {"s": pa.array(values, pa.string()), "p": pa.array(range(len(values)), pa.int64())}
    )


def _col(run: Run) -> dict[str, Any]:
    cols = aggregate_chunked_route_evidence(run.sink)["columns"]
    return next(c for c in cols if c["column"] == "s")


def _chunked(strategy: str, chunks: list[pa.Table]) -> Run:
    return run_one(make_config([STRATEGIES[strategy](), passthrough("p")]), chunks)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_chunked_lane_reports_the_call_it_made(
    strategy: str, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = install(monkeypatch, mode, strategy)
    chunks = split(_source(CORPORA[strategy]), 9)
    run = _chunked(strategy, chunks)
    backend, compiled, mix = _expected(strategy, mode)
    col = _col(run)
    assert col["planned_backend"] == _planned(strategy)
    assert col["executed_backend"] == backend
    assert run.ev[0].compiled_kernel_executed is compiled
    summary = route_summary({"chunked_route": aggregate_chunked_route_evidence(run.sink)})
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (compiled, mix)
    if kernel is not None and mode == "active":
        assert len(kernel.batches) == len(chunks)
    if kernel is None and mode == "bypassed":
        assert run.ev[0].compiled_kernel_executed is False


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
@pytest.mark.parametrize("order", ["active-first", "idle-first", "idle-between"])
def test_an_idle_chunk_never_hides_a_compiled_one(
    strategy: str, order: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A column counts as compiled only with the real splice; the stand-in only declines.
    kernel = install(monkeypatch, "real", strategy)
    rows, empty = _source(CORPORA[strategy][:6]), _source([])
    chunks = {
        "active-first": [rows, empty],
        "idle-first": [empty, rows],
        "idle-between": [rows, empty, rows],
    }[order]
    run = _chunked(strategy, chunks)
    per_chunk = [
        c.get("executed_backend")
        for r in run.sink
        for c in r.quality_metrics["chunked_route"]["columns"]
        if c["column"] == "s"
    ]
    # A chunk with no rows ran nothing, so it reports no backend.
    assert per_chunk == [None if ch.num_rows == 0 else "rust_companion" for ch in chunks]
    assert _col(run)["executed_backend"] == "rust_companion"
    assert kernel is not None  # the real entry is wrapped, so its calls are counted
    assert len(kernel.batches) == sum(1 for ch in chunks if ch.num_rows)


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_a_run_of_only_empty_chunks_makes_no_call(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = install(monkeypatch, "active", strategy)
    assert kernel is not None
    run = _chunked(strategy, [_source([]), _source([])])
    assert "executed_backend" not in _col(run)
    assert kernel.batches == []
    assert run.ev[0].compiled_kernel_executed is False


def _col_ev(backend: str, planned: str) -> dict[str, Any]:
    return {"planned_backend": planned, "executed_backend": backend, "calls": 1}


@pytest.mark.parametrize("planned", ["arrow_python", "rust_companion"])
@pytest.mark.parametrize("backends", [("compiled", "idle"), ("idle", "compiled"), ("idle", "idle")])
def test_merge_lets_a_compiled_chunk_win_in_either_order(
    planned: str, backends: tuple[str, str]
) -> None:
    name = {"compiled": "rust_companion", "idle": "arrow_python"}
    first, second = (_col_ev(name[b], planned) for b in backends)
    acc = dict(first)
    merge_executed_backend(acc, second)
    expected = "arrow_python" if backends == ("idle", "idle") else "rust_companion"
    assert acc["executed_backend"] == expected


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_slice_reports_the_call_it_made(
    strategy: str, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = install(monkeypatch, mode, strategy)
    column: dict[str, Any] = {"name": "s", "strategy": strategy}
    if strategy == "text_mask":
        column["provider_config"] = MASK_CONFIG
    nodes = lane_nodes(tmp_path, _source(CORPORA[strategy]).select(["s"]), [column], monkeypatch)
    (node,) = nodes.values()
    backend, compiled, mix = _expected(strategy, mode)
    assert node["planned_backend"] == _planned(strategy)
    assert node["executed_backend"] == backend
    assert node["compiled_kernel_executed"] is compiled
    assert node["calls"] == 1
    summary = route_summary({"unified_slice_activation": {"nodes": nodes}})
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (compiled, mix)
    if mode == "active":
        assert kernel is not None
        # lane_nodes runs the lane-off oracle too, which makes no kernel call of its own.
        assert len(kernel.batches) == 1


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_slice_over_zero_rows_makes_no_call(
    strategy: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = install(monkeypatch, "active", strategy)
    assert kernel is not None
    nodes = lane_nodes(
        tmp_path, _source([]).select(["s"]), [{"name": "s", "strategy": strategy}], monkeypatch
    )
    (node,) = nodes.values()
    assert "executed_backend" not in node
    assert node["compiled_kernel_executed"] is False
    assert kernel.batches == []


@NEEDS_COMPANION
def test_the_companion_is_present_for_the_real_cells() -> None:
    # A skipped real cell is not a pass: this one fails loudly where the venv claims a
    # companion but the span kernel does not load.
    assert REAL_KERNEL
