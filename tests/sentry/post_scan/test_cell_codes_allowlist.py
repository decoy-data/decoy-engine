"""The own-value lane takes a shortcut only for an entry in the registries of `internal/cell_codes.py`.

The registries are the dispatch tables and the names below are read from them. A join key claims
"a pair that shares no key cannot be the same value". This sentry pins the registries and proves
each entry, so a new entry needs a new row here. Synthetic values only.
"""

from __future__ import annotations

import ast
import datetime as dt
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.internal import cell_codes
from decoy_engine.internal.cell_codes import (
    ARROW_EXACT,
    EXACT_NAMES,
    KEY_TYPES,
    PAIR_TYPES,
    PANDAS_EXACT,
    exact_codes,
    join_keys,
    row_codes,
)
from decoy_engine.internal.own_value import _whole, own_value_rows
from tests.sentry.post_scan._scan import SRC
from tests.unit.generation.pool._shared_columns import (
    exact_fixtures,
    no_code_columns,
    shared_columns,
)

PINNED_NAMES = (
    "arrow-dictionary",
    "arrow-integer",
    "arrow-boolean",
    "arrow-string",
    "arrow-date32",
    "arrow-timestamp",
    "arrow-decimal128",
    "arrow-float",
    "pandas-category",
    "pandas-declared",
    "pandas-object-text",
)
PINNED_PAIR_TYPES = (
    "str",
    "int",
    "bool",
    "numpy.bool",
    "numpy.int8",
    "numpy.int16",
    "numpy.int32",
    "numpy.int64",
    "numpy.uint8",
    "numpy.uint16",
    "numpy.uint32",
    "numpy.uint64",
)
PINNED_KEY_TYPES = ("str", "int", "bool")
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


def _qualified(kind: type) -> str:
    name = kind.__name__.rstrip("_")  # numpy 1 spells it bool_, numpy 2 bool
    return name if kind.__module__ == "builtins" else f"{kind.__module__}.{name}"


def test_the_registries_are_pinned() -> None:
    assert EXACT_NAMES == PINNED_NAMES
    assert tuple(_qualified(t) for t in PAIR_TYPES) == PINNED_PAIR_TYPES
    assert tuple(_qualified(t) for t in KEY_TYPES) == PINNED_KEY_TYPES
    assert tuple(e.name for e in (*ARROW_EXACT, *PANDAS_EXACT)) == EXACT_NAMES


def test_every_entry_has_a_fixture_and_every_fixture_gets_codes() -> None:
    fixtures = exact_fixtures()
    assert set(fixtures) == set(EXACT_NAMES)
    for name, columns in fixtures.items():
        assert columns, name
        for column in columns:
            assert exact_codes(column)[1] is not None, name


def _as_object(column: Any) -> pd.Series:
    values = column.to_pylist() if isinstance(column, (pa.Array, pa.ChunkedArray)) else list(column)
    return _col(*(str(v) for v in values))


def _shuffled(column: pd.Series, seed: int) -> pd.Series:
    order = np.random.default_rng(seed).permutation(len(column))
    return column.iloc[order].reset_index(drop=True)


def _same_length(column: Any, other: pd.Series) -> pd.Series:
    cells = other.tolist()
    return _col(*(cells[i % len(cells)] for i in range(len(column))))


def test_the_lane_equals_the_whole_column_check_on_every_pair_of_entries() -> None:
    flat = shared_columns()
    for a_name, a in flat.items():
        for b_name, b in flat.items():
            n = min(len(a), len(b))
            left = a.slice(0, n) if isinstance(a, (pa.Array, pa.ChunkedArray)) else a.iloc[:n]
            right = b.slice(0, n) if isinstance(b, (pa.Array, pa.ChunkedArray)) else b.iloc[:n]
            assert own_value_rows(left, right).tolist() == _whole(left, right).tolist(), (
                a_name,
                b_name,
            )
    for a_name, a in flat.items():
        labels = _as_object(a)
        for seed in range(3):
            drawn = _same_length(a, _shuffled(labels, seed))
            assert own_value_rows(a, drawn).tolist() == _whole(a, drawn).tolist(), a_name
            assert own_value_rows(drawn, a).tolist() == _whole(drawn, a).tolist(), a_name


COARSER = {
    "NUL text": (_col("acct\0A", "acct\0B"), 2),
    "signed zero": (pa.array([0.0, -0.0], pa.float64()), 2),
    "NaN payload": (
        pa.array(
            np.array([0x7FF8000000000001, 0x7FF8000000000002], dtype=np.int64).view(np.float64)
        ),
        2,
    ),
    "one ulp float32": (
        pa.array([np.float32(1), np.nextafter(np.float32(1), np.float32(2))], pa.float32()),
        2,
    ),
    "dictionary indices with equal text": (
        pa.DictionaryArray.from_arrays(pa.array([0, 1]), pa.array(["a", "b"])),
        2,
    ),
    "unused dictionary entry": (
        pa.DictionaryArray.from_arrays(pa.array([0, 0]), pa.array(["a", "b"])),
        1,
    ),
}


@pytest.mark.parametrize("name", list(COARSER))
def test_a_coarser_key_would_merge_rows_the_codes_keep_apart(name: str) -> None:
    column, distinct = COARSER[name]
    codes = exact_codes(column)[1]
    assert codes is not None
    assert len(set(codes.tolist())) == distinct


@pytest.mark.parametrize("name", list(no_code_columns()))
def test_a_column_off_the_registry_gets_no_codes(name: str) -> None:
    assert exact_codes(no_code_columns()[name])[1] is None


def test_an_encoder_that_fails_gives_no_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(raw: Any) -> Any:
        raise pa.ArrowInvalid("x")

    monkeypatch.setattr(cell_codes, "_codes", boom)
    assert exact_codes(pa.array([1, 2]))[1] is None


def test_a_chunked_pandas_arrow_column_gets_codes() -> None:
    chunks = pa.chunked_array([[1, 2], [1, 3]], type=pa.int64())
    column = pd.Series(pd.arrays.ArrowExtensionArray(chunks))
    assert row_codes(column).codes.tolist() == [0, 1, 0, 2]


def test_only_cell_codes_encodes_and_no_pool_module_dedupes_cells() -> None:
    codes_tree = ast.parse((SRC / "internal/cell_codes.py").read_text())
    names = [
        n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        for n in ast.walk(codes_tree)
        if isinstance(n, ast.Call)
    ]
    assert names.count("dictionary_encode") == 1
    assert "factorize" not in names
    for path in (SRC / "generation/pool").glob("_own_*.py"):
        text = path.read_text()
        for banned in ("per_pair", "factorize", "dictionary_encode", "np.unique("):
            assert banned not in text, (path.name, banned)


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
