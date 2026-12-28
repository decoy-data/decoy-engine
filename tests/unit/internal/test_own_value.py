"""NO-OWN-VALUE S0a: the union identity, the canonical key and the canonical domain.

Synthetic values only; no assertion message carries a cell value.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.internal.cell_atoms import CellNotComparableError
from decoy_engine.internal.cell_identity import identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.own_value import (
    canonical_domain,
    canonical_key,
    own_value_rows,
    validator_identical,
)


def _col(*cells: object) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


def _scan_bit(a: object, b: object) -> bool:
    try:
        return identity_facts(_col(a), _col(b)).identical == 1
    except (CellNotComparableError, UnreadableCellError):
        return False


def _val_bit(a: object, b: object) -> bool:
    if a is None or b is None:
        return False
    return validator_identical(a, b)


def _text_bit(a: object, b: object) -> bool:
    """Two text keys that differ only in letter case. Numbers keep the two pair rules."""
    if a is None or b is None or isinstance(canonical_key(a), float):
        return False
    return str(a).casefold() == str(b).casefold()


TYPED = [
    "a",
    "1",
    "1.0",
    "TX",
    "tx",
    1,
    2,
    1.0,
    2.5,
    Decimal("1"),
    True,
    False,
    dt.date(2020, 1, 1),
    pd.Timestamp("2020-01-01 05:00"),
    pd.Timestamp("2020-01-01 05:00", tz="UTC"),
    None,
]


def test_at_i2_own_value_is_exactly_the_union_of_both_rules() -> None:
    pairs = [(a, b) for a in TYPED for b in TYPED]
    src = _col(*(a for a, _ in pairs))
    out = _col(*(b for _, b in pairs))
    got = own_value_rows(src, out)
    for (a, b), bit in zip(pairs, got, strict=True):
        want = (
            a is not None
            and b is not None
            and (_scan_bit(a, b) or _val_bit(a, b) or _text_bit(a, b))
        )
        assert bool(bit) == want


def test_at_i2_named_cells() -> None:
    def own(a: object, b: object) -> bool:
        return bool(own_value_rows(_col(a), _col(b))[0])

    assert own("1.0", "1")
    assert own("TX", "tx")
    assert not own(None, "x")
    assert not own("x", None)
    assert not own(None, None)


def test_at_i2_pandas_and_arrow_agree() -> None:
    src = ["1.0", "TX", "5", None, "a"]
    out = ["1", "tx", "5.0", "x", "a"]
    from_pandas = own_value_rows(pd.Series(src, dtype=object), pd.Series(out, dtype=object))
    from_arrow = own_value_rows(pa.array(src), pa.array(out))
    assert list(from_pandas) == list(from_arrow) == [True, True, True, False, True]


def test_at_i2_a_huge_integer_with_no_float_form_is_not_own() -> None:
    big = 10**400
    assert list(own_value_rows(_col(big, big), _col(big + 1, big))) == [False, True]


def test_at_i2_a_pair_neither_reader_can_hold_is_false_and_leaves_neighbours_alone() -> None:
    record = np.zeros(1, dtype=[("a", "i4")])[0]
    mask = own_value_rows(_col(record, "x", "1"), _col(record, "y", "1.0"))
    assert list(mask) == [False, False, True]


def test_at_i2_length_mismatch_is_refused() -> None:
    with pytest.raises(ValueError, match="differ in length"):
        own_value_rows(_col(1), _col(1, 2))


def test_at_i5_key_equality_is_reflexive_symmetric_and_transitive() -> None:
    cells: list[Any] = [c for c in TYPED if c is not None]
    keys = [canonical_key(c) for c in cells]
    for i, a in enumerate(keys):
        assert a == a
        for b in keys:
            assert (a == b) == (b == a)
            for c in keys:
                if a == b and b == c:
                    assert a == c
        assert hash(a) == hash(canonical_key(cells[i]))


def test_at_i5_integer_labels_agree_with_every_spelling() -> None:
    one = canonical_key("1")
    for spelling in (1, 1.0, "1", Decimal("1"), "1.0", b"1", np.int64(1)):
        assert canonical_key(spelling) == one
    assert canonical_key(2) != one
    assert canonical_key(b"10") == canonical_key(10)


def test_at_i5_text_and_nan_key_as_folded_text() -> None:
    assert canonical_key("TX") == canonical_key("tx")
    assert canonical_key("nan") == "nan"
    assert canonical_key(float("nan")) == "nan"
    assert canonical_key(True) == "true"
    assert canonical_key(True) != canonical_key(1)


def test_at_i5_undecodable_bytes_refuse_value_free() -> None:
    with pytest.raises(UnreadableCellError) as caught:
        canonical_key(b"\xff12")
    assert "12" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_at_i5_authority_matches_outside_the_key_are_pinned() -> None:
    def own(a: object, b: object) -> bool:
        return bool(own_value_rows(_col(a), _col(b))[0])

    assert canonical_key(True) != canonical_key("1") and own(True, "1")
    assert canonical_key(False) != canonical_key("0") and own(False, "0")
    f32 = np.float32(0.1)
    assert canonical_key(f32) == canonical_key("0.1") and own(f32, "0.1")
    d = Decimal("1.5")
    assert canonical_key(d) != canonical_key("Decimal('1.5')") and own(d, "Decimal('1.5')")
    day = dt.date(2020, 1, 1)
    assert canonical_key(day) != canonical_key("2020-01-01 00:00:00")
    assert canonical_key(day) == canonical_key("2020-01-01") and own(day, "2020-01-01")


def test_canonical_domain_groups_slots_and_keeps_duplicates() -> None:
    domain = canonical_domain(["1", 1, "1.0", "b", "b", True])
    assert domain.size == 6
    assert domain.distinct == 3
    assert list(domain.slots[canonical_key(1)]) == [0, 1, 2]
    assert list(domain.slots["b"]) == [3, 4]
    assert list(domain.slots["true"]) == [5]


def test_canonical_domain_of_nothing_is_empty() -> None:
    domain = canonical_domain([])
    assert (domain.size, domain.distinct) == (0, 0)


def test_canonical_domain_refuses_undecodable_bytes() -> None:
    with pytest.raises(UnreadableCellError):
        canonical_domain(["a", b"\xff"])


def test_validator_identical_keeps_its_scalar_verdicts() -> None:
    assert validator_identical("1", 1)
    assert validator_identical(1, 1.0)
    assert not validator_identical("a", None)
    assert not validator_identical("a", "b")
    assert not validator_identical("a", 1)


def test_at_i2_a_pandas_duration_reads_as_the_validator_reads_it() -> None:
    day = pd.Series(pd.to_timedelta([1], unit="D")).astype("timedelta64[us]")
    assert list(own_value_rows(day, pa.array(["1 day, 0:00:00"]))) == [True]


def test_at_i2_a_valid_nan_is_not_a_null_for_the_validator_half() -> None:
    src = pa.array(["nan", "nan"])
    assert list(own_value_rows(src, pa.array([float("nan"), None], pa.float64()))) == [True, False]


def test_at_i2_an_object_column_holding_pd_na_is_null_to_the_validator() -> None:
    assert list(own_value_rows(_col("<NA>"), _col(pd.NA))) == [False]


def test_at_i2_a_pandas_nan_is_null_and_only_the_arrow_column_keeps_it() -> None:
    # The pinned limit: pandas cannot tell NaN from null, so the Arrow column is the way to
    # keep a valid NaN. Its docstring names this.
    arrow = pa.array([float("nan"), None], pa.float64())
    text = pa.array(["nan", "nan"])
    assert list(own_value_rows(text, arrow)) == [True, False]
    assert list(own_value_rows(text, arrow.to_pandas())) == [False, False]
