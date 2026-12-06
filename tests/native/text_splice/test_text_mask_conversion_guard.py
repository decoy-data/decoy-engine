"""TRS S2b, AT-9 (mask half): an all-eligible text_mask call never leaves Arrow.

The same guard the text_redact helper has: no per-cell Python repair, no `to_pylist` of input or
output, no list-backed `pa.array`. The notices come back separately. All text is synthetic.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native import _kernels_scalar as ks
from tests.native.text_splice._conversion_guard import ListConversions
from tests.native.text_splice.test_text_mask_helper import _mask

pytestmark = pytest.mark.skipif(
    ks.load_text_span_splice() is None, reason="companion without text_span_splice"
)


def _repairs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every text the helper repairs through the oracle's per-cell path."""
    repaired: list[str] = []
    real = ks.mask_cell

    def spy(text: str, *args: Any, **kwargs: Any) -> Any:
        repaired.append(text)
        return real(text, *args, **kwargs)

    monkeypatch.setattr(ks, "mask_cell", spy)
    return repaired


def test_at9_an_all_eligible_mask_call_makes_no_python_list_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repaired = _repairs(monkeypatch)
    built: list[int] = []
    real_array = pa.array

    def watching(obj: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(obj, list):
            built.append(len(obj))
        return real_array(obj, *args, **kwargs)

    monkeypatch.setattr(pa, "array", watching)
    source = real_array(["mail a@b.com now", None, "plain"] * 100, type=pa.string())
    with ListConversions() as conversions:
        got, notices, ran = _mask(source)
    assert ran is True
    assert (repaired, built, conversions.calls) == ([], [], 0)
    assert len(got) == 300
    assert notices == {}


def test_at9_a_declined_cell_is_the_only_one_repaired(monkeypatch: pytest.MonkeyPatch) -> None:
    repaired = _repairs(monkeypatch)
    source = pa.array(["mail a@b.com", "café a@b.com", "plain"], type=pa.string())
    got, _, ran = _mask(source)
    assert ran is True
    assert repaired == ["café a@b.com"]
    assert got.to_pylist() == ["mail <X>", "café <X>", "plain"]
