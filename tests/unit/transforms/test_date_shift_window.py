"""The one date_shift window resolver: rules, refusals and native admission agreement."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

import numpy as np
import pytest

from decoy_engine.execution.native._operator_config_rejections import date_shift_config_rejection
from decoy_engine.plan._checks_date_shift import check_date_shift_window
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.date_shift import (
    MAX_ABS_SHIFT_DAYS,
    WINDOW_PROBLEMS,
    shift_window,
    shift_window_problem,
)
from tests._refusal_text import assert_summary_text


class _Days(IntEnum):
    SEVEN = 7


# --- 1. The rules -----------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 30, MAX_ABS_SHIFT_DAYS])
def test_jitter_days_is_a_symmetric_window(n: int) -> None:
    assert shift_window({"jitter_days": n}) == (-n, n)
    assert shift_window_problem({"jitter_days": n}) is None


@pytest.mark.parametrize(
    ("cfg", "want"),
    [
        ({}, (-365, 365)),
        ({"min_days": -5}, (-5, 365)),
        ({"max_days": 9}, (-365, 9)),
        ({"min_days": -5, "max_days": 9}, (-5, 9)),
        ({"min_days": 9, "max_days": -5}, (-5, 9)),
        ({"jitter_days": None}, (-365, 365)),
    ],
)
def test_bounds_default_and_swap(cfg: dict[str, Any], want: tuple[int, int]) -> None:
    assert shift_window(cfg) == want


def test_a_jitter_days_of_zero_is_refused() -> None:
    assert shift_window_problem({"jitter_days": 0}) == "jitter_days_invalid"
    with pytest.raises(PlanCompileError):
        shift_window({"jitter_days": 0})


@pytest.mark.parametrize(
    "value",
    [
        *["7", " -8 ", "+3", 7.0, 7.9, -7.9, True, False],
        *[np.int64(5), np.int32(-3), np.uint8(4), _Days.SEVEN],
    ],
)
def test_a_bound_that_is_not_an_exact_integer_is_refused(value: Any) -> None:
    for cfg, key in (
        ({"min_days": value}, "min_days"),
        ({"max_days": value}, "max_days"),
        ({"min_days": value, "max_days": 40}, "min_days"),
        ({"min_days": -40, "max_days": value}, "max_days"),
    ):
        assert shift_window_problem(cfg) == f"{key}_invalid", cfg


@pytest.mark.parametrize("maker", [str, float, lambda v: f" {v} ", np.int64])
def test_each_non_integer_form_of_a_bound_is_refused(maker: Any) -> None:
    for low, high in ((-5000, 5000), (3, 3), (-1, 0)):
        assert shift_window_problem({"min_days": maker(low), "max_days": high}) == (
            "min_days_invalid"
        )
        assert shift_window_problem({"min_days": low, "max_days": maker(high)}) == (
            "max_days_invalid"
        )


@pytest.mark.parametrize(
    ("cfg", "problem"),
    [
        ({"jitter_days": 5, "min_days": -1}, "jitter_days_with_bounds"),
        ({"jitter_days": 5, "max_days": 1}, "jitter_days_with_bounds"),
        ({"jitter_days": -1}, "jitter_days_invalid"),
        ({"jitter_days": True}, "jitter_days_invalid"),
        ({"jitter_days": False}, "jitter_days_invalid"),
        ({"jitter_days": "7"}, "jitter_days_invalid"),
        ({"jitter_days": 7.0}, "jitter_days_invalid"),
        ({"jitter_days": [7]}, "jitter_days_invalid"),
        ({"jitter_days": MAX_ABS_SHIFT_DAYS + 1}, "jitter_days_out_of_range"),
        ({"min_days": MAX_ABS_SHIFT_DAYS + 1}, "min_days_out_of_range"),
        ({"min_days": -MAX_ABS_SHIFT_DAYS - 1}, "min_days_out_of_range"),
        ({"max_days": MAX_ABS_SHIFT_DAYS + 1}, "max_days_out_of_range"),
        ({"max_days": "106752"}, "max_days_invalid"),
        ({"min_days": "abc"}, "min_days_invalid"),
        ({"max_days": None}, "max_days_invalid"),
        ({"min_days": [1]}, "min_days_invalid"),
        ({"max_days": float("inf")}, "max_days_invalid"),
        ({"min_days": float("nan")}, "min_days_invalid"),
    ],
)
def test_bad_window_is_a_fixed_problem_and_a_value_free_error(
    cfg: dict[str, Any], problem: str
) -> None:
    assert shift_window_problem(cfg) == problem
    with pytest.raises(PlanCompileError) as exc:
        shift_window(cfg)
    key, message = WINDOW_PROBLEMS[problem]
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path == f"provider_config.{key}"
    assert isinstance(exc.value, ValueError)
    assert_summary_text(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__context__ is None


# --- 3. Refusal at compile (top level and nested) and at native admission ---------------------

_REFUSED: list[tuple[dict[str, Any], str]] = [
    ({"jitter_days": 5, "min_days": -1}, "jitter_days"),
    ({"jitter_days": 5, "max_days": 1}, "jitter_days"),
    ({"jitter_days": "7"}, "jitter_days"),
    ({"jitter_days": True}, "jitter_days"),
    ({"jitter_days": -1}, "jitter_days"),
    ({"jitter_days": MAX_ABS_SHIFT_DAYS + 1}, "jitter_days"),
    ({"min_days": -MAX_ABS_SHIFT_DAYS - 1}, "min_days"),
    ({"max_days": MAX_ABS_SHIFT_DAYS + 1}, "max_days"),
    ({"min_days": "abc"}, "min_days"),
    ({"max_days": float("nan")}, "max_days"),
]


def _top(provider_config: dict[str, Any]) -> dict[str, Any]:
    column = {
        "name": "dob",
        "strategy": "date_shift",
        "namespace": "ds_ns",
        "provider_config": {"date_format": "%Y-%m-%d", **provider_config},
    }
    return {"tables": [{"name": "t", "columns": [column]}]}


def _nested(provider_config: dict[str, Any]) -> dict[str, Any]:
    column = {
        "name": "payload",
        "strategy": "nested",
        "namespace": "ds_ns",
        "provider_config": {
            "target": "$.dob",
            "strategy": "date_shift",
            "strategy_config": {"date_format": "%Y-%m-%d", **provider_config},
        },
    }
    return {"tables": [{"name": "t", "columns": [column]}]}


@pytest.mark.parametrize(("provider_config", "key"), _REFUSED)
@pytest.mark.parametrize("shape", [_top, _nested], ids=["top_level", "nested"])
def test_window_invalid_refused_at_compile(
    provider_config: dict[str, Any], key: str, shape: Any
) -> None:
    config = shape(provider_config)
    with pytest.raises(PlanCompileError) as exc:
        check_date_shift_window(config)
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path is not None
    assert exc.value.path.endswith(f".{key}")
    assert "tables.t.columns." in exc.value.path
    assert exc.value.__cause__ is None
    assert exc.value.__context__ is None
    # The profile-free compile entry runs the same check, before any source is read.
    with pytest.raises(PlanCompileError) as entry:
        run_config_only_checks(config)
    assert entry.value.code == "date_shift_window_invalid"


@pytest.mark.parametrize(
    "provider_config",
    [{}, {"jitter_days": 15}, {"min_days": -30, "max_days": 30}, {"min_days": 7}],
)
@pytest.mark.parametrize("shape", [_top, _nested], ids=["top_level", "nested"])
def test_valid_windows_compile(provider_config: dict[str, Any], shape: Any) -> None:
    check_date_shift_window(shape(provider_config))


@pytest.mark.parametrize("shape", [_top, _nested], ids=["top_level", "nested"])
def test_a_string_bound_is_refused_at_compile(shape: Any) -> None:
    with pytest.raises(PlanCompileError) as exc:
        check_date_shift_window(shape({"min_days": "7"}))
    assert exc.value.code == "date_shift_window_invalid"
    assert exc.value.path is not None and exc.value.path.endswith(".min_days")


@pytest.mark.parametrize(("provider_config", "key"), _REFUSED)
def test_native_admission_agrees_with_compile(provider_config: dict[str, Any], key: str) -> None:
    rejection = date_shift_config_rejection(
        "dob",
        "t",
        None,
        namespace="ds_ns",
        provider_config={"date_format": "%Y-%m-%d", **provider_config},
    )
    reason = None if rejection is None else rejection.reason
    assert reason is not None and reason.startswith("date_shift_"), reason
    assert reason.endswith(":dob")


@pytest.mark.parametrize(
    "provider_config", [{"jitter_days": MAX_ABS_SHIFT_DAYS}, {"jitter_days": 1}, {}]
)
def test_native_admission_takes_a_valid_window(provider_config: dict[str, Any]) -> None:
    assert (
        date_shift_config_rejection(
            "dob",
            "t",
            None,
            namespace="ds_ns",
            provider_config={"date_format": "%Y-%m-%d", **provider_config},
        )
        is None
    )


@pytest.mark.parametrize("provider_config", [{"jitter_days": 106_751}, {"jitter_days": 0}])
def test_native_admission_refuses_a_jitter_days_outside_the_rule(
    provider_config: dict[str, Any],
) -> None:
    rejection = date_shift_config_rejection(
        "dob",
        "t",
        None,
        namespace="ds_ns",
        provider_config={"date_format": "%Y-%m-%d", **provider_config},
    )
    assert rejection is not None and rejection.reason.startswith("date_shift_jitter_days_")
