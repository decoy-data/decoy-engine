"""DATE-RANGE-SENTINEL S3: ``preserve_values`` on ``windowed_date`` at the transform level."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.windowed_date import (
    WindowedDateConfig,
    WindowedDateError,
    apply_windowed_date,
)

SEED = b"\x07" * 8
FAR = "9999-12-31"


def _cfg(**extra: object) -> WindowedDateConfig:
    return WindowedDateConfig.from_dict({"anchor": "a", "min_days": 1, "max_days": 30, **extra})


def _run(cfg: WindowedDateConfig, cells: list[object], **kw: object) -> list[str | None]:
    df = pd.DataFrame({"a": pd.Series(cells, dtype=object)})
    return apply_windowed_date(cfg, df, SEED, "n", **kw)  # type: ignore[arg-type]


def test_at_w1_declared_anchor_gives_its_sentinel_and_no_draw() -> None:
    cells: list[object] = [FAR, "2020-01-10", None, dt.date(9999, 12, 31), "2021-05-01"]
    out = _run(_cfg(preserve_values=[FAR]), cells)
    assert out[0] == FAR and out[3] == FAR and out[2] is None
    # sentinel rows consume no draw and keep their row numbers: stand-in anchors give the rest
    plain = _run(_cfg(), ["2000-01-01", "2020-01-10", None, "2000-01-01", "2021-05-01"])
    assert [out[1], out[4]] == [plain[1], plain[4]]


def test_at_w1_typed_and_datetime_cells_match_by_calendar_day() -> None:
    cells: list[object] = [
        pd.Timestamp("2099-01-01 13:00"),
        dt.datetime(2099, 1, 1),
        "2099-01-01T09:30",
    ]
    out = _run(_cfg(preserve_values=["2099-01-01"]), cells)
    assert out == ["2099-01-01"] * 3


def test_at_w1_positions_and_row_offset_keep_the_draw_rows() -> None:
    cells: list[object] = [FAR, "2020-01-10"]
    a = _run(_cfg(preserve_values=[FAR]), cells, row_offset=10)
    b = _run(_cfg(), ["2000-01-01", "2020-01-10"], row_offset=10)
    c = _run(_cfg(preserve_values=[FAR]), cells, positions=[10, 11])
    assert a[1] == b[1] == c[1]


def test_at_w2_undeclared_far_anchor_is_refused_with_the_shared_code() -> None:
    for cells in (["2020-01-10", FAR], ["2020-01-10", dt.date(9999, 12, 31)]):
        with pytest.raises(WindowedDateError) as exc:
            _run(_cfg(preserve_values=["0001-01-01"]), cells)
        assert exc.value.code == "date_outside_strategy_range"
        assert FAR not in str(exc.value)


def test_at_w2_without_a_declaration_the_far_anchor_is_refused_too() -> None:
    with pytest.raises(WindowedDateError) as exc:
        _run(_cfg(), [FAR])
    assert exc.value.code == "date_outside_strategy_range"


def test_at_w3_offset_check_keeps_its_code() -> None:
    cfg = _cfg(min_days=5, max_days=5, preserve_values=[FAR])
    with pytest.raises(WindowedDateError) as exc:
        _run(cfg, ["2200-12-30"])
    assert exc.value.code == "windowed_date_offset_out_of_range"


@pytest.mark.parametrize("bad", ["not-a-list", ["12/31/9999"], [20991231], ["2099-02-30"]])
def test_preserve_values_config_is_validated_at_parse(bad: object) -> None:
    with pytest.raises(PlanCompileError):
        _cfg(preserve_values=bad)


def test_empty_preserve_values_is_unset() -> None:
    assert _cfg(preserve_values=[]).preserve_values == ()


def test_malformed_clock_on_a_declared_day_is_not_a_sentinel() -> None:
    for bad in ("9999-12-31T99:99", "2099-01-01T24:00", "2099-01-01 10:61"):
        with pytest.raises(WindowedDateError) as exc:
            _run(_cfg(preserve_values=[bad[:10]]), ["2020-01-10", bad])
        assert exc.value.code == "windowed_date_anchor_invalid"


def test_a_valid_time_on_a_declared_day_is_still_preserved() -> None:
    cells: list[object] = ["9999-12-31T23:59", "9999-12-31 00:00:01", "9999-12-31T01:02:03.5"]
    assert _run(_cfg(preserve_values=[FAR]), cells) == [FAR] * 3


def test_preserved_row_count_is_reported_once() -> None:
    seen: list[int] = []
    cells: list[object] = [FAR, "2020-01-10", dt.date(9999, 12, 31)]
    _run(_cfg(preserve_values=[FAR]), cells, on_preserved=seen.append)
    assert seen == [2]
    seen.clear()
    _run(_cfg(preserve_values=[FAR]), ["2020-01-10"], on_preserved=seen.append)
    assert seen == []
