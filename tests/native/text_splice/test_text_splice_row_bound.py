"""One call of the additive entry carries at most 65,536 rows, for both strategies (S2a, D4).

The bound lives in the shared walk, so a 70,000-row array reaches the entry in two calls and the
bytes still equal the oracle. All text is synthetic.
"""

from __future__ import annotations

import importlib
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native import _kernels_scalar as ks

try:
    _REAL: Any = importlib.import_module("decoy_engine_native._kernel")
except Exception:  # companion absent
    _REAL = None

pytestmark = pytest.mark.skipif(
    _REAL is None or not hasattr(_REAL, "text_span_splice"),
    reason="companion without text_span_splice",
)

ROWS = 70_000
BOUND = 65_536
CYCLE = ["mail a@b.com now", None, "plain", "café a@b.com"]
EXPECTED = ["mail <X> now", None, "plain", "café <X>"]


def _spy_on_entry(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    real = ks.load_text_span_splice()
    assert real is not None
    sizes: list[int] = []

    def spy(chunk: Any, **kw: Any) -> Any:
        sizes.append(len(chunk))
        return real(chunk, **kw)

    monkeypatch.setattr(ks, "load_text_span_splice", lambda: spy)
    return sizes


def _column() -> pa.Array:
    return pa.array((CYCLE * (ROWS // len(CYCLE) + 1))[:ROWS], pa.string())


def _expected() -> list[str | None]:
    return (EXPECTED * (ROWS // len(EXPECTED) + 1))[:ROWS]


def _check(sizes: list[int], out: Any) -> None:
    assert sorted(sizes) == [ROWS - BOUND, BOUND]
    assert out.to_pylist() == _expected()


def test_text_redact_helper_cuts_a_long_array_into_bounded_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = _spy_on_entry(monkeypatch)
    out, ran = ks.splice_text_redact(
        _column(), detectors=("email",), token="<X>", label_token=False
    )
    assert ran
    _check(sizes, out)


def test_text_mask_helper_cuts_a_long_array_into_bounded_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = _spy_on_entry(monkeypatch)
    out, notices, ran = ks.native_text_mask(
        _column(),
        mask_key=bytes(32),
        column="s",
        detectors=("email",),
        per_detector_strategy={"email": "redact"},
        unmatched_span_policy="passthrough",
        token="<X>",
        date_shift_bounds=(),
        sub_floor_span_policy=None,
    )
    assert ran and notices == {}
    _check(sizes, out)
