"""ROUTE-LABEL-TRUTH E-EV: out-of-core and sequential evidence is read and counted truthfully.

B2: an empty out-of-core batch makes no kernel call, so it must not book one.
B3: a sequential job whose only native column is `group_key` reports a compiled run.
The out-of-core cells use a recording stand-in for the span kernel and run on any box;
the group_key and fpe cells need the companion and skip without it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native import _kernels_scalar
from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError
from decoy_engine.execution.native._group_key_ext import load_compiled_raw_hex_kernel
from decoy_engine.execution.out_of_core import _hash_run
from decoy_engine.execution.pipeline import route_summary
from tests.parity import _ooc_text_mask_data as tm
from tests.parity import _ooc_text_redact_data as tr
from tests.parity._d1a_hash_data import run_chain
from tests.parity._d2b_shapes import Shape, graph, make_plan, passthrough, run_seq, strs, table_seed
from tests.parity.test_phase_d_d1a_hash_baseline import mode_kwargs
from tests.parity.test_phase_d_group_key_seq import _gk_seed


class SpanKernel:
    def __init__(self) -> None:
        self.batches: list[int] = []

    def text_redact_candidates(self, values: Any, ids: Any, version: int) -> list[None]:
        self.batches.append(len(values))
        return [None] * len(values)


def _open_gate(monkeypatch: pytest.MonkeyPatch) -> SpanKernel:
    kernel = SpanKernel()
    monkeypatch.setattr(_hash_run, "load_text_redact_kernel", lambda: object())
    monkeypatch.setattr(_kernels_scalar, "load_text_redact_kernel", lambda: kernel)
    monkeypatch.setattr(_kernels_scalar, "load_splice_kernel", lambda: None)
    return kernel


STRATEGIES = {
    "text_redact": (tr.KEY, tr.tr_seed(), tr.SOURCE),
    "text_mask": (tm.KEY, tm.tm_seed(), tm.SOURCE),
}


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
@pytest.mark.parametrize("mode", ["resident", "sink-batch"])
def test_an_empty_ooc_table_books_no_kernel_call(
    strategy: str, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, seed, source = STRATEGIES[strategy]
    kernel = _open_gate(monkeypatch)
    payload = pa.table({"a": pa.array([], pa.string())})
    run = run_chain(payload, (("a", seed),), **mode_kwargs(mode, tmp_path))
    (entry,) = run.result.quality_metrics[key]
    assert kernel.batches == []
    assert entry["executed_backend"] == "none"
    summary = route_summary(run.result.quality_metrics)
    assert summary.compiled_kernel_ran is False
    assert summary.backend_mix != "compiled"


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_a_non_empty_ooc_table_books_the_calls_it_made(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, seed, source = STRATEGIES[strategy]
    kernel = _open_gate(monkeypatch)
    payload = pa.table({"a": pa.array(source, pa.string())})
    run = run_chain(payload, (("a", seed),), batch_rows=5)
    (entry,) = run.result.quality_metrics[key]
    assert kernel.batches, "the stand-in kernel was never called"
    assert entry["executed_backend"] == "rust_companion"
    summary = route_summary(run.result.quality_metrics)
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (True, "compiled")


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_a_native_decision_whose_kernel_vanished_books_nothing(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The gate said "present" but the call-time load finds no kernel: Python ran the cells.
    key, seed, source = STRATEGIES[strategy]
    monkeypatch.setattr(_hash_run, "load_text_redact_kernel", lambda: object())
    monkeypatch.setattr(_kernels_scalar, "load_text_redact_kernel", lambda: None)
    payload = pa.table({"a": pa.array(source, pa.string())})
    run = run_chain(payload, (("a", seed),), batch_rows=5)
    (entry,) = run.result.quality_metrics[key]
    assert entry["executed_backend"] == "none"
    assert route_summary(run.result.quality_metrics).compiled_kernel_ran is False


def _raw_hex_loads() -> bool:
    try:
        load_compiled_raw_hex_kernel()
        return True
    except CryptoExtensionUnavailableError:
        return False


@pytest.mark.skipif(not _raw_hex_loads(), reason="raw-hex companion kernel not loadable")
def test_a_sequential_job_with_only_group_key_reports_a_compiled_run() -> None:
    n = 6
    plan = make_plan({"t": table_seed({"sib": passthrough(), "g": _gk_seed("sib")})})
    sources = {"t": pa.table({"sib": strs([f"grp{i % 3}" for i in range(n)]), "g": strs([""] * n)})}
    result = run_seq(Shape(plan, graph(), sources))
    metrics = result.quality_metrics
    assert [e["executed_backend"] for e in metrics["sequential_group_key"]] == ["rust_companion"]
    assert not {k for k in metrics if k.startswith("sequential_")} - {"sequential_group_key"}
    summary = route_summary(metrics)
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (True, "compiled")
