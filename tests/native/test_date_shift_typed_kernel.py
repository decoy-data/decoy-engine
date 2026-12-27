"""DATE-SHIFT-TYPED T1: the typed `date_shift` kernel, its fast partition read and its invariant.

The corpus in `tests/vectors/date_shift_typed_corpus.json` was recorded from the pandas oracle
before the oracle moved onto the shared arithmetic, and its expected dates were computed again
from the rule of 2026-12-27 (never a shift of 0). Both the oracle and the native kernel must
still equal it, compared as Arrow arrays with their type.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import traceback
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution.native import _dispatch
from decoy_engine.execution.native._date_shift_ext import native_date_shift
from decoy_engine.transforms import date_preserve
from decoy_engine.transforms.date_preserve import DatePartition, DateRangeError
from decoy_engine.transforms.date_shift import shift_typed_days
from tests._date_domain import shift_partition
from tests.native._chunked_entry_support import NEEDS_COMPANION
from tests.parity._d2c_date_shift_data import ReferenceDateShiftKernel
from tests.unit.strategies.test_date_shift_typed import NS, _ctx, _seed

CORPUS = json.loads(
    (Path(__file__).parents[1] / "vectors" / "date_shift_typed_corpus.json").read_text("utf-8")
)
CASES = CORPUS["cases"]
DATE = ColumnShape.DATE


def _dates(iso: list[str | None]) -> pa.Array:
    return pa.array([None if s is None else dt.date.fromisoformat(s) for s in iso], pa.date32())


def _partition(
    arrow: pa.Array, *, window: tuple[int, int] = (-30, 30), preserve: tuple[str, ...] = ()
) -> DatePartition:
    config: dict[str, Any] = {"preserve_values": list(preserve)} if preserve else {}
    return shift_partition(
        pd.Series(arrow.to_pylist(), dtype=object),
        min_days=window[0],
        max_days=window[1],
        date_format=None,
        shape=DATE,
        arrow=arrow,
        **config,
    )


def _oracle(arrow: pa.Array, window: tuple[int, int], preserve: tuple[str, ...] = ()) -> pa.Array:
    config: tuple[tuple[str, Any], ...] = (("min_days", window[0]), ("max_days", window[1]))
    if preserve:
        config += (("preserve_values", list(preserve)),)
    seed = dataclasses.replace(_seed(), provider_config=config)
    frame = pd.DataFrame({"d": pd.Series(arrow.to_pylist(), dtype=object)})
    out, _ = DateShiftStrategyHandler().run(frame, "d", seed, _ctx({("t", "d"): DATE}))
    return pa.array(list(out["d"]), pa.date32())


def _native(arrow: pa.Array, window: tuple[int, int], preserve: tuple[str, ...] = ()) -> pa.Array:
    out, errors = native_date_shift(
        partition=_partition(arrow, window=window, preserve=preserve),
        mask_key=_ctx({}).mask_key,
        namespace=NS,
        index_kernel=_dispatch.load_compiled_index_kernel(),
    )
    assert errors == ()
    return out


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['min_days']}..{c['max_days']}")
def test_corpus_oracle_half_equals_the_recording(case: dict[str, Any]) -> None:
    """Control: the oracle keeps today's values for every corpus date."""
    got = _oracle(_dates(case["dates"]), (case["min_days"], case["max_days"]))
    assert got.type == pa.date32() and got.equals(_dates(case["expected"]))


@NEEDS_COMPANION
@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['min_days']}..{c['max_days']}")
def test_corpus_native_half_equals_the_recording(case: dict[str, Any]) -> None:
    """Kills: keying on the raw day number; adding `offset + 1`."""
    got = _native(_dates(case["dates"]), (case["min_days"], case["max_days"]))
    assert got.type == pa.date32() and got.equals(_dates(case["expected"]))


def _loop_partition(arrow: pa.Array, preserve: tuple[str, ...]) -> DatePartition:
    return shift_partition(
        pd.Series(arrow.to_pylist(), dtype=object),
        date_format=None,
        shape=DATE,
        preserve_values=list(preserve),
    )


def test_fast_read_equals_the_loop_and_skips_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kills: the fast read marking a null as valid (a null at day 0 joins the 1970-01-01 set);
    reading the cells with the per-cell loop when the array is date32."""
    arrow = _dates(["1970-01-01", None, "2000-02-29", "0099-12-31", None, "1970-01-01"])
    loop = _loop_partition(arrow, ("1970-01-01",))

    def _never(*_: Any) -> Any:
        raise AssertionError("the per-cell loop ran on a date32 array")

    monkeypatch.setattr(date_preserve, "_typed_days", _never)
    fast = _partition(arrow, preserve=("1970-01-01",))
    assert np.array_equal(fast.valid, loop.valid)
    assert np.array_equal(fast.days[fast.valid], loop.days[loop.valid])
    assert np.array_equal(fast.sentinels, loop.sentinels)
    assert np.array_equal(fast.compute_rows, loop.compute_rows)
    assert fast.sentinels.tolist() == [True, False, False, False, False, True]
    assert fast.sentinel_count == 2


@pytest.mark.parametrize("arrow", [True, False])
@pytest.mark.parametrize("edge", ["0001-01-10", "9999-12-25"])
def test_a_date_within_the_window_reach_of_the_calendar_edge_refuses(
    edge: str, arrow: bool
) -> None:
    """Control: the partition refuses on the oracle read and on the fast read alike. Kills: a fast
    read that drops the range check."""
    values = _dates(["2000-01-01", edge])
    with pytest.raises(DateRangeError) as exc:
        if arrow:
            _partition(values)
        else:
            _loop_partition(values, ())
    text = f"{exc.value} {exc.value!r} {traceback.format_exception(exc.value)}"
    day = (dt.date.fromisoformat(edge) - dt.date(1970, 1, 1)).days
    assert edge not in text and str(day) not in text
    assert exc.value.code == reasons.runtime.DATE_OUTSIDE_STRATEGY_RANGE


@NEEDS_COMPANION
def test_a_declared_edge_date_is_kept() -> None:
    """Control: a sentinel at the calendar edge is never range-checked and keeps its value."""
    values = _dates(["0001-01-10", "9999-12-25", "2000-01-01"])
    preserve = ("0001-01-10", "9999-12-25")
    got = _native(values, (-30, 30), preserve)
    assert got.slice(0, 2).equals(values.slice(0, 2))
    assert got.equals(_oracle(values, (-30, 30), preserve))


@NEEDS_COMPANION
def test_sentinel_rows_keep_the_source_value_natively() -> None:
    """Kills: dropping the sentinel mask in the typed branch."""
    values = _dates(["2024-02-29", "1970-01-01", None, "1582-10-15", "1970-01-01"])
    preserve = ("1970-01-01",)
    part = _partition(values, preserve=preserve)
    assert part.sentinel_count == 2
    got = _native(values, (-30, 30), preserve)
    assert got.type == pa.date32()
    assert got[1].as_py() == dt.date(1970, 1, 1) and got[4].as_py() == dt.date(1970, 1, 1)
    assert got[2].as_py() is None
    assert got.equals(_oracle(values, (-30, 30), preserve))
    assert got[0].as_py() != dt.date(2024, 2, 29) or got[3].as_py() != dt.date(1582, 10, 15)


def test_the_invariant_refuses_a_shift_out_of_the_calendar_without_naming_a_day() -> None:
    """Kills: removing the result check in `shift_typed_days`."""
    part = _partition(_dates(["9999-11-30", "2000-01-01"]), window=(-30, 30))
    with pytest.raises(AssertionError) as exc:
        shift_typed_days(partition=part, offsets=np.array([40, 1], dtype=np.int64))
    text = f"{exc.value} {exc.value!r} {''.join(traceback.format_exception(exc.value))}"
    days = [(dt.date(*ymd) - dt.date(1970, 1, 1)).days for ymd in ((9999, 11, 30), (2000, 1, 1))]
    assert not [d for d in days if str(d) in text] and "9999-" not in text and "2000" not in text


def test_shift_typed_days_returns_one_value_per_row() -> None:
    """Row contract: a computed row moves, a sentinel keeps its day, a null stays null."""
    arrow = _dates(["2000-01-01", "1970-01-01", None, "2000-01-03"])
    part = _partition(arrow, preserve=("1970-01-01",))
    assert part.compute_rows.tolist() == [0, 2, 3]
    out = shift_typed_days(partition=part, offsets=np.array([5, 99, 7], dtype=np.int64))
    assert out.type == pa.date32() and len(out) == 4
    assert out.to_pylist() == [
        dt.date(2000, 1, 6),
        dt.date(1970, 1, 1),
        None,
        dt.date(2000, 1, 10),
    ]


def test_offsets_are_keyword_only() -> None:
    with pytest.raises(TypeError):
        shift_typed_days(_partition(_dates(["2000-01-01"])), np.zeros(1, dtype=np.int64))  # type: ignore[misc]


def test_a_cell_that_is_not_a_date_is_a_format_error_and_a_null_is_not() -> None:
    """Kills: the typed branch returning no error positions; counting a null as an error."""
    cells = pd.Series([dt.date(2020, 5, 1), dt.date(1999, 12, 31), "x", None], dtype=object)
    part = shift_partition(
        cells, date_format=None, shape=DATE, arrow=None, preserve_values=["1999-12-31"]
    )
    out, errors = native_date_shift(
        partition=part,
        mask_key=_ctx({}).mask_key,
        namespace=NS,
        index_kernel=ReferenceDateShiftKernel(),
    )
    assert errors == (2,)
    assert out.type == pa.date32()
    assert out[1].as_py() == dt.date(1999, 12, 31)  # the sentinel row keeps its source day
    assert out[0].as_py() is not None
    assert out[2].as_py() is None and out[3].as_py() is None
