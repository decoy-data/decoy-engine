"""KEY-ONE E3 review: the keyed faker's key for floats and naive timestamps, and the pinned
Unicode data of the derive-input canonicalizer.

The hash strategies keep refusing floats and naive timestamps; only the faker key path reads them.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.generation.pool._canonicalize import (
    PINNED_UNICODE_VERSION,
    _canonicalize_source,
    faker_key_values,
)
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._sampler import derive_pool_indices

ROOT = Path(__file__).resolve().parents[4]
KEY = bytes(range(32))


def _key(value: Any) -> Any:
    return faker_key_values([value])[0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.5, "f64:3ff8000000000000"),
        (-1.5, "f64:bff8000000000000"),
        (np.float32(0.5), "f64:3fe0000000000000"),
        (float("nan"), "f64:7ff8000000000000"),
        (-float("nan"), "f64:7ff8000000000000"),
        (float("inf"), "f64:7ff0000000000000"),
        (float("-inf"), "f64:fff0000000000000"),
        (1e300, "f64:7e37e43c8800759c"),
        (0.0, 0),
        (-0.0, 0),
        (3.0, 3),
        (-7.0, -7),
        (float(2**53), 2**53),
        (float(2**54), "f64:4350000000000000"),
        (datetime(2024, 1, 2, 3, 4, 5), "ts:2024-01-02T03:04:05"),
        (datetime(2024, 1, 2, 3, 4, 5, 250000), "ts:2024-01-02T03:04:05.250000"),
        (pd.Timestamp("2024-01-02 03:04:05"), "ts:2024-01-02T03:04:05"),
    ],
)
def test_key_encoding_is_pinned(value: Any, expected: Any) -> None:
    """The exact key of each float and naive timestamp. A change here moves every fake keyed on
    such a column, so the table is a frozen contract."""
    assert _key(value) == expected
    assert type(_key(value)) is type(expected)


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        7,
        "text",
        date(2024, 1, 2),
        datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        None,
    ],
)
def test_every_other_value_passes_through_unchanged(value: Any) -> None:
    assert _key(value) is value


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
    """A float column that failed with float_canonicalization_unsupported now keys by value:
    repeats agree, -0.0 is 0.0, an integral float keys like the integer, order does not matter."""
    out = _indices([1.5, 2.25, 1.5, 0.0, -0.0, 3.0, float("nan")])
    assert out[0] == out[2] != out[1]
    assert out[3] == out[4]
    assert out[5] == _indices([3], dtype="int64")[0]
    assert _indices([2.25, 1.5]) == [out[1], out[0]]


def test_naive_timestamp_source_picks_by_wall_clock_value() -> None:
    values = [datetime(2024, 1, 1, 10), datetime(2024, 1, 2), datetime(2024, 1, 1, 10)]
    out = _indices(values, dtype="datetime64[ns]")
    assert out[0] == out[2] != out[1]
    # The same wall clock as an object column of datetimes keys alike: no zone enters the key.
    assert _indices(values, dtype=object) == out
    aware = _indices([datetime(2024, 1, 1, 10, tzinfo=timezone.utc)], dtype=object)
    assert aware != out[:1]


def test_mixed_object_column_of_floats_ints_and_strings_keys() -> None:
    out = _indices([1.5, 7, "x", 1.5])
    assert out[0] == out[3]
    assert out[1] == _indices([7])[0]


# --- Pinned Unicode data (native vs Python route) --------------------------------------------

# U+105D2 U+0307 composes to U+105C9 only in Unicode 16 and later data.
NEW_COMPOSITION = "\U000105d2̇"
COMPOSED = "\U000105c9"


def test_canonicalizer_normalizes_with_the_pinned_unicode_data() -> None:
    """The interpreter's own `unicodedata` leaves the pair alone on Python 3.12 and older; the
    canonicalizer composes it, as the native normalizer does."""
    assert _canonicalize_source(NEW_COMPOSITION) == COMPOSED.encode("utf-8")
    assert _canonicalize_source(NEW_COMPOSITION) == _canonicalize_source(COMPOSED)
    assert _canonicalize_source("café") == "café".encode()


def test_pinned_unicode_version_matches_the_native_crate_tables() -> None:
    """One Unicode version for both routes: the Python pin equals the table version the parity
    pin records for the locked normalization crate (that pin is checked against the crate's own
    tables.rs where the cargo registry is present)."""
    lock = (ROOT / "decoy-engine-native" / "Cargo.lock").read_text(encoding="utf-8")
    locked = re.search(r'name = "unicode-normalization"\nversion = "([^"]+)"', lock)
    assert locked is not None
    parity = (ROOT / "tests" / "parity" / "test_phase_d_d1a_hash_native.py").read_text()
    recorded = re.search(rf'"{re.escape(locked[1])}": \(\((\d+), (\d+), (\d+)\)', parity)
    assert recorded is not None, "record the crate's table version in the parity pin"
    assert ".".join(recorded.groups()) == PINNED_UNICODE_VERSION
