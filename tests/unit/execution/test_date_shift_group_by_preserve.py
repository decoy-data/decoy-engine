"""DATE-RANGE-SENTINEL S2: ``preserve_values`` together with ``group_by`` on date_shift.

AT-G1 (handler, text and typed dates, interleaved groups, non-consecutive labels), AT-G2 and
AT-G3. The expected shifts come from a run with no ``preserve_values`` on the non-sentinel rows
only, never from the output under test.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from decoy_engine.transforms.date_preserve import DateRangeError

FAR = "9999-12-31"
DAYS = [
    FAR,  # sentinel at the start
    "2020-01-10",
    "2021-05-01",
    "2020-03-10",
    FAR,  # sentinel in the middle
    "2022-07-04",
    "2020-06-30",
    "2021-09-09",
]
GROUPS = ["a", "b", "a", "c", "b", "b", "a", "c"]
LABELS = [40, 7, 19, 3, 25, 11, 2, 31]  # non-consecutive and unsorted
SENTINEL_ROWS = [0, 4]


def _seed(**config: Any) -> ColumnSeed:
    pc = {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d", "group_by": "pid", **config}
    return ColumnSeed(
        namespace="ds",
        strategy="date_shift",
        provider="date_shift",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=tuple(pc.items()),
        coherent_with=(),
        when=None,
    )


def _ctx(groups: list[str], labels: list[int]) -> StrategyContext:
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=(0x99).to_bytes(8, "big"),
        current_table="t",
    )
    object.__setattr__(
        ctx, "group_anchor_snapshots", {("t", "pid"): pd.Series(groups, index=labels)}
    )
    return ctx


def _run(days: list[Any], groups: list[str], labels: list[int], **config: Any) -> list[Any]:
    frame = pd.DataFrame({"d": pd.Series(days, index=labels, dtype=object)})
    out, _ = DateShiftStrategyHandler().run(frame, "d", _seed(**config), _ctx(groups, labels))
    return list(out["d"])


def _text_to_date(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def _expected_rest(days: list[Any], config: dict[str, Any]) -> dict[int, Any]:
    """Row position -> shifted value from a run with no preserve_values on the other rows."""
    keep = [i for i in range(len(days)) if i not in SENTINEL_ROWS]
    shifted = _run(
        [days[i] for i in keep],
        [GROUPS[i] for i in keep],
        [LABELS[i] for i in keep],
        **config,
    )
    return dict(zip(keep, shifted, strict=True))


def test_at_g1_sentinels_stay_and_each_group_shifts_as_it_does_without_them() -> None:
    got = _run(DAYS, GROUPS, LABELS, preserve_values=[FAR])
    for i in SENTINEL_ROWS:
        assert got[i] == DAYS[i]
    expected = _expected_rest(DAYS, {})
    assert {i: got[i] for i in expected} == expected
    # One offset per group, on both sides of a sentinel row.
    offsets: dict[str, set[int]] = {}
    for i in expected:
        shift = (_text_to_date(got[i]) - _text_to_date(DAYS[i])).days
        offsets.setdefault(GROUPS[i], set()).add(shift)
    assert all(len(found) == 1 for found in offsets.values())
    assert any(found != {0} for found in offsets.values())


def test_at_g1_a_group_that_is_all_sentinels_is_untouched() -> None:
    got = _run([FAR, FAR, "2020-01-10"], ["x", "x", "y"], [5, 1, 9], preserve_values=[FAR])
    assert got[:2] == [FAR, FAR]
    assert got[2] != "2020-01-10"


def test_at_g1_the_anchor_of_a_sentinel_row_does_not_move_other_rows() -> None:
    """A sentinel row's group value must not shift the anchors of the rows after it."""
    base = _run(["2020-01-10", "2021-05-01"], ["a", "b"], [1, 2], preserve_values=[FAR])
    with_sentinel = _run(
        [FAR, "2020-01-10", "2021-05-01"], ["z", "a", "b"], [1, 2, 3], preserve_values=[FAR]
    )
    assert with_sentinel[1:] == base


def test_at_g2_an_undeclared_far_date_is_refused_with_a_group_anchor() -> None:
    with pytest.raises(DateRangeError):
        _run(
            [FAR, "2020-01-10"],
            ["a", "b"],
            [1, 2],
            preserve_values=["0001-01-01"],
        )


def test_at_g3_a_misaligned_anchor_snapshot_still_fails_closed() -> None:
    frame = pd.DataFrame({"d": pd.Series(["2020-01-10", FAR, "2021-05-01"], dtype=object)})
    ctx = _ctx(["a", "b"], [0, 1])  # two anchors for three rows
    with pytest.raises(StrategyError) as caught:
        DateShiftStrategyHandler().run(frame, "d", _seed(preserve_values=[FAR]), ctx)
    assert caught.value.code == "date_shift_group_anchor_snapshot_misaligned"
