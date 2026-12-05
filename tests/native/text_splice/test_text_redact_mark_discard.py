"""Sequential text_redact consumes the additive splice output (mark and discard controls).

The mark is applied after the entry's probe: it reaches the emitted string only when the Rust
output is used. Discarding the output and repairing in Python loses the mark, and with detection
guarded the discard raises.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine.execution.native import _kernels_scalar, _text_redact_kernel
from tests.parity._d2b_shapes import run_full, run_seq
from tests.parity._text_redact_seq_data import tr_seed
from tests.parity.test_phase_d_audit_no_legacy import (
    _SENTINEL,
    _entry,
    _guard_python_detection,
    _text_cell,
    needs_text_kernel,
)

_REDACT_SRC_PII = ["mail a@b.com now", "ssn 123-45-6789 ok", "call 212-555-1234", "clean", None]
_ADDITIVE_MARK = "<<additive-mark>>"


def _additive_mark_wrappers(
    real: Callable[..., Any], calls: list[int]
) -> tuple[Callable[..., Any], Callable[..., Any]]:
    """`(marking, discarding)` stand-ins for the checked additive entry, applied after its probe.

    `marking` rewrites the output of the sentinel cell (a no-PII eligible row the real entry
    returns unchanged) to `_ADDITIVE_MARK`. `discarding` runs the real entry and then declines every
    row, so each cell is repaired in Python and the mark cannot appear."""

    def marking(chunk: Any, **kw: Any) -> Any:
        calls.append(len(chunk))
        pieces, cursor = [], 0
        for values, mask in real(chunk, **kw):
            src = chunk.slice(cursor, len(values)).to_pylist()
            cursor += len(values)
            out = [
                _ADDITIVE_MARK if t == _SENTINEL else v
                for t, v in zip(src, values.to_pylist(), strict=True)
            ]
            pieces.append((pa.array(out, pa.string()), mask))
        return pieces

    def discarding(chunk: Any, **kw: Any) -> Any:
        calls.append(len(chunk))
        real(chunk, **kw)  # real call, result DISCARDED
        return [(pa.nulls(len(chunk), pa.string()), pc.is_valid(chunk))]

    return marking, discarding


@needs_text_kernel
def test_seq_text_redact_runs_the_additive_splice_and_never_the_handler_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The mark originates at the additive-entry boundary: it reaches the emitted string ONLY when
    the Rust output is consumed. Discarding it and repairing in Python yields no mark (and, with
    detection guarded, raises)."""
    if _text_redact_kernel.load_text_span_splice() is None:
        pytest.skip("companion without text_span_splice")
    shape = _text_cell("text_redact", [*_REDACT_SRC_PII, _SENTINEL], tr_seed())
    oracle = run_full(shape).outputs["P"].column("t").to_pylist()
    assert oracle[-1] == _SENTINEL
    real = _text_redact_kernel.load_text_span_splice()
    calls: list[int] = []
    marking, discarding = _additive_mark_wrappers(real, calls)

    with monkeypatch.context() as m:
        m.setattr(_kernels_scalar, "load_text_span_splice", lambda: marking)
        _guard_python_detection(m)
        result = run_seq(shape)
    got = result.outputs["P"].column("t").to_pylist()
    assert got[:-1] == oracle[:-1]
    assert got[-1] == _ADDITIVE_MARK, "the Rust output never reached the string"
    assert calls
    entry = _entry(result, "text_redact", "t")
    assert entry["executed_backend"] == "rust_companion" and entry["native_calls"] >= 1

    with monkeypatch.context() as m:
        m.setattr(_kernels_scalar, "load_text_span_splice", lambda: discarding)
        _guard_python_detection(m)
        with pytest.raises(AssertionError):
            run_seq(shape)

    with monkeypatch.context() as m:
        m.setattr(_kernels_scalar, "load_text_span_splice", lambda: discarding)
        recompute = run_seq(shape).outputs["P"].column("t").to_pylist()
    assert recompute == oracle, "the Python repair must reproduce the oracle"
    assert recompute[-1] == _SENTINEL, "the mark is absent once the Rust output is discarded"
