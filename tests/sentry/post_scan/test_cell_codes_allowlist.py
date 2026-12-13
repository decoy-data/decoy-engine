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

from decoy_engine.internal import cell_codes, own_value
from decoy_engine.internal.cell_codes import (
    ARROW_EXACT,
    EXACT_NAMES,
    KEY_TYPES,
    PAIR_TYPES,
    PANDAS_EXACT,
    join_keys,
    lane_column,
    row_codes,
)
from decoy_engine.internal.own_value import _whole, own_value_rows
from tests.sentry.post_scan._scan import SRC
from tests.unit.generation.pool._shared_columns import (
    ZONE,
    exact_fixtures,
    no_code_columns,
    shared_columns,
)

# A new name widens the fast lane and needs owner sign-off. The list may only shrink.
PINNED_NAMES = (
    "arrow-integer",
    "arrow-boolean",
    "arrow-string",
    "arrow-decimal128",
    "arrow-float",
    "arrow-date32",
    "arrow-timestamp",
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
            assert lane_column(column) is not None, name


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
    "pandas float signed zero": (pd.Series([0.0, -0.0]), 2),
    "zoned pandas column": (
        pd.Series(pd.to_datetime(["2020-01-01 01:00", "2020-01-01 02:00"]).tz_localize(ZONE)),
        2,
    ),
}


def _codes_of(column: Any) -> Any:
    found = lane_column(column)
    return None if found is None else cell_codes._codes(found[1])


@pytest.mark.parametrize("name", list(COARSER))
def test_a_coarser_key_would_merge_rows_the_codes_keep_apart(name: str) -> None:
    column, distinct = COARSER[name]
    codes = _codes_of(column)
    assert codes is not None
    assert len(set(codes.tolist())) == distinct


def test_an_encoder_that_fails_gives_no_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(array: Any) -> Any:
        raise pa.ArrowInvalid("x")

    entry = cell_codes.Exact("boom", pa.types.is_integer, boom)
    monkeypatch.setattr(cell_codes, "ARROW_EXACT", (entry,))
    assert lane_column(pa.array([1, 2])) is None


def test_a_chunked_pandas_arrow_column_gets_one_code_per_row() -> None:
    chunks = pa.chunked_array([[1, 2], [1, 3]], type=pa.int64())
    column = pd.Series(pd.arrays.ArrowExtensionArray(chunks))
    assert row_codes(column).codes.tolist() == [0, 1, 2, 3]


def _partner(n: int) -> pa.Array:
    return pa.array([f"p{i}" for i in range(n)])


class _Recorder:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.encoded: list[Any] = []
        self.whole: list[tuple[Any, Any]] = []
        real_codes, real_whole = cell_codes._codes, own_value._whole

        def codes(stored: Any) -> Any:
            self.encoded.append(stored)
            return real_codes(stored)

        def whole(source: Any, drawn: Any) -> Any:
            self.whole.append((source, drawn))
            return real_whole(source, drawn)

        monkeypatch.setattr(cell_codes, "_codes", codes)
        monkeypatch.setattr(own_value, "_whole", whole)


@pytest.mark.parametrize("name", list(no_code_columns()))
def test_a_column_off_the_list_is_never_encoded_and_reaches_whole_as_given(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    column = no_code_columns()[name]
    assert lane_column(column) is None
    recorder = _Recorder(monkeypatch)
    partner = _partner(len(column))
    own_value_rows(column, partner)
    own_value_rows(partner, column)
    row_codes(column)
    assert recorder.encoded == []
    assert recorder.whole[0][0] is column and recorder.whole[1][1] is column


def test_only_stored_values_are_coded(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder(monkeypatch)
    for column in shared_columns().values():
        row_codes(column)
        own_value_rows(column, column)
    assert recorder.encoded
    for stored in recorder.encoded:
        assert isinstance(stored, pa.Array)
        kind = stored.type
        assert (
            pa.types.is_integer(kind)
            or pa.types.is_boolean(kind)
            or pa.types.is_string(kind)
            or pa.types.is_large_string(kind)
            or pa.types.is_decimal128(kind)
        )


_SCANNED = ("internal/cell_codes.py", "internal/own_value.py")
_BANNED_ATTRS = {
    "combine_chunks",
    "concat_arrays",
    "unify_dictionaries",
    "factorize",
    "iloc",
    "cat",
}


def _scanned_trees() -> list[tuple[str, ast.Module]]:
    paths = [SRC / name for name in _SCANNED] + sorted((SRC / "generation/pool").glob("_own_*.py"))
    return [(p.name, ast.parse(p.read_text())) for p in paths]


def test_structure_one_encoder_and_no_combining_or_copying() -> None:
    encodes = 0
    for name, tree in _scanned_trees():
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                inside = node
                while inside in parents and not isinstance(inside, ast.FunctionDef):
                    inside = parents[inside]
                in_codes = isinstance(inside, ast.FunctionDef) and inside.name == "_codes"
                if node.attr == "dictionary_encode":
                    assert in_codes, name
                    encodes += 1
                else:
                    assert node.attr not in _BANNED_ATTRS, (name, node.attr)
                    assert node.attr != "indices" or in_codes, (name, node.attr)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "take"
            ):
                owner = node.func.value
                owner_name = owner.id if isinstance(owner, ast.Name) else getattr(owner, "attr", "")
                assert owner_name == "values", (name, owner_name)
    assert encodes == 1


def test_own_now_holds_one_take() -> None:
    for name, tree in _scanned_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_own_now":
                takes = [
                    c
                    for c in ast.walk(node)
                    if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Attribute)
                    and c.func.attr == "take"
                ]
                assert len(takes) == 1, name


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
