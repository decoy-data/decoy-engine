"""QA-MASK-2: no text matched by a detector survives text_redact when two spans overlap.

A street match can start inside the tail of a phone number or SSN ("5309 42 Oak Street"). The
sweep kept the phone span and dropped the street span whole, so the address stayed in the output.
text_redact now keeps the uncovered tail of such a span (text_mask does the same since QA-MASK-5). All
text is made up.
"""

from __future__ import annotations

import itertools
import random
import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.detection import detectors as det
from decoy_engine.detection.detectors import iter_spans
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native._text_redact_kernel import merge_text_redact_spans
from decoy_engine.transforms.text_mask import mask_cell
from tests.native._chunked_entry_support import force_whole_oracle
from tests.native.text_splice.test_text_redact_routes import DRIVERS

ROUTES = ["unified", "chunked", "sequential", "out_of_core"]

# (sentence, output with token "<X>")
LEAKED_BEFORE = [
    ("555-867-5309 at 42 Oak Street", "<X><X>"),
    ("555-867-5309 42 Oak Street", "<X><X>"),
    ("123-45-6789 42 Oak St", "<X><X>"),
    ("555 867 5309 at 42 Oak Street", "<X><X>"),
    ("5558675309 42 Oak St", "<X> <X>"),
    ("555-867-5309 or at 42 Oak Street", "<X><X>"),
    ("call 555-867-5309 or mail 42 Oak Street, thanks", "call <X><X>, thanks"),
]
WHOLE_ADDRESSES = [
    ("42 Route 66 Road", "<X>"),
    ("100 County Road 5 Lane", "<X>"),
    ("Unit 5 42 Oak St", "Unit <X>"),
    ("1 5th Avenue", "<X>"),
]
# These have no partial overlap, so the output is what origin/main produced.
UNCHANGED = [
    ("Apt 3-12 Oak Street", "Apt 3-<X>"),
    ("1.5 12 Oak Street", "1.<X>"),
    ("a@b.com at 42 Oak Street", "<X> at <X>"),
    ("555-867-5309, 42 Oak Street", "<X>, <X>"),
]
ALL = LEAKED_BEFORE + WHOLE_ADDRESSES + UNCHANGED
LEFTOVERS = ("Oak", "Street", " St", "42", "Route", "Road", "Lane", "Avenue", "5th", "867")


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    force_whole_oracle(monkeypatch)


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_leaves_no_house_number_or_street_word(route: str, tmp_path: Path) -> None:
    cells = [t for t, _ in ALL]
    out = DRIVERS[route](tmp_path, [cells], {"detectors": [], "token": "<X>"})
    assert out.values == [o for _, o in ALL]
    for value in out.values:
        assert not any(word in value for word in LEFTOVERS)


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_labels_the_phone_and_the_street_tail(route: str, tmp_path: Path) -> None:
    cfg = {"detectors": [], "label_token": True}
    out = DRIVERS[route](tmp_path, [["555-867-5309 42 Oak Street"]], cfg)
    assert out.values == ["[REDACTED:us_phone][REDACTED:street_address]"]


def _direct(mode: str, monkeypatch: pytest.MonkeyPatch, **kw: Any) -> tuple[list[Any], bool]:
    if mode == "arrow" and ks.load_text_span_splice() is None:
        pytest.skip("no compatible companion splice entry on this node")
    if mode in ("python", "candidates"):
        monkeypatch.setattr(ks, "load_text_span_splice", lambda: None)
    if mode == "python":
        monkeypatch.setattr(ks, "load_text_redact_kernel", lambda: None)
    values, ran = ks.splice_text_redact(
        pa.array([t for t, _ in ALL], type=pa.string()), detectors=None, **kw
    )
    return values.to_pylist(), ran


@pytest.mark.parametrize("mode", ["python", "candidates", "arrow"])
def test_the_scalar_kernels_agree_in_every_companion_mode(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    got, ran = _direct(mode, monkeypatch, token="<X>", label_token=False)
    assert got == [o for _, o in ALL]
    assert ran is (mode == "arrow")  # only the Arrow splice reports a Rust run


@pytest.mark.parametrize(("text", "_out"), ALL, ids=[a[0] for a in ALL])
def test_the_merge_matches_iter_spans_with_the_flag(text: str, _out: str) -> None:
    want = iter_spans(text, None, keep_partial_tails=True)
    got = merge_text_redact_spans(text, None, rust_candidates=None, keep_partial_tails=True)
    assert got == want
    default = iter_spans(text, None)
    assert merge_text_redact_spans(text, None, rust_candidates=None) == default


def test_the_default_sweep_drops_the_overlapped_span_and_text_mask_asks_for_the_tail() -> None:
    text = "555-867-5309 42 Oak Street"
    assert [(s.detector_id, s.start, s.end) for s in iter_spans(text)] == [("us_phone", 0, 12)]
    strategies = {"us_phone": "redact", "street_address": "redact"}
    masked = mask_cell(
        text,
        b"\xab" * 32,
        strategy_map=strategies,
        unmatched_span_policy="passthrough",
        token="<X>",
    )
    assert masked == "<X><X>"  # the street tail is masked (QA-MASK-5)


def _raw_candidates(text: str) -> list[tuple[int, int]]:
    out = []
    for _det_id, (regex, validator) in det._SPAN_DETECTORS.items():
        for m in regex.finditer(text):
            if validator is None or validator(m.group(0)):
                out.append((m.start(), m.end()))
    return out


def test_every_character_inside_a_candidate_lands_in_a_resolved_span() -> None:
    rng = random.Random(20261208)
    pieces = [
        "555-867-5309",
        "123-45-6789",
        "5558675309",
        "a@b.com",
        "10.0.0.1",
        "42 Oak Street",
        "7 Main St",
        "100 County Road 5 Lane",
        "at",
        "or",
        "12345",
        "call",
        ",",
    ]
    for _ in range(400):
        text = " ".join(rng.choice(pieces) for _ in range(rng.randint(1, 6)))
        spans = iter_spans(text, None, keep_partial_tails=True)
        covered = {i for s in spans for i in range(s.start, s.end)}
        for start, end in _raw_candidates(text):
            assert set(range(start, end)) <= covered
        for a, b in itertools.pairwise(spans):
            assert a.end <= b.start
        for s in spans:
            assert s.matched_text == text[s.start : s.end]
            assert re.fullmatch(r"[a-z_0-9]+", s.detector_id)
