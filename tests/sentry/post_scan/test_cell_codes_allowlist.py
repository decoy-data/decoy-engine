"""The own-value draw takes a shortcut only for an entry on the lists in `internal/cell_codes.py`.

A shared row code claims "these rows get one answer against every label". A join key claims "a
pair that shares no key cannot be the same value". This sentry pins both lists and proves each
entry, so a new entry needs a new row here. Synthetic values only.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from decoy_engine.internal.cell_codes import PAIR_TYPES, SHARED_SOURCES, join_keys, row_codes
from decoy_engine.internal.own_value import own_value_rows
from tests.unit.generation.pool._shared_columns import shared_columns, unshared_columns

PINNED_SOURCES = (
    "arrow-dictionary",
    "arrow-integer",
    "arrow-boolean",
    "arrow-string",
    "arrow-date32",
    "arrow-timestamp",
    "arrow-decimal128",
    "arrow-float32",
    "arrow-float64",
    "pandas-category",
    "pandas-numpy-b-i-u-M-f",
    "pandas-datetimetz",
    "pandas-arrowdtype",
    "pandas-object-one-exact-type-str-int-bool",
)
PINNED_PAIR_TYPES = (
    "str",
    "int",
    "bool",
    "numpy.bool_",
    "numpy.int8",
    "numpy.int16",
    "numpy.int32",
    "numpy.int64",
    "numpy.uint8",
    "numpy.uint16",
    "numpy.uint32",
    "numpy.uint64",
)
PROBES = [
    "0", "-0", "0.0", "1", "1.0", "01", "5", "5.0", "0.1", "0.100000001", "1.50", "2.00", "nan",
    "inf", "TX", "tx", "True", "1e2", "2020-01-01", "2020-01-01 01:00:00+01:00", "2020-01-02",
    "9223372036854775807", "-9223372036854775808",
]  # fmt: skip


def _col(*cells: object) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


def test_the_lists_are_pinned() -> None:
    assert SHARED_SOURCES == PINNED_SOURCES
    assert PAIR_TYPES == PINNED_PAIR_TYPES


def test_every_listed_source_has_a_fixture() -> None:
    assert set(shared_columns()) == set(SHARED_SOURCES)


@pytest.mark.parametrize("name", list(PINNED_SOURCES))
def test_rows_that_share_a_code_get_one_answer_against_every_label(name: str) -> None:
    column = shared_columns()[name]
    coded = row_codes(column)
    assert len(coded.first_row) < len(column) or name == "pandas-category"
    texts = [str(c) for c in coded.cells] + [repr(c) for c in coded.cells]
    for code in range(len(coded.cells)):
        rows = np.flatnonzero(coded.codes == code)
        if isinstance(column, pd.Series):
            sub = column.iloc[rows].reset_index(drop=True)
        else:
            import pyarrow as pa

            sub = column.take(pa.array(rows))
        for label in [*PROBES, *texts]:
            answers = own_value_rows(sub, _col(*([label] * len(rows)))).tolist()
            assert len(set(answers)) == 1


@pytest.mark.parametrize("name", list(unshared_columns()))
def test_a_source_off_the_list_gets_one_code_per_row(name: str) -> None:
    column = unshared_columns()[name]
    assert len(row_codes(column).first_row) == len(column)


def test_an_unused_dictionary_entry_gets_no_code() -> None:
    import pyarrow as pa

    src = pa.DictionaryArray.from_arrays(pa.array([0]), pa.array(["outside", "A"]))
    assert row_codes(src).cells == ["outside"]


PAIR_CELLS = [
    0, 1, -1, 5, 10, 100, 10**30, 2**63, -(2**63), np.int8(5), np.int64(5), np.uint8(5),
    np.uint64(2**64 - 1), True, False, np.bool_(True), np.bool_(False),
    "0", "-0", "0.0", "1", "1.0", "01", "5", "5.0", "1e2", "100", "1e400", " 1", "1_0", "10",
    "True", "true", "False", "nan", "NaN", "inf", "-inf", "Infinity", "TX", "tx", "", "\u0665", "\uff15",
    "1e30", str(10**30), "0x10", "5 ",
]  # fmt: skip


def test_every_pair_the_authority_calls_the_same_shares_a_join_key() -> None:
    keys = [join_keys(c) for c in PAIR_CELLS]
    assert all(k is not None for k in keys)
    for i, a in enumerate(PAIR_CELLS):
        for j, b in enumerate(PAIR_CELLS):
            if bool(own_value_rows(_col(a), _col(b))[0]):
                assert keys[i] & keys[j], (i, j)


@pytest.mark.parametrize(
    "cell",
    [
        0.5,
        np.float32(0.1),
        np.float64(0.5),
        Decimal("1"),
        pd.Timestamp("2020-01-01"),
        dt.date(2020, 1, 1),
        b"a",
        None,
        [1],
    ],
)
def test_every_other_type_is_compared_with_every_label(cell: object) -> None:
    assert join_keys(cell) is None
