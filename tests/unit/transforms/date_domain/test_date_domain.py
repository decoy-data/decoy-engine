"""DateDomain and DatePartition: sentinel type, range edges, the proof object's guards.

Expected edges are computed from the plan's stated ranges, not read back from the domain under
test.
"""

from __future__ import annotations

import copy
import datetime as dt
import pickle
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.transforms.date_preserve import (
    DateDomain,
    DatePartition,
    DateRangeError,
    date_domain_from_config,
)
from tests._date_domain import bucket_partition, domain_for, shift_partition

NS_FIRST = dt.date(1677, 9, 22)
NS_LAST = dt.date(2262, 4, 10)
CAL_FIRST = dt.date(1, 1, 1)
CAL_LAST = dt.date(9999, 12, 31)
REACH = {"week": 8, "month": 32, "quarter": 93}


def _iso(day: dt.date) -> str:
    return day.isoformat()


def test_c1_sentinels_are_plain_dates() -> None:
    domain = domain_for(
        "bucket_perturb",
        {"date_format": "%Y-%m-%d", "preserve_values": ["9999-12-31", "2099-01-01"]},
    )
    assert domain.sentinels == {dt.date(9999, 12, 31), dt.date(2099, 1, 1)}
    assert all(type(d) is dt.date for d in domain.sentinels)


@pytest.mark.parametrize("bucket", sorted(REACH))
def test_c2_a_bucket_text_range_is_the_ns_range_less_its_reach(bucket: str) -> None:
    domain = domain_for("bucket_perturb", {"bucket": bucket, "date_format": "%Y-%m-%d"})
    assert domain.low == NS_FIRST + dt.timedelta(days=REACH[bucket])
    assert domain.high == NS_LAST - dt.timedelta(days=REACH[bucket])


@pytest.mark.parametrize("bucket", sorted(REACH))
def test_c2_a_typed_date_range_is_the_calendar_less_its_reach(bucket: str) -> None:
    domain = domain_for("bucket_perturb", {"bucket": bucket}, shape=ColumnShape.DATE)
    assert domain.low == CAL_FIRST + dt.timedelta(days=REACH[bucket])
    assert domain.high == CAL_LAST - dt.timedelta(days=REACH[bucket])


@pytest.mark.parametrize(
    ("window", "down", "up"),
    [
        ({"min_days": -5, "max_days": 7}, 5, 7),
        ({"min_days": 3, "max_days": 9}, 0, 9),
        ({"min_days": -9, "max_days": -3}, 9, 0),
        ({"min_days": 7, "max_days": -5}, 5, 7),
    ],
)
def test_c2_a_shift_range_follows_the_resolved_window(
    window: dict[str, int], down: int, up: int
) -> None:
    domain = domain_for("date_shift", {"date_format": "%Y-%m-%d", **window})
    assert domain.low == NS_FIRST + dt.timedelta(days=down)
    assert domain.high == NS_LAST - dt.timedelta(days=up)


@settings(deadline=None)
@given(
    offset=st.integers(min_value=-3, max_value=3),
    bucket=st.sampled_from(sorted(REACH)),
)
def test_c3_the_edge_is_the_last_accepted_day(offset: int, bucket: str) -> None:
    low = NS_FIRST + dt.timedelta(days=REACH[bucket])
    day = low + dt.timedelta(days=offset)
    series = pd.Series([_iso(day)], dtype=object)
    if offset >= 0:
        assert bucket_partition(series, bucket).compute_rows.tolist() == [0]
    else:
        with pytest.raises(DateRangeError):
            bucket_partition(series, bucket)


def test_a_declared_sentinel_is_never_range_checked() -> None:
    part = bucket_partition(
        pd.Series(["9999-12-31", "2024-03-05"], dtype=object), preserve_values=["9999-12-31"]
    )
    assert part.sentinel_count == 1 and part.compute_rows.tolist() == [1]


def test_null_and_unparseable_cells_pass_the_check() -> None:
    part = bucket_partition(pd.Series([None, "nope", "2024-03-05"], dtype=object))
    assert part.compute_rows.tolist() == [0, 1, 2]


def test_a_refusal_counts_cells_and_names_no_value() -> None:
    with pytest.raises(DateRangeError) as caught:
        bucket_partition(
            pd.Series(["9876-05-04", "9875-01-02", "2024-03-05"], dtype=object),
            table="orders",
            column="shipped",
        )
    exc = caught.value
    assert "9876" not in str(exc) and "9875" not in str(exc) and "9876" not in repr(exc)
    assert (exc.table, exc.column, exc.strategy, exc.count) == (
        "orders",
        "shipped",
        "bucket_perturb",
        2,
    )
    assert "9876" not in str(exc) and "9875" not in str(exc)
    assert exc.__cause__ is None and exc.__context__ is None
    record = reason_from_exception(exc)
    assert (record.namespace, record.code) == ("runtime", "date_outside_strategy_range")


def test_a_partition_is_built_only_by_its_domain() -> None:
    with pytest.raises(TypeError):
        DatePartition(object())


def test_a_partition_is_immutable_and_cannot_be_copied_or_pickled() -> None:
    part = shift_partition(pd.Series(["2024-03-05"], dtype=object))
    with pytest.raises(AttributeError):
        part.source = pd.Series(["2000-01-01"])  # type: ignore[misc]
    with pytest.raises(AttributeError):
        del part.source
    for action in (copy.copy, copy.deepcopy, pickle.dumps, lambda p: p.__replace__(rows=1)):
        with pytest.raises(TypeError):
            action(part)


def test_a_stale_companion_series_is_caught() -> None:
    part = shift_partition(pd.Series(["2024-03-05", "2024-03-06"], dtype=object))
    part.check_companion(part.source.copy())
    with pytest.raises(AssertionError):
        part.check_companion(pd.Series(["2024-03-05"], dtype=object))
    with pytest.raises(AssertionError):
        part.check_companion(pd.Series(["a", "b"], dtype=object, index=[5, 6]))


def test_a_widened_domain_is_caught_by_the_native_invariant() -> None:
    """A domain wider than the pandas range lets a far date through the partition; the native
    range check still sees it and declines instead of computing."""
    from decoy_engine.execution.native._bucket_perturb_ext import native_range_exceeded

    base = domain_for("bucket_perturb", {"date_format": "%Y-%m-%d"})
    wide: Any = DateDomain(
        base.strategy,
        base.shape,
        base.sentinels,
        base.date_format,
        CAL_FIRST,
        CAL_LAST,
        base.window,
        base.bucket,
    )
    part = wide.partition(pd.Series(["9000-01-01", "2024-03-05"], dtype=object))
    assert native_range_exceeded(part) is True
    ok = base.partition(pd.Series(["2024-03-05"], dtype=object))
    assert native_range_exceeded(ok) is False


def test_the_config_is_validated_once() -> None:
    with pytest.raises(ValueError):
        date_domain_from_config(
            {"bucket": "year", "date_format": "%Y-%m-%d"}, strategy="bucket_perturb"
        )
    with pytest.raises(ValueError):
        date_domain_from_config({}, strategy="hash")


def test_the_native_kernels_refuse_a_partition_that_reaches_a_pandas_bound() -> None:
    """The guard inside each kernel entry fires before any kernel use (M-14)."""
    from decoy_engine.execution.native._bucket_perturb_ext import native_bucket_perturb
    from decoy_engine.execution.native._date_shift_ext import native_date_shift
    from tests._date_domain import widened_bucket_partition

    part = widened_bucket_partition(
        pd.Series(["1677-09-22"], dtype=object), arrow=pa.array(["1677-09-22"])
    )
    with pytest.raises(AssertionError, match="within reach"):
        native_bucket_perturb(
            partition=part, mask_key=b"k" * 32, namespace="n", index_kernel=object()
        )
    base = domain_for("date_shift", {"date_format": "%Y-%m-%d", "min_days": -5, "max_days": 5})
    wide: Any = DateDomain(
        base.strategy,
        base.shape,
        base.sentinels,
        base.date_format,
        CAL_FIRST,
        CAL_LAST,
        base.window,
        base.bucket,
    )
    shift = wide.partition(pd.Series(["1677-09-22"], dtype=object), arrow=pa.array(["1677-09-22"]))
    with pytest.raises(AssertionError, match="within reach|pandas"):
        native_date_shift(partition=shift, mask_key=b"k" * 32, namespace="n", index_kernel=object())


def test_partition_is_the_only_sentinel_matcher() -> None:
    assert not hasattr(DateDomain, "mask")


@pytest.mark.parametrize("fmt", ["%Y-%m-%d", "%Y-%m-%d %H:%M %z"])
def test_parse_text_clock_tokens_are_missing(fmt: str) -> None:
    from decoy_engine.transforms.dates._days import _parse_text

    parsed = _parse_text(pd.Series(["now", "today", "NOW", "2024-03-05 12:00 +0100"]), fmt)
    assert parsed.isna().tolist()[:3] == [True, True, True]
