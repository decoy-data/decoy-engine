"""E6b: the drain sets each failed cell aside: the frame cell goes missing, the exact value goes to
the run's store, and no byte of the old value stays in the column's backing storage."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._row_errors import (
    RowError,
    drain_row_errors,
    row_error_records,
    set_aside_failed,
)
from decoy_engine.execution.work_order import ExactColumn, ExactOutputs
from decoy_engine.execution.work_order.exact_outputs import Gather

TOP = 2**64 - 1
FITS = 2**53 + 2
STAMP = pd.Timestamp("2031-05-17 03:04:05.123456789", tz="UTC")


def _errors(column: str, *rows: int) -> list[RowError]:
    return [RowError(column=column, row_index=r, trigger="mask_error", reason="r") for r in rows]


def _kept(store: ExactOutputs, row: int, column: str = "x") -> Any:
    return store.failed_cells.overlay("t", row, pa.schema([(column, pa.null())])).get(column)


def _sentinel_free(vacated: pd.Series, *needles: bytes) -> None:
    array = pa.Array.from_pandas(vacated)
    for buffer in array.buffers():
        if buffer is not None:
            for needle in needles:
                assert needle not in buffer.to_pybytes()


def _live(series: pd.Series) -> list[Any]:
    return [None if pd.isna(v) else v for v in series.astype(object).tolist()]


# (name, series, failed position, the exact value kept, sentinel bytes that must leave the column)
_CASES = {
    "object": (pd.Series([1, TOP, None], dtype=object), 1, TOP, ()),
    "uint64_nullable": (
        pd.Series(pd.array([1, TOP, None], dtype="UInt64")),
        1,
        TOP,
        (TOP.to_bytes(8, "little"),),
    ),
    "int64_numpy": (pd.Series([5, FITS, 7]), 1, FITS, (FITS.to_bytes(8, "little"),)),
    "uint64_numpy": (
        pd.Series(np.array([5, TOP, 7], dtype=np.uint64)),
        1,
        TOP,
        (TOP.to_bytes(8, "little"),),
    ),
    "bool_numpy": (pd.Series([True, False, True]), 1, False, ()),
    "float64_numpy": (pd.Series([1.5, 2.5e300, 3.5]), 1, 2.5e300, ()),
    "datetime_tz": (
        pd.Series(pd.to_datetime(["2020-01-01", STAMP, "2021-01-01"], utc=True)),
        1,
        STAMP,
        (),
    ),
    "decimal_object": (
        pd.Series([Decimal("0.5"), Decimal("1.23"), None], dtype=object),
        1,
        Decimal("1.23"),
        (),
    ),
    "arrow_decimal": (
        pd.Series(
            pd.array(
                [Decimal("1.50"), Decimal("9999.99")], dtype=pd.ArrowDtype(pa.decimal128(8, 2))
            )
        ),
        1,
        Decimal("9999.99"),
        ((999999).to_bytes(16, "little"),),
    ),
    "categorical": (pd.Series(pd.Categorical(["a", "SECRET", "a"])), 1, "SECRET", ()),
    "string_python": (
        pd.Series(pd.array(["a", "SECRET", None], dtype="string[python]")),
        1,
        "SECRET",
        (),
    ),
}


@pytest.mark.parametrize("name", list(_CASES))
def test_each_storage_vacates_the_failed_cell_and_keeps_the_survivors(name: str) -> None:
    series, at, value, needles = _CASES[name]
    frame = pd.DataFrame({"x": series, "y": range(len(series))})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", at), table="t", store=store)
    survivors = [i for i in range(len(series)) if i != at]
    assert pd.isna(frame["x"].iloc[at])
    assert _live(frame["x"].iloc[survivors]) == _live(series.iloc[survivors])
    assert _kept(store, at) == value and type(_kept(store, at)) is type(value)
    assert list(frame.columns) == ["x", "y"] and frame["y"].tolist() == [0, 1, 2][: len(series)]
    assert frame.index.equals(series.index)
    if needles:
        _sentinel_free(frame["x"], *needles)


def test_a_nullable_column_zeroes_the_value_under_an_existing_null() -> None:
    hidden, other = 0x1122334455667788, 0x0102030405060708
    arr = pd.arrays.IntegerArray(
        np.array([1, hidden, other], dtype=np.int64), np.array([False, False, True])
    )
    frame = pd.DataFrame({"x": arr})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", 1), table="t", store=store)
    _sentinel_free(frame["x"], hidden.to_bytes(8, "little"), other.to_bytes(8, "little"))
    assert _kept(store, 1) == hidden and frame["x"].tolist()[0] == 1


def test_an_already_masked_cell_with_hidden_bytes_is_scrubbed_and_never_captured() -> None:
    hidden = 0x1122334455667788
    arr = pd.arrays.IntegerArray(np.array([1, hidden], dtype=np.int64), np.array([False, True]))
    frame = pd.DataFrame({"x": arr})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", 1), table="t", store=store)
    _sentinel_free(frame["x"], hidden.to_bytes(8, "little"))
    assert _kept(store, 1) is None


def test_an_existing_null_never_overwrites_an_earlier_capture() -> None:
    frame = pd.DataFrame({"x": pd.Series([1, None], dtype=object)})
    store = ExactOutputs()
    store.set_aside("t", 1, "x", TOP)  # the gate captured it before the drain
    set_aside_failed(frame, _errors("x", 1), table="t", store=store)
    assert _kept(store, 1) == TOP


def test_a_gate_subset_keeps_each_capture_at_its_full_table_row() -> None:
    sub = pd.DataFrame({"x": pd.Series([4, TOP], index=[2, 5], dtype=object)})
    store = ExactOutputs()
    set_aside_failed(sub, _errors("x", 1), table="t", store=store, rows=np.array([2, 5]))
    assert _kept(store, 5) == TOP and _kept(store, 1) is None
    assert pd.isna(sub["x"].iloc[1]) and sub.index.tolist() == [2, 5]


def test_positions_outside_the_frame_and_missing_columns_are_ignored() -> None:
    frame = pd.DataFrame({"x": pd.Series([1, 2], dtype=object)})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", 9) + _errors("gone", 0), table="t", store=store)
    assert frame["x"].tolist() == [1, 2] and _kept(store, 9) is None


# -- a proof for a column whose cell failed never survives -----------------------------------


def _open(store: ExactOutputs, *writes: str) -> None:
    op = SimpleNamespace(
        table="t",
        writes=frozenset(writes),
        wildcard=False,
        reads_unknown=False,
        named_reads=(),
        kind="scalar",
    )
    store.begin_node(op, 3)  # type: ignore[arg-type]


def _nested(values: list[Any]) -> pa.ChunkedArray:
    return pa.chunked_array([pa.array(values, pa.list_(pa.int64()))])


def _source() -> pa.Table:
    return pa.table({"b": pa.array([1, 2, 3], pa.int64()), "k": pa.array([1, 2, 3], pa.int64())})


@pytest.mark.parametrize("proof", ["column", "gather"])
@pytest.mark.parametrize("live", [True, False], ids=["live_cell", "missing_cell"])
def test_a_failed_column_keeps_at_most_a_proven_type(proof: str, live: bool) -> None:
    store = ExactOutputs()
    _open(store, "b", "k")
    if proof == "column":
        store.record_column("t", "b", _nested([[1], [2], [3]]))
    else:
        store.gather("t", "b", np.array([2, 1, 0]))
    store.record_column("t", "k", _nested([[1], [2], [3]]))
    store.end_node()
    cell = pd.Series([1, TOP, 3], dtype=object) if live else pd.Series([1, None, 3], dtype=object)
    frame = pd.DataFrame({"b": cell, "k": [1, 2, 3]})
    set_aside_failed(frame, _errors("b", 1), table="t", store=store)
    taken = store.take_arrow_columns("t", _source(), frame.columns)
    assert not isinstance(taken.get("b"), ExactColumn | Gather)
    assert isinstance(taken["k"], ExactColumn)  # a different column keeps its proof
    assert (_kept(store, 1, "b") is None) == (not live)


# -- the drain and the record-only helper ------------------------------------------------------


def test_the_pandas_drain_keeps_record_order_clears_the_sink_and_vacates() -> None:
    sink = _errors("x", 2, 0)
    frame = pd.DataFrame({"x": pd.Series([TOP, 1, 2], dtype=object)})
    store = ExactOutputs()
    records = drain_row_errors(sink, table="t", frame=frame, store=store)
    assert [(r.table, r.column, r.row_index) for r in records] == [("t", "x", 2), ("t", "x", 0)]
    assert sink == []
    assert frame["x"].tolist()[0] is None and _kept(store, 0) == TOP and _kept(store, 2) == 2


def test_the_record_only_helper_converts_in_order_and_touches_nothing() -> None:
    sink = _errors("x", 1, 0)
    records = row_error_records(sink, "t")
    assert [(r.table, r.row_index) for r in records] == [("t", 1), ("t", 0)]
    assert len(sink) == 2


def test_the_drain_requires_a_frame_and_a_store() -> None:
    import inspect

    params = inspect.signature(drain_row_errors).parameters
    assert params["frame"].default is inspect.Parameter.empty
    assert params["store"].default is inspect.Parameter.empty


def test_the_drain_marks_every_errored_column_it_found_in_the_frame() -> None:
    frame = pd.DataFrame({"x": pd.Series([1, None], dtype=object), "y": [1, 2]})
    store = ExactOutputs()
    drain_row_errors(_errors("x", 1) + _errors("gone", 0), table="t", frame=frame, store=store)
    assert store.failed_cells.vacated["t"] == {"x"}
    store.failed_cells.release("t")
    assert "t" not in store.failed_cells.vacated


def test_a_date_column_keeps_its_exact_timestamp_and_unit() -> None:
    frame = pd.DataFrame({"x": pd.Series(pd.to_datetime([dt.datetime(2020, 1, 1)] * 2))})
    set_aside_failed(frame, _errors("x", 0), table="t", store=ExactOutputs())
    assert pd.isna(frame["x"].iloc[0]) and frame["x"].dtype == "datetime64[ns]"


# -- a valid NaN is a value, not a missing slot, where the storage has its own validity ----------


@pytest.mark.parametrize(
    "series",
    [
        pd.Series(
            pd.arrays.FloatingArray(
                np.array([np.nan, 1.5, np.nan, 0.0]), np.array([False, False, False, True])
            )
        ),
        pd.Series(pd.arrays.ArrowExtensionArray(pa.array([float("nan"), 1.5, float("nan"), None]))),
    ],
    ids=["masked", "arrow"],
)
def test_a_failed_valid_nan_is_kept_and_a_surviving_one_stays_valid(series: pd.Series) -> None:
    # Position 0 fails with a valid NaN, position 2 is a valid NaN that survives, position 3 is
    # missing (a failure there captures nothing).
    frame = pd.DataFrame({"x": series})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", 0, 3), table="t", store=store)
    kept = _kept(store, 0)
    assert isinstance(kept, float) and np.isnan(kept)
    assert _kept(store, 3) is None
    assert pd.isna(frame["x"].iloc[0]) and pd.isna(frame["x"].iloc[3])
    survivors = pa.Array.from_pandas(frame["x"])
    assert survivors[2].is_valid and np.isnan(survivors[2].as_py())
    assert not survivors[0].is_valid and not survivors[3].is_valid


def test_a_numpy_float_nan_is_still_missing() -> None:
    frame = pd.DataFrame({"x": [np.nan, 2.0]})
    store = ExactOutputs()
    set_aside_failed(frame, _errors("x", 0), table="t", store=store)
    assert _kept(store, 0) is None
