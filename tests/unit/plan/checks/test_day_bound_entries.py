"""Day bounds are refused by every compile and run entry, with a registered code and position."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import compile_plan
from decoy_engine.plan._checks_windowed_date import check_windowed_date_refs
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.profile import Profile, TableProfile
from decoy_engine.transforms.date_shift import bounds_only, shift_window
from decoy_engine.transforms.windowed_date import WindowedDateConfig
from tests.parity.date_range._routes import config, run_route
from tests.unit.plan.conftest import _col

_DATES = [f"2024-03-{day:02d}" for day in range(1, 13)]
_COMPILE_ENTRIES = ("config_only", "compile", "full_frame", "chunked")


def _table(anchor: str = "a") -> pa.Table:
    return pa.table(
        {
            "d": pa.array(_DATES, pa.string()),
            "ref": pa.array([f"r{i}" for i in range(12)]),
            anchor: pa.array(_DATES, pa.string()),
        }
    )


def _job(
    tmp_path: Path,
    strategy: str,
    provider_config: dict[str, Any],
    *,
    anchor_column: str = "a",
) -> tuple[dict[str, Any], pa.Table]:
    table = _table(anchor_column)
    extra = ({"name": anchor_column, "strategy": "passthrough"},)
    cfg = config(
        tmp_path,
        table,
        strategy=strategy,
        provider_config=provider_config,
        extra_columns=extra,
    )
    return cfg, table


def _profile() -> Profile:
    columns = tuple(_col(name, row_count=12, distinct_count=12) for name in ("d", "ref", "a"))
    return Profile(
        schema_version=1,
        tables=(TableProfile(name="t", row_count=12, columns=columns),),
        relationships=(),
        profiled_at=datetime(2026, 1, 1),
        decoy_engine_version="0.1.0",
    )


def _enter(entry: str, cfg: dict[str, Any], table: pa.Table) -> Any:
    if entry == "config_only":
        return run_config_only_checks(cfg)
    if entry == "compile":
        return compile_plan(cfg, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    return run_route(entry, cfg, table)


def _nested(cfg: dict[str, Any], strategy: str, strategy_config: dict[str, Any]) -> None:
    cfg["tables"][0]["columns"][0].update(
        strategy="nested",
        provider_config={
            "target": "$.dob",
            "strategy": strategy,
            "strategy_config": strategy_config,
        },
    )


_DATE_SHIFT_REFUSED: list[tuple[dict[str, Any], str]] = [
    ({"min_days": True}, "min_days"),
    ({"min_days": 0.4}, "min_days"),
    ({"max_days": 1.0}, "max_days"),
    ({"max_days": "7"}, "max_days"),
    ({"min_days": 0, "max_days": 0}, "max_days"),
    ({"jitter_days": 0}, "jitter_days"),
    ({"jitter_days": -1}, "jitter_days"),
    ({"min_days": -36_501}, "min_days"),
    ({"max_days": 36_501}, "max_days"),
    ({"jitter_days": 36_501}, "jitter_days"),
]


@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
@pytest.mark.parametrize(("bounds", "key"), _DATE_SHIFT_REFUSED)
def test_date_shift_window_is_refused_on_each_entry(
    tmp_path: Path, entry: str, bounds: dict[str, Any], key: str
) -> None:
    cfg, table = _job(tmp_path, "date_shift", {"date_format": "%Y-%m-%d", **bounds})
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path == f"tables.t.columns.d.provider_config.{key}"


@pytest.mark.parametrize("entry", ["config_only", "compile"])
@pytest.mark.parametrize(("bounds", "key"), _DATE_SHIFT_REFUSED)
def test_date_shift_window_of_a_nested_child_is_refused(
    tmp_path: Path, entry: str, bounds: dict[str, Any], key: str
) -> None:
    cfg, table = _job(tmp_path, "date_shift", {})
    _nested(cfg, "date_shift", {"date_format": "%Y-%m-%d", **bounds})
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path == f"tables.t.columns.d.provider_config.strategy_config.{key}"


_TEXT_REFUSED: list[tuple[dict[str, Any], str]] = [
    ({"min_days": True}, "min_days"),
    ({"max_days": "7"}, "max_days"),
    ({"max_days": 2.0}, "max_days"),
    ({"min_days": 0, "max_days": 0}, "max_days"),
    ({"min_days": -36_501}, "min_days"),
    ({"max_days": 36_501}, "max_days"),
]


@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
@pytest.mark.parametrize(("bounds", "key"), _TEXT_REFUSED)
def test_text_mask_bounds_are_refused_on_each_entry(
    tmp_path: Path, entry: str, bounds: dict[str, Any], key: str
) -> None:
    cfg, table = _job(tmp_path, "text_mask", bounds)
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path == f"tables.t.columns.d.provider_config.{key}"


@pytest.mark.parametrize("entry", ["config_only", "compile"])
@pytest.mark.parametrize(
    "bounds",
    [{"min_days": -36_500, "max_days": 36_500}, {"max_days": 0}],
)
def test_text_mask_bounds_within_the_rule_compile(
    tmp_path: Path, entry: str, bounds: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, "text_mask", bounds)
    _enter(entry, cfg, table)


@pytest.mark.parametrize("entry", ["config_only", "compile"])
def test_text_mask_jitter_days_is_not_an_option(tmp_path: Path, entry: str) -> None:
    cfg, table = _job(tmp_path, "text_mask", {"max_days": 9, "jitter_days": 0})
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "mask.text_mask_option_invalid"
    assert exc.value.path == "tables.t.columns.d.provider_config"


@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
@pytest.mark.parametrize(
    "bounds",
    [
        {"min_days": -36_500, "max_days": 36_500},
        {"jitter_days": 36_500},
        {"min_days": 36_500, "max_days": -36_500},
    ],
)
def test_the_widest_date_shift_window_compiles(
    tmp_path: Path, entry: str, bounds: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, "date_shift", {"date_format": "%Y-%m-%d", **bounds})
    _enter(entry, cfg, table)


def _windowed(bounds: dict[str, Any], anchor: Any = "a") -> dict[str, Any]:
    return {"anchor": anchor, "date_format": "%Y-%m-%d", **bounds}


@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
@pytest.mark.parametrize(
    ("bounds", "key"),
    [
        ({"min_days": True, "max_days": 5}, "min_days"),
        ({"max_days": 1.0}, "max_days"),
        ({"max_days": "7"}, "max_days"),
        ({"min_days": None, "max_days": 7}, "min_days"),
    ],
)
def test_windowed_date_bound_that_is_not_an_integer_is_refused(
    tmp_path: Path, entry: str, bounds: dict[str, Any], key: str
) -> None:
    cfg, table = _job(tmp_path, "windowed_date", _windowed(bounds))
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "windowed_date_days_not_int"
    assert exc.value.path == f"tables.t.columns.d.provider_config.{key}"
    with pytest.raises(PlanCompileError) as read:
        WindowedDateConfig.from_dict(_windowed(bounds))
    assert read.value.code == "windowed_date_days_not_int"
    assert read.value.path == f"provider_config.{key}"


@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
@pytest.mark.parametrize("bounds", [{"max_days": 0}, {"min_days": 0, "max_days": 0}])
def test_own_anchor_window_zero_is_refused(
    tmp_path: Path, entry: str, bounds: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, "windowed_date", _windowed(bounds, anchor="d"))
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "windowed_date_self_anchor_window_zero"
    with pytest.raises(PlanCompileError) as read:
        WindowedDateConfig.from_dict(_windowed(bounds, anchor="d"), own="d")
    assert read.value.code == "windowed_date_self_anchor_window_zero"


@pytest.mark.parametrize(
    ("bounds", "anchor"),
    [
        ({"min_days": 1, "max_days": 5}, "d"),
        ({"min_days": 5, "max_days": 5}, "d"),
        ({"min_days": 0, "max_days": 0}, "a"),
    ],
)
@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
def test_an_accepted_windowed_date_window_runs(
    tmp_path: Path, entry: str, bounds: dict[str, Any], anchor: str
) -> None:
    cfg, table = _job(tmp_path, "windowed_date", _windowed(bounds, anchor=anchor))
    _enter(entry, cfg, table)


@pytest.mark.parametrize("bounds", [{"max_days": 0}, {"min_days": 0, "max_days": 0}])
def test_an_own_anchor_written_as_a_number_is_read_as_text(bounds: dict[str, Any]) -> None:
    def job(anchor: int) -> dict[str, Any]:
        column = {
            "name": "2020",
            "strategy": "windowed_date",
            "provider_config": {"anchor": anchor, **bounds},
        }
        return {"tables": [{"name": "t", "columns": [column, {"name": "2021"}]}]}

    with pytest.raises(PlanCompileError) as exc:
        check_windowed_date_refs(job(2020))
    assert exc.value.code == "windowed_date_self_anchor_window_zero"
    with pytest.raises(PlanCompileError) as read:
        WindowedDateConfig.from_dict({"anchor": 2020, **bounds}, own="2020")
    assert read.value.code == "windowed_date_self_anchor_window_zero"
    check_windowed_date_refs(job(2021))


@pytest.mark.parametrize("key", ["min_days", "max_days"])
@pytest.mark.parametrize("entry", _COMPILE_ENTRIES)
def test_windowed_date_bound_past_36500_days_is_refused(
    tmp_path: Path, entry: str, key: str
) -> None:
    over = {"min_days": -36_501, "max_days": 36_501}[key]
    cfg, table = _job(
        tmp_path, "windowed_date", _windowed({"min_days": -1, "max_days": 1, key: over})
    )
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == "windowed_date_window_out_of_range"


@pytest.mark.parametrize("entry", ["config_only", "compile"])
def test_generate_side_windowed_date_has_the_same_size_limit(entry: str) -> None:
    def job(high: int) -> dict[str, Any]:
        columns = [
            {"name": "a", "type": "sequence"},
            {"name": "d", "type": "windowed_date", "anchor": "a", "max_days": high},
        ]
        return {"tables": [{"name": "t", "rows": 3, "generate_columns": columns}]}

    with pytest.raises(PlanCompileError) as exc:
        WindowedDateConfig.from_dict({"anchor": "a", "max_days": 36_501})
    assert exc.value.code == "windowed_date_window_out_of_range"
    if entry == "config_only":
        with pytest.raises(PlanCompileError) as found:
            run_config_only_checks(job(36_501))
        assert found.value.code == "windowed_date_window_out_of_range"
        run_config_only_checks(job(36_500))


_MARKER = "MARKER-9137"
_MARKER_DAYS = 913_791


@pytest.mark.parametrize(
    ("strategy", "provider_config", "code"),
    [
        (
            "date_shift",
            {"date_format": "%Y-%m-%d", "min_days": _MARKER},
            "date_shift_window_invalid",
        ),
        (
            "date_shift",
            {"date_format": "%Y-%m-%d", "max_days": _MARKER_DAYS},
            "date_shift_window_invalid",
        ),
        ("text_mask", {"min_days": _MARKER}, "date_shift_window_invalid"),
        ("windowed_date", {"anchor": "a", "max_days": _MARKER}, "windowed_date_days_not_int"),
        (
            "windowed_date",
            {"anchor": "a", "max_days": _MARKER_DAYS},
            "windowed_date_window_out_of_range",
        ),
        (
            "windowed_date",
            {"anchor": "d", "max_days": 0, "distribution": "early", "note": _MARKER},
            "windowed_date_self_anchor_window_zero",
        ),
    ],
)
def test_a_refusal_holds_no_option_value(
    tmp_path: Path, strategy: str, provider_config: dict[str, Any], code: str
) -> None:
    cfg, _ = _job(tmp_path, strategy, provider_config)
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert exc.value.code == code
    text = f"{exc.value} {exc.value.message} {exc.value.path}"
    assert "9137" not in text and str(_MARKER_DAYS) not in text
    if provider_config.keys() & {"min_days", "max_days"} and strategy != "windowed_date":
        with pytest.raises(PlanCompileError) as read:
            shift_window(bounds_only(provider_config))
        assert "9137" not in f"{read.value} {read.value.message} {read.value.path}"
        assert str(_MARKER_DAYS) not in f"{read.value} {read.value.message}"
