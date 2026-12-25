"""Each reader of a day bound refuses it when it is called without the compile check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.detection.detectors import Span
from decoy_engine.execution.native._operator_config_rejections import date_shift_config_rejection
from decoy_engine.execution.native._operator_params import resolve_operator_params
from decoy_engine.execution.native._route_decline_codes import DATE_SHIFT_PROBLEM_CODES
from decoy_engine.plan import _checks_date_shift
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.date_preserve import date_domain_from_config
from decoy_engine.transforms.date_shift import shift_window_problem
from decoy_engine.transforms.text_mask import mask_cell_with_spans
from tests.native._chunked_entry_support import key_provider
from tests.parity.date_range._routes import column, config, run_route, source_table

_REFUSED: list[dict[str, Any]] = [
    {"min_days": False},
    {"min_days": True},
    {"min_days": 0.4},
    {"max_days": 1.0},
    {"max_days": "7"},
    {"min_days": ""},
    {"min_days": None},
    {"max_days": [1]},
    {"min_days": 0, "max_days": 0},
    {"jitter_days": 0},
    {"jitter_days": -1},
    {"min_days": -36_501},
    {"max_days": 36_501},
    {"jitter_days": 36_501},
]
_DATES = [f"2024-03-{day:02d}" for day in range(1, 13)]
_TEXT = "born 2024-03-05"


@pytest.fixture
def no_plan_check(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.plan import _compile

    monkeypatch.setattr(_compile, "check_date_shift_window", lambda config: None)
    monkeypatch.setattr(_checks_date_shift, "check_date_shift_window", lambda config: None)


@pytest.mark.parametrize("route", ["full_frame", "auto", "chunked", "sequential"])
@pytest.mark.parametrize("bounds", _REFUSED)
def test_the_handler_refuses_on_every_route(
    tmp_path: Path, no_plan_check: None, route: str, bounds: dict[str, Any]
) -> None:
    table = source_table(_DATES, pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"date_format": "%Y-%m-%d", **bounds},
        parent=route == "sequential",
    )
    with pytest.raises(PlanCompileError) as exc:
        run_route(route, cfg, table)
    assert exc.value.code == "date_shift_window_invalid"


@pytest.mark.parametrize("bounds", _REFUSED)
def test_the_native_readers_and_date_preserve_refuse(bounds: dict[str, Any]) -> None:
    provider = {"date_format": "%Y-%m-%d", **bounds}
    with pytest.raises(PlanCompileError):
        resolve_operator_params("date_shift", target="d", provider_config=provider, namespace="ns")
    with pytest.raises(PlanCompileError):
        date_domain_from_config(provider, strategy="date_shift")
    rejection = date_shift_config_rejection(
        "d", "t", None, namespace="ns", provider_config=provider
    )
    assert rejection is not None
    problem = shift_window_problem(provider)
    assert problem is not None
    codes = {DATE_SHIFT_PROBLEM_CODES[problem].value}
    # Admission names a bound of another type before it asks the resolver.
    codes |= {f"date_shift_{key}_not_int" for key in ("min_days", "max_days") if key in bounds}
    assert rejection.reason.split(":")[0] in codes


def test_window_zero_has_its_own_route_code() -> None:
    assert DATE_SHIFT_PROBLEM_CODES["window_zero"].value == "date_shift_window_zero"


_TEXT_REFUSED: list[dict[str, Any]] = [
    {"min_days": True},
    {"max_days": "7"},
    {"max_days": 2.0},
    {"min_days": 0, "max_days": 0},
    {"min_days": -36_501},
    {"max_days": 36_501},
]


def _text_cell(cfg: dict[str, Any]) -> str:
    span = Span("iso_date", 5, len(_TEXT), _TEXT[5:])
    return mask_cell_with_spans(_TEXT, [span], key_provider().mask_key(), cfg=cfg)


@pytest.mark.parametrize("bounds", _TEXT_REFUSED)
def test_the_text_mask_span_reader_refuses(bounds: dict[str, Any]) -> None:
    params = resolve_operator_params(
        "text_mask", target="d", provider_config=bounds, namespace="ns"
    )
    assert dict(params.date_shift_bounds) == bounds
    with pytest.raises(PlanCompileError) as exc:
        _text_cell({"token": "[X]", **dict(params.date_shift_bounds)})
    assert exc.value.code == "date_shift_window_invalid"


def test_integer_bounds_beside_other_keys_resolve_and_are_ordered() -> None:
    # `jitter_days` is not a text_mask key: the span reader reads the two bounds and no other.
    other = {"token": "[X]", "detectors": ["iso_date"], "jitter_days": 0}
    high_first = _text_cell({**other, "min_days": 30, "max_days": -30})
    low_first = _text_cell({**other, "min_days": -30, "max_days": 30})
    # The fixed vector of the ordered pair.
    assert high_first == low_first == "[REDACTED]2024-02-29"


_SHIFT_WINDOWS: list[dict[str, Any]] = [
    {},
    {"min_days": 0},
    {"max_days": 0},
    {"min_days": -1},
    {"max_days": 1},
    {"min_days": -36_500, "max_days": 36_500},
    {"min_days": 36_500, "max_days": -36_500},
    *[{"jitter_days": n} for n in (1, 2, 3, 7, 14, 15, 30, 90, 365, 36_500)],
    *[{"min_days": -n, "max_days": n} for n in (1, 2, 7, 30, 365)],
    *[{"min_days": 0, "max_days": n} for n in (1, 2, 30, 365)],
    *[{"min_days": -n, "max_days": 0} for n in (1, 2, 30, 365)],
    *[{"min_days": n, "max_days": n} for n in (-30, -1, 1, 30)],
    *[{"min_days": n, "max_days": -n} for n in (1, 30, 365)],
    {"min_days": 1, "max_days": 1000},
]
_WINDOWED_WINDOWS: list[tuple[int, int]] = [
    (0, 0),
    (0, 1),
    (-1, 0),
    (1, 1),
    (-30, 30),
    (0, 365),
    (-365, -1),
    (5, 5),
    (-36_500, 0),
    (0, 36_500),
]


def test_the_accepted_grid_has_the_planned_size() -> None:
    assert (len(_SHIFT_WINDOWS), len(_WINDOWED_WINDOWS)) == (38, 10)


@pytest.mark.parametrize("bounds", _SHIFT_WINDOWS)
def test_an_accepted_date_shift_window_draws_a_shift_other_than_zero(
    tmp_path: Path, bounds: dict[str, Any]
) -> None:
    table = source_table(_DATES, pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"date_format": "%Y-%m-%d", **bounds},
    )
    run_config_only_checks(cfg)
    full = column(run_route("full_frame", cfg, table))
    assert column(run_route("chunked", cfg, table)) == full
    assert np.any(np.array(full) != np.array(_DATES))


@pytest.mark.parametrize(("low", "high"), _WINDOWED_WINDOWS)
def test_an_accepted_windowed_date_window_compiles(tmp_path: Path, low: int, high: int) -> None:
    table = source_table(_DATES, pa.string()).append_column("a", pa.array(_DATES))
    cfg = config(
        tmp_path,
        table,
        strategy="windowed_date",
        provider_config={"anchor": "a", "min_days": low, "max_days": high},
        extra_columns=({"name": "a", "strategy": "passthrough"},),
    )
    run_config_only_checks(cfg)
    run_route("full_frame", cfg, table)
    run_route("chunked", cfg, table)


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
def test_the_windowed_date_handler_refuses_an_own_anchor_window_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    from decoy_engine.plan import _checks_windowed_date

    monkeypatch.setattr(_checks_windowed_date, "refuse_window_days", lambda *a, **k: None)
    monkeypatch.setattr(_checks_windowed_date, "validate_window_config", lambda cfg: None)
    table = source_table(_DATES, pa.string())
    cfg = config(
        tmp_path, table, strategy="windowed_date", provider_config={"anchor": "d", "max_days": 0}
    )
    with pytest.raises(PlanCompileError) as exc:
        run_route(route, cfg, table)
    assert exc.value.code == "windowed_date_self_anchor_window_zero"
