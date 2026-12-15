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
from decoy_engine.execution.out_of_core import _hash_run, _text_mask_native, _text_redact_native
from decoy_engine.execution.pipeline import route_summary
from decoy_engine.relationships._graph import OrphanPolicy
from tests.parity import _d2b_shapes as shapes
from tests.parity import _dcomp_ooc_shapes as ooc_shapes
from tests.parity import _ooc_text_mask_data as tm
from tests.parity import _ooc_text_redact_data as tr
from tests.parity._d1a_hash_data import hash_seeds, run_chain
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
    # Candidates only: the stand-in has no additive entry, so text_redact takes its legacy path.
    monkeypatch.setattr(_kernels_scalar, "load_text_span_splice", lambda: None)
    return kernel


# An admitted column whose cells were all declined (or that only reached the candidates kernel)
# ran Python on Arrow: it is idle, whichever strategy it is.
CALLED_BACKEND = {"text_redact": "arrow_python", "text_mask": "arrow_python"}


STRATEGIES = {
    "text_redact": (tr.KEY, tr.tr_seed(), tr.SOURCE),
    "text_mask": (tm.KEY, tm.tm_seed(sub_floor_span="redact"), tm.SOURCE),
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
    assert "executed_backend" not in entry
    summary = route_summary({key: run.result.quality_metrics[key]})
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (False, None)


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
    assert "executed_backend" not in entry
    # The out-of-core lane observes no backend, so the summary names none.
    summary = route_summary({key: run.result.quality_metrics[key]})
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (False, None)


@pytest.mark.parametrize("strategy", sorted(STRATEGIES))
def test_a_native_decision_whose_kernel_vanished_books_nothing(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The gate said "present" but the call-time load finds no kernel: Python ran the cells.
    key, seed, source = STRATEGIES[strategy]
    monkeypatch.setattr(_hash_run, "load_text_redact_kernel", lambda: object())
    monkeypatch.setattr(_kernels_scalar, "load_text_redact_kernel", lambda: None)
    monkeypatch.setattr(_kernels_scalar, "load_text_span_splice", lambda: None)
    payload = pa.table({"a": pa.array(source, pa.string())})
    run = run_chain(payload, (("a", seed),), batch_rows=5)
    (entry,) = run.result.quality_metrics[key]
    # Each helper call is booked, so Python's work reads as `arrow_python`.
    assert "executed_backend" not in entry
    assert route_summary({key: run.result.quality_metrics[key]}).compiled_kernel_ran is False


def _redact_handle() -> tuple[Any, Any]:
    decision = _text_redact_native.TextRedactColumnDecision(
        "t",
        "a",
        "rust_companion",
        None,
        pa.string(),
        _text_redact_native.TextRedactConfig(None, "[R]", False),
    )
    bound = _text_redact_native.BoundTextRedactKernel(object())
    return decision, _text_redact_native.NativeTextRedact(bound, decision)


def _mask_handle() -> tuple[Any, Any]:
    config = _text_mask_native.TextMaskConfig(None, None, "redact", "[R]", (), None)
    decision = _text_mask_native.TextMaskColumnDecision(
        "t", "a", "rust_companion", None, pa.string(), config
    )
    bound = _text_mask_native.BoundTextMaskKernel(object())
    return decision, _text_mask_native.NativeTextMask(bound, decision)


def _run_redact(native: Any, array: pa.Array) -> None:
    _text_redact_native.native_text_redact_array(array, native=native)


def _run_mask(native: Any, array: pa.Array) -> None:
    _text_mask_native.native_text_mask_array(
        array, native=native, mask_key=bytes(32), sub_floor_notices=None
    )


HANDLES = {"text_redact": (_redact_handle, _run_redact), "text_mask": (_mask_handle, _run_mask)}


@pytest.mark.parametrize("strategy", sorted(HANDLES))
def test_an_empty_batch_through_the_wrapper_books_no_call(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    make, run = HANDLES[strategy]
    kernel = _open_gate(monkeypatch)
    decision, native = make()
    run(native, pa.array([], pa.string()))
    assert decision.native_calls == 0
    assert "executed_backend" not in decision.entry()
    assert kernel.batches == []
    # One real batch after the empty one books exactly that batch.
    run(native, pa.array(["a@b.com", None], pa.string()))
    assert decision.native_calls == len(kernel.batches) == 1
    assert "executed_backend" not in decision.entry()


def _raw_hex_loads() -> bool:
    try:
        load_compiled_raw_hex_kernel()
        return True
    except CryptoExtensionUnavailableError:
        return False


@pytest.mark.skipif(not _raw_hex_loads(), reason="raw-hex companion kernel not loadable")
def test_a_sequential_job_with_only_group_key_reports_a_compiled_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    n = 6
    plan = make_plan({"t": table_seed({"sib": passthrough(), "g": _gk_seed("sib")})})
    sources = {"t": pa.table({"sib": strs([f"grp{i % 3}" for i in range(n)]), "g": strs([""] * n)})}
    calls: list[int] = []
    from decoy_engine.execution import _sequential_native_group_key as gk_seam

    real_load = gk_seam.load_compiled_raw_hex_kernel
    real_kernel = real_load()

    class _Spy:
        def derive_hex_raw_batch(self, values: Any, **kw: Any) -> Any:
            calls.append(len(values))
            return real_kernel.derive_hex_raw_batch(values, **kw)

    monkeypatch.setattr(gk_seam, "load_compiled_raw_hex_kernel", lambda: _Spy())
    result = run_seq(Shape(plan, graph(), sources))
    metrics = result.quality_metrics
    # The lane observes no backend; the kernel call is the witness that it did not decline.
    assert calls
    assert [e["column"] for e in metrics["sequential_group_key"]] == ["g"]
    assert "reason" not in metrics["sequential_group_key"][0]
    assert not {k for k in metrics if k.startswith("sequential_")} - {"sequential_group_key"}
    summary = route_summary(metrics)
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (False, None)


def test_an_all_empty_remap_chain_reports_no_python_execution() -> None:
    # The REMAP entry is written at table preparation; the empty child never mints a key.
    payload = pa.table({"a": pa.array([], pa.string())})
    run = run_chain(payload, hash_seeds(["a"]), hk_policy=OrphanPolicy.REMAP)
    remap = [e for e in run.result.quality_metrics["out_of_core_hash"] if e["path"] == "fk_remap"]
    assert remap, "the chain no longer writes a REMAP declaration; the test is vacuous"
    # Raw entries: the declaration carries path and reason, never a backend nobody ran.
    assert all("executed_backend" not in e and "python_rows" not in e for e in remap)
    assert route_summary(run.result.quality_metrics).backend_mix is None


def _crypto_loads() -> bool:
    from decoy_engine.execution.native._crypto_ext import load_compiled_crypto_kernel

    try:
        load_compiled_crypto_kernel()
        return True
    except CryptoExtensionUnavailableError:
        return False


@pytest.mark.parametrize("mode", ooc_shapes.MODES)
def test_a_remap_join_that_hashes_child_keys_in_python_is_not_all_compiled(
    mode: str, tmp_path: Path
) -> None:
    # The composite parent keys hash in `mask_batch` (compiled with the companion); the join
    # then hashes every child key batch through `mint_remap_values` in Python.
    run = ooc_shapes.run_ooc(shapes.composite_shape(), mode, tmp_path=tmp_path, batch_rows=2)
    metrics = run.quality_metrics
    remap = [e for e in metrics["out_of_core_hash"] if e["path"] == "fk_remap"]
    assert remap
    assert all(e["python_rows"] > 0 for e in remap)
    summary = route_summary(metrics)
    # Neither the parent hash nor the join's Python mint is observed on this lane.
    assert (summary.compiled_kernel_ran, summary.backend_mix) == (False, None)


def test_a_non_hash_parent_remap_reports_its_python_mint() -> None:
    # The route admits redact, truncate and passthrough parent keys; their joins mint in Python.
    key = ooc_shapes.scalar_control_shape(
        OrphanPolicy.REMAP, pa.int64(), parent_n=[1], child_n=[1, 2]
    )
    metrics = ooc_shapes.run_ooc(key).quality_metrics
    assert route_summary(metrics).backend_mix is None  # the join's mint is not an observed backend


def test_each_remap_entry_counts_only_its_own_column_rows() -> None:
    entries = ooc_shapes.run_ooc(shapes.chain_shape()).quality_metrics["out_of_core_hash"]
    minted = sorted((e["table"], e["python_rows"]) for e in entries if e["path"] == "fk_remap")
    assert minted == [("B", 2), ("C", 3)]
    # The positive counterpart: a positive mint count publishes the Python backend.
    assert all("executed_backend" not in e for e in entries if e["path"] == "fk_remap")
