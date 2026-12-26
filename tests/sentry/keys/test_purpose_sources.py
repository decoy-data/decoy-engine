"""Sentry: a purpose source is distinct from every canonical input.

The lead of a purpose source is two bytes no canonical key starts with, and the three 0xFF
domains (`PURPOSE_LEAD` and the two tagged key domains) are pairwise distinct.
"""

from __future__ import annotations

import ast
import datetime
import decimal
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.determinism import PURPOSE_LEAD, purpose_source
from decoy_engine.generation.pool import _canonicalize as canon

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_INSTANT = st.datetimes(timezones=st.just(datetime.timezone.utc))
CELLS = st.one_of(
    st.text(),
    st.integers(),
    st.booleans(),
    st.dates(),
    st.datetimes(),
    _INSTANT,
    st.decimals(allow_nan=True),
    st.floats(allow_nan=True),
    st.binary(),  # a bytes cell is keyed on its text form
    st.text().map(lambda tail: PURPOSE_LEAD.decode("latin-1") + tail),
    st.text().map(lambda tail: PURPOSE_LEAD.decode("utf-8", "replace") + tail),
)


@settings(max_examples=400, deadline=None, derandomize=True)
@given(CELLS)
def test_no_key_bytes_start_with_the_purpose_lead(cell: object) -> None:
    assert not canon.faker_key_bytes(cell, surrogatepass=True).startswith(PURPOSE_LEAD)
    if not isinstance(cell, float) and not (
        isinstance(cell, datetime.datetime) and cell.tzinfo is None
    ):
        assert not canon._canonicalize_source(cell, surrogatepass=True).startswith(PURPOSE_LEAD)


def test_a_lone_surrogate_and_a_wide_integer_stay_outside_the_lead() -> None:
    assert canon.faker_key_bytes("\udfff", surrogatepass=True)[:1] == b"\xed"
    assert canon._encode_int(-(2**4096))[:1] == b"\x00"
    assert canon._canonicalize_source(decimal.Decimal("-0E+7"))[:1] < b"\x80"


def test_the_0xff_domains_are_pairwise_distinct_and_the_only_ones() -> None:
    domains = {PURPOSE_LEAD, canon._TAG_FLOAT, canon._TAG_NAIVE_TIMESTAMP}
    assert len(domains) == 3 and all(len(d) == 2 and d[:1] == b"\xff" for d in domains)
    found: dict[bytes, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
                if node.value[:1] == b"\xff" and len(node.value) == 2:
                    found.setdefault(node.value, []).append(path.relative_to(SRC).as_posix())
    assert set(found) == domains, sorted(found.items())
    assert purpose_source("a/v1") == PURPOSE_LEAD + b"a/v1"
    for label in ("", "a" * 256):
        try:
            purpose_source(label)
        except ValueError:
            continue
        raise AssertionError("a purpose label is 1 to 255 ASCII bytes")
