"""`native_text_mask` over the Arrow entry equals its legacy and oracle paths (S2a).

AT-4 (bytes, notices, warning multiplicity), AT-3 (invalid output, detector offsets on the legacy
splice) and the splice evidence rule: the compiled splice earns credit, candidates and the hybrid
FF1 path do not. All text is synthetic.
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import replace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native import _text_redact_kernel

try:
    _REAL: Any = importlib.import_module("decoy_engine_native._kernel")
except Exception:  # companion absent
    _REAL = None

pytestmark = pytest.mark.skipif(
    _REAL is None or not hasattr(_REAL, "text_span_splice"),
    reason="companion without text_span_splice",
)

CELLS = ["before a@b.com after", "mail a@b.com now", "plain", "", None, "café a@b.com", "x@y.org"]
WARNING_LOGGER = "decoy_engine.transforms.text_mask"
CONFIGS = {
    "redact_span_passthrough_gap": {
        "per_detector_strategy": {"email": "redact"},
        "unmatched_span_policy": "passthrough",
    },
    "passthrough_span_redact_gap": {
        "per_detector_strategy": {"email": "passthrough"},
        "unmatched_span_policy": "redact",
    },
    "redact_both": {
        "per_detector_strategy": {"email": "redact"},
        "unmatched_span_policy": "redact",
    },
}


def _mask(array: pa.Array, **cfg: Any) -> tuple[Any, dict[str, int], bool]:
    return ks.native_text_mask(
        array,
        mask_key=bytes(32),
        column="s",
        detectors=cfg.pop("detectors", ("email",)),
        per_detector_strategy=cfg.pop("per_detector_strategy", {"email": "redact"}),
        unmatched_span_policy=cfg.pop("unmatched_span_policy", "passthrough"),
        token="<X>",
        date_shift_bounds=(),
        sub_floor_span_policy=None,
    )


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(1 for r in caplog.records if r.name == WARNING_LOGGER)


def _without_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ks, "load_text_span_splice", lambda: None)


def _without_companion(monkeypatch: pytest.MonkeyPatch) -> None:
    _without_entry(monkeypatch)
    monkeypatch.setattr(ks, "load_splice_kernel", lambda: None)
    monkeypatch.setattr(ks, "load_text_redact_kernel", lambda: None)


@pytest.mark.parametrize("name", sorted(CONFIGS))
def test_the_arrow_entry_equals_the_legacy_splice_and_the_oracle(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    array = pa.array(CELLS, pa.string())
    caplog.set_level(logging.WARNING, logger=WARNING_LOGGER)
    seen = {}
    for label, prepare in (
        ("arrow", lambda m: None),
        ("legacy", _without_entry),
        ("oracle", _without_companion),
    ):
        with pytest.MonkeyPatch.context() as m:
            prepare(m)
            caplog.clear()
            values, notices, ran = _mask(array, **CONFIGS[name])
        seen[label] = (values.to_pylist(), notices, _warnings(caplog), ran)
    assert seen["arrow"][:3] == seen["legacy"][:3] == seen["oracle"][:3]
    assert seen["arrow"][3] and seen["legacy"][3] and not seen["oracle"][3]


def test_a_gap_policy_redacts_a_nonempty_cell_with_no_match() -> None:
    values, _, ran = _mask(pa.array(CELLS, pa.string()), **CONFIGS["passthrough_span_redact_gap"])
    assert ran
    assert values.to_pylist()[:3] == ["<X>a@b.com<X>", "<X>a@b.com<X>", "<X>"]
    assert values.to_pylist()[3:5] == ["", None]


def test_the_hybrid_ff1_path_earns_no_splice_credit() -> None:
    _, _, ran = _mask(
        pa.array(["ssn 123-45-6789 ok"], pa.string()),
        detectors=("ssn",),
        per_detector_strategy={"ssn": "fpe"},
    )
    assert not ran


def test_an_idle_batch_earns_no_credit() -> None:
    assert not _mask(pa.array([None, "naïve a@b.com"], pa.string()))[2]
    assert not _mask(pa.array([], pa.string()))[2]


def _bad_entries() -> dict[str, Any]:
    real = ks.load_text_span_splice()
    assert real is not None

    def wrong_mask_length(chunk: Any, **kw: Any) -> Any:
        [(values, mask)] = real(chunk, **kw)
        return [(values, mask.slice(0, len(mask) - 1))]

    def dropped_row(chunk: Any, **kw: Any) -> Any:
        [(values, mask)] = real(chunk, **kw)
        return [(values.slice(1), mask.slice(1))]

    def not_a_list(chunk: Any, **kw: Any) -> Any:
        return None

    return {"mask_length": wrong_mask_length, "dropped_row": dropped_row, "not_a_list": not_a_list}


@pytest.mark.parametrize("kind", ["mask_length", "dropped_row", "not_a_list"])
def test_an_invalid_entry_answer_raises_the_fixed_error(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = _bad_entries()[kind]
    monkeypatch.setattr(ks, "load_text_span_splice", lambda: bad)
    with pytest.raises(ExecutionError) as info:
        _mask(pa.array(CELLS, pa.string()))
    assert info.value.code == reasons.runtime.TEXT_SPLICE_OUTPUT_INVALID


def test_a_cell_over_the_detector_limit_never_reaches_the_legacy_splice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wheel older than the Rust guard would wrap the offsets, so Python keeps the cell back."""
    _without_entry(monkeypatch)
    monkeypatch.setattr(_text_redact_kernel, "DETECTOR_OFFSET_LIMIT", 64)
    real = ks.load_splice_kernel()
    assert real is not None
    sent: list[list[str | None]] = []

    def spy(batch: Any, *args: Any) -> Any:
        sent.append(list(batch))
        return real.detect_splice(batch, *args)

    monkeypatch.setattr(ks, "load_splice_kernel", lambda: replace(real, detect_splice=spy))
    big = "a" * 65 + "@b.com a@b.com"
    values, _, _ = _mask(pa.array([big, "mail a@b.com now"], pa.string()))
    assert sent == [[None, "mail a@b.com now"]]
    assert values.to_pylist() == [_oracle_value(big), "mail <X> now"]


def _oracle_value(text: str) -> str | None:
    with pytest.MonkeyPatch.context() as m:
        _without_companion(m)
        return _mask(pa.array([text], pa.string()))[0].to_pylist()[0]


def _candidate_inputs(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    """Each batch the candidates kernel receives, with an oversized cell already set aside."""
    sent: list[list[Any]] = []
    cls = _text_redact_kernel._CompiledTextRedactKernel
    real = cls.text_redact_candidates

    def spy(self: Any, values: Any, ids: Any, version: int) -> Any:
        sent.append(list(values))
        return real(self, values, ids, version)

    monkeypatch.setattr(cls, "text_redact_candidates", spy)
    return sent


def test_text_mask_and_text_redact_set_the_same_cells_aside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One limit rule: a cell at the limit goes to the kernel, one byte over goes to the oracle,
    counted in UTF-8 bytes, for both strategies."""
    _without_entry(monkeypatch)
    monkeypatch.setattr(ks, "load_splice_kernel", lambda: None)  # candidates path for both
    monkeypatch.setattr(_text_redact_kernel, "DETECTOR_OFFSET_LIMIT", 64)
    cells = ["x" * 64, "x" * 65, "é" * 32, "é" * 32 + "a", "x@y.org", None]
    array = pa.array(cells, pa.string())
    sent = _candidate_inputs(monkeypatch)
    asked: list[int] = []
    real_mask = ks.oversized_mask

    def counting(arr: Any) -> Any:
        asked.append(len(arr))
        return real_mask(arr)

    monkeypatch.setattr(ks, "oversized_mask", counting)  # the one shared helper
    ks.splice_text_redact(array, detectors=("email",), token="<X>", label_token=False)
    redact_sent, sent[:] = [c for b in sent for c in b], []
    values, _, _ = _mask(array)
    mask_sent = [c for b in sent for c in b]
    assert len(asked) == 2  # one call per strategy, on the Arrow array
    assert redact_sent == mask_sent == ["x" * 64, None, "é" * 32, None, "x@y.org", None]
    assert values.to_pylist() == [None if c is None else _oracle_value(c) for c in cells]
