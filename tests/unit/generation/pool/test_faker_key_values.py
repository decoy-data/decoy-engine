"""KEY-ONE E3 review: the one faker key boundary (`faker_key_bytes`) and the pinned Unicode data.

The hash strategies keep refusing floats and naive timestamps; only the faker key path reads them.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.pool._canonicalize import (
    PINNED_UNICODE_VERSION,
    _canonicalize_source,
    _encode_int,
    faker_key_bytes,
)
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._sampler import derive_pool_indices
from tests.native.test_derive_index_kat import _build_case_array, _fixture

ROOT = Path(__file__).resolve().parents[4]
KEY = bytes(range(32))


@pytest.mark.parametrize(
    ("value", "expected_hex"),
    [
        (1.5, "ff013ff8000000000000"),
        (-1.5, "ff01bff8000000000000"),
        (np.float32(0.5), "ff013fe0000000000000"),
        (float("nan"), "ff017ff8000000000000"),
        (-float("nan"), "ff017ff8000000000000"),
        (float("inf"), "ff017ff0000000000000"),
        (float("-inf"), "ff01fff0000000000000"),
        (0.0, "0000000100"),
        (-0.0, "0000000100"),
        (3.0, "0000000103"),
        (-7.0, "00000001f9"),
        (float(2**54), _encode_int(2**54).hex()),
        (1e300, _encode_int(int(1e300)).hex()),
        (datetime(2024, 1, 2, 3, 4, 5), "ff02" + _encode_int(1704164645 * 10**9).hex()),
        (pd.Timestamp("2024-01-02 03:04:05"), "ff02" + _encode_int(1704164645 * 10**9).hex()),
        (
            pd.Timestamp("2024-01-02 03:04:05.000000007"),
            "ff02" + _encode_int(1704164645 * 10**9 + 7).hex(),
        ),
    ],
)
def test_faker_key_bytes_is_pinned(value: Any, expected_hex: str) -> None:
    """The exact derivation input of each float and naive timestamp (a frozen contract)."""
    assert faker_key_bytes(value).hex() == expected_hex


def test_one_instant_at_any_precision_is_one_key() -> None:
    at_s = pd.Timestamp("2024-01-02 03:04:05").as_unit("s")
    at_ns = pd.Timestamp("2024-01-02 03:04:05").as_unit("ns")
    assert (
        faker_key_bytes(at_s)
        == faker_key_bytes(at_ns)
        == faker_key_bytes(datetime(2024, 1, 2, 3, 4, 5))
    )


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        0,
        7,
        -128,
        2**70,
        "text",
        "",
        "f64:3ff8000000000000",
        "ts:2024-01-02T03:04:05",
        date(2024, 1, 2),
        Decimal("1.50"),
        datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
    ],
)
def test_old_domains_keep_their_canonical_bytes(value: Any) -> None:
    assert faker_key_bytes(value) == _canonicalize_source(value)


def test_no_text_spelling_collides_with_a_float_or_timestamp_key() -> None:
    """A float or naive timestamp key starts with 0xFF, which no UTF-8 text can start with, so the
    literal text spellings the old encoding used no longer alias."""
    for value, spelling in (
        (1.5, "f64:3ff8000000000000"),
        (datetime(2024, 1, 2, 3, 4, 5), "ts:2024-01-02T03:04:05"),
    ):
        key = faker_key_bytes(value)
        assert key[0] == 0xFF
        with pytest.raises(UnicodeDecodeError):
            key.decode("utf-8")
        assert key != faker_key_bytes(spelling)
        series = pd.Series([value])
        text = pd.Series([spelling])
        for pool in (2**56, 10**6):
            assert (
                derive_pool_indices(series, seed=KEY, namespace="t.c", pool_size=pool)[0]
                != derive_pool_indices(text, seed=KEY, namespace="t.c", pool_size=pool)[0]
            )


@settings(max_examples=200, deadline=None)
@given(
    st.one_of(
        st.text(),
        st.booleans(),
        st.integers(min_value=-(2**4000), max_value=2**4000),
        st.dates(),
        st.datetimes(timezones=st.just(timezone.utc)),
        st.decimals(allow_nan=False, allow_infinity=False),
    )
)
def test_no_old_domain_key_starts_with_the_new_tag(value: Any) -> None:
    key = faker_key_bytes(value)
    assert key == _canonicalize_source(value)
    assert key[:1] != b"\xff"


def test_kat_bytes_equal_the_canonical_source_of_every_case() -> None:
    """The compiled kernel keys the KAT domains from its own canonicalizer; `faker_key_bytes` must
    equal the recorded canonical hex for every case, so native and Python hash the same bytes."""
    for case in _fixture()["cases"]:
        values = _build_case_array(case).to_pylist()
        for value, recorded in zip(values, case["expected_canonical_source_hex"], strict=True):
            if value is None:
                assert recorded is None
                continue
            assert faker_key_bytes(value).hex() == recorded, case["name"]


def test_the_hash_canonicalizer_still_refuses_floats_and_naive_timestamps() -> None:
    """Other strategies are not loosened: the faker key path is the only reader of the new keys."""
    with pytest.raises(GenerationError) as flt:
        _canonicalize_source(1.5)
    assert flt.value.code == "float_canonicalization_unsupported"
    with pytest.raises(GenerationError) as ts:
        _canonicalize_source(datetime(2024, 1, 2))
    assert ts.value.code == "timezone_naive_datetime"


def _indices(values: list[Any], dtype: Any = None) -> list[int]:
    series = pd.Series(values, dtype=dtype)
    return derive_pool_indices(series, seed=KEY, namespace="t.c", pool_size=10**6).tolist()


def test_float_source_picks_by_value() -> None:
    """Repeats agree, -0.0 is 0.0, an integral float keys like the integer, order is free."""
    out = _indices([1.5, 2.25, 1.5, 0.0, -0.0, 3.0])
    assert out[0] == out[2] != out[1]
    assert out[3] == out[4]
    assert out[5] == _indices([3], dtype="int64")[0]
    assert _indices([2.25, 1.5]) == [out[1], out[0]]


def test_integral_floats_beyond_2_pow_53_key_like_the_integer() -> None:
    for exponent in (53, 54, 62):
        assert _indices([float(2**exponent)]) == _indices([2**exponent], dtype="int64")
    assert _indices([float(2**64)], dtype=object) == _indices([2**64], dtype=object)


def test_naive_timestamp_source_picks_by_value() -> None:
    values = [datetime(2024, 1, 1, 10), datetime(2024, 1, 2), datetime(2024, 1, 1, 10)]
    out = _indices(values, dtype="datetime64[ns]")
    assert out[0] == out[2] != out[1]
    assert _indices(values, dtype=object) == out
    aware = _indices([datetime(2024, 1, 1, 10, tzinfo=timezone.utc)], dtype=object)
    assert aware != out[:1]


def test_mixed_object_column_of_floats_ints_and_strings_is_refused() -> None:
    with pytest.raises(GenerationError) as caught:
        _indices([1.5, 7, "x", 1.5])
    assert caught.value.code == "key_column_mixed_types"


# --- Pinned Unicode data (native vs Python route) --------------------------------------------

# U+105D2 U+0307 composes to U+105C9 only in Unicode 16 and later data.
NEW_COMPOSITION = "\U000105d2̇"
COMPOSED = "\U000105c9"


def test_canonicalizer_normalizes_with_the_pinned_unicode_data() -> None:
    assert _canonicalize_source(NEW_COMPOSITION) == COMPOSED.encode("utf-8")
    assert _canonicalize_source(NEW_COMPOSITION) == _canonicalize_source(COMPOSED)
    assert _canonicalize_source("café") == "café".encode()


def test_pinned_unicode_version_matches_the_native_crate_tables() -> None:
    """One Unicode version for both routes: the Python pin equals the table version the parity
    pin records for the locked normalization crate."""
    lock = (ROOT / "decoy-engine-native" / "Cargo.lock").read_text(encoding="utf-8")
    locked = re.search(r'name = "unicode-normalization"\nversion = "([^"]+)"', lock)
    assert locked is not None
    parity = (ROOT / "tests" / "parity" / "test_phase_d_d1a_hash_native.py").read_text()
    recorded = re.search(rf'"{re.escape(locked[1])}": \(\((\d+), (\d+), (\d+)\)', parity)
    assert recorded is not None, "record the crate's table version in the parity pin"
    assert ".".join(recorded.groups()) == PINNED_UNICODE_VERSION
