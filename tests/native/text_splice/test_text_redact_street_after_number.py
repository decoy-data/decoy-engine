"""QA-MASK-2: a street address after a phone number or SSN is redacted on every route.

The street pattern used to start its house number inside the tail of the earlier number
("5309 at 42 Oak Street"). The overlap sweep kept the phone span and dropped the street span, so
the address survived. All text is made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine.detection.detectors import iter_spans
from decoy_engine.execution.native._text_redact_kernel import merge_text_redact_spans
from tests.native._chunked_entry_support import force_whole_oracle
from tests.native.text_splice.test_text_redact_routes import DRIVERS

STREET = "42 Oak Street"
# (sentence, expected output under label_token=False with token "<X>")
CASES = [
    ("555-867-5309 at 42 Oak Street", "<X> at <X>"),
    ("123-45-6789 at 42 Oak Street", "<X> at <X>"),
    ("a@b.com at 42 Oak Street", "<X> at <X>"),
    ("555-867-5309 or at 42 Oak Street", "<X> or at <X>"),
    ("555-867-5309, 42 Oak Street", "<X>, <X>"),
    ("555-867-5309. 42 Oak Street", "<X>. <X>"),
    ("555 867 5309 at 42 Oak Street", "<X> at <X>"),
    ("(555) 867-5309 at 42 Oak Street", "<X> at <X>"),
]
IDS = [c[0] for c in CASES]
# Real addresses with numbers inside, or a unit number before the house number: nothing of the
# house number or street words may survive. The span may start one number earlier.
ADDRESSES = [
    ("42 Route 66 Road", "<X>"),
    ("100 County Road 5 Lane", "<X>"),
    ("1 5th Avenue", "<X>"),
    ("12 34th Street", "<X>"),
    ("Unit 5 42 Oak St", "Unit <X>"),
    ("Suite 200 1 Main Street", "Suite <X>"),
]
LEFTOVERS = (
    "Route",
    "Road",
    "County",
    "Lane",
    "Avenue",
    "Street",
    "Oak",
    "Main",
    "42",
    "66",
    "5th",
)


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    force_whole_oracle(monkeypatch)


@pytest.mark.parametrize(("text", "_out"), CASES, ids=IDS)
def test_the_street_span_starts_at_the_house_number(text: str, _out: str) -> None:
    street = iter_spans(text, ["street_address"])
    assert [s.matched_text for s in street] == [STREET]
    for spans in (iter_spans(text), merge_text_redact_spans(text, None, rust_candidates=None)):
        assert any(s.detector_id == "street_address" and s.matched_text == STREET for s in spans)


@pytest.mark.parametrize(("text", "_out"), ADDRESSES, ids=[a[0] for a in ADDRESSES])
def test_a_whole_address_is_one_street_span(text: str, _out: str) -> None:
    for spans in (iter_spans(text), merge_text_redact_spans(text, None, rust_candidates=None)):
        [span] = [s for s in spans if s.detector_id == "street_address"]
        assert span.matched_text in text
        assert text.endswith(span.matched_text)
        assert span.matched_text.endswith(text.split()[-1])


@pytest.mark.parametrize("route", ["unified", "chunked", "sequential", "out_of_core"])
def test_every_route_redacts_whole_addresses(route: str, tmp_path: Path) -> None:
    out = DRIVERS[route](tmp_path, [[t for t, _ in ADDRESSES]], {"detectors": [], "token": "<X>"})
    assert out.values == [o for _, o in ADDRESSES]
    for value in out.values:
        assert not any(word in value for word in LEFTOVERS)


@pytest.mark.parametrize("route", ["unified", "chunked", "sequential", "out_of_core"])
def test_every_route_redacts_the_street_under_the_default_detectors(
    route: str, tmp_path: Path
) -> None:
    out = DRIVERS[route](tmp_path, [[t for t, _ in CASES]], {"detectors": [], "token": "<X>"})
    assert out.values == [o for _, o in CASES]
    assert all("Oak" not in v for v in out.values)


@pytest.mark.parametrize("route", ["unified", "chunked", "sequential", "out_of_core"])
def test_every_route_labels_both_spans_with_label_token(route: str, tmp_path: Path) -> None:
    cfg = {"detectors": [], "label_token": True}
    out = DRIVERS[route](tmp_path, [["555-867-5309 at 42 Oak Street"]], cfg)
    assert out.values == ["[REDACTED:us_phone] at [REDACTED:street_address]"]
