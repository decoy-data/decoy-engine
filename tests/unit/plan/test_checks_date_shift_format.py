"""Compile-time rejection of a date_shift `date_format` that cannot write a shifted date back.

`mixed` and `ISO8601` are pandas-only names, and `foo` or `%H:%M:%S` has no date directive. On
main they wrote the format text over every date. date_shift now shares the rule bucket_perturb
uses, at the top level and inside a `nested` child, with a backstop in the handler.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies import _date_shift
from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.transforms import bucket_perturb
from decoy_engine.transforms.dates import _format_rule
from tests._refusal_text import assert_summary_text

CODE = "date_shift_date_format_unsupported"
REFUSED = ["mixed", "ISO8601", "foo", "%H:%M:%S"]


def _config(provider_config: dict[str, Any], *, strategy: str = "date_shift") -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "tables": [
            {
                "name": "visits",
                "columns": [
                    {
                        "name": "seen_on",
                        "strategy": strategy,
                        "namespace": "dates",
                        "provider_config": provider_config,
                    }
                ],
            }
        ],
    }


def _nested(child_config: dict[str, Any]) -> dict[str, Any]:
    return _config(
        {"target": "$.seen", "strategy": "date_shift", "strategy_config": child_config},
        strategy="nested",
    )


@pytest.mark.parametrize("fmt", REFUSED)
def test_a_top_level_column_is_refused(fmt: str) -> None:
    cfg = _config({"min_days": -5, "max_days": 5, "date_format": fmt})
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert exc.value.code == CODE
    assert exc.value.path.endswith("seen_on.provider_config.date_format")
    assert_summary_text(exc.value)
    assert fmt not in exc.value.message.replace("date_format", "")  # value-free


@pytest.mark.parametrize("fmt", REFUSED)
def test_a_nested_child_is_refused(fmt: str) -> None:
    cfg = _nested({"min_days": -5, "max_days": 5, "date_format": fmt})
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert exc.value.code == CODE
    assert exc.value.path.endswith("strategy_config.date_format")


@pytest.mark.parametrize("fmt", ["%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %z"])
def test_an_explicit_date_pattern_still_compiles(fmt: str) -> None:
    run_config_only_checks(_config({"min_days": -5, "max_days": 5, "date_format": fmt}))


@pytest.mark.parametrize("fmt", REFUSED)
def test_the_handler_backstop_refuses_without_compile(fmt: str) -> None:
    ctx: Any = type("Ctx", (), {"nested_outer_column": None})()
    with pytest.raises(StrategyError) as exc:
        _date_shift._required_format({"date_format": fmt}, "seen_on", ctx, None)
    assert exc.value.code == "date_shift_requires_date_format"
    assert fmt not in str(exc.value)


def test_both_operators_apply_one_rule() -> None:
    assert bucket_perturb.date_format_problem is _format_rule.date_format_problem
    assert _date_shift.date_format_problem is _format_rule.date_format_problem
