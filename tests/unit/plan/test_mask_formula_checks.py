"""EXPR-ENGINE P2 (AT-P2b, AT-P2f): a mask formula that cannot run is refused before any run.

A missing, non-text, empty or blank formula is `mask.formula_missing` (the required-settings
registry). Text that does not parse, or syntax the evaluator cannot run, is
`mask.formula_invalid`. Both come from `compile_plan` and from `run_config_only_checks`
(`decoy validate`), and from a `nested` child.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import compile_plan
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.profile import ColumnProfile, Profile, TableProfile

_MISSING = "mask.formula_missing"
_INVALID = "mask.formula_invalid"
_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"


def _config(column: dict[str, Any]) -> dict[str, Any]:
    return {"tables": [{"name": "t", "columns": [{"name": "c", **column}]}]}


def _formula_column(provider_config: dict[str, Any]) -> dict[str, Any]:
    return _config({"strategy": "formula", "provider_config": provider_config})


def _nested_column(child_formula: Any) -> dict[str, Any]:
    return _config(
        {
            "strategy": "nested",
            "provider_config": {
                "target": "$.a",
                "strategy": "formula",
                "strategy_config": {"formula": child_formula},
            },
        }
    )


_CASES = [
    pytest.param(_formula_column({}), _MISSING, id="absent"),
    pytest.param(_formula_column({"formula": ""}), _MISSING, id="empty"),
    pytest.param(_formula_column({"formula": "   "}), _MISSING, id="blank"),
    pytest.param(_formula_column({"formula": 0}), _MISSING, id="not-text"),
    pytest.param(_nested_column(""), _MISSING, id="nested-empty"),
    pytest.param(_formula_column({"formula": "value +"}), _INVALID, id="does-not-parse"),
    pytest.param(_formula_column({"formula": "lambda: 1"}), _INVALID, id="lambda"),
]


def _profile() -> Profile:
    column = ColumnProfile(
        name="c",
        dtype="object",
        row_count=10,
        null_count=0,
        distinct_count=10,
        sampled=False,
        is_candidate_key_sampled=False,
        declared_pk=False,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )
    return Profile(
        schema_version=1,
        tables=(TableProfile(name="t", row_count=10, columns=(column,)),),
        relationships=(),
        profiled_at=datetime(2026, 5, 27),
        decoy_engine_version="0.1.0",
    )


@pytest.mark.parametrize(("config", "code"), _CASES)
def test_compile_plan_refuses(config: dict[str, Any], code: str) -> None:
    with pytest.raises(PlanCompileError) as caught:
        compile_plan(config, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert caught.value.code == code
    if code == _INVALID:  # a config reason raised by a plan error keeps its namespace
        assert caught.value.code.namespace == "config"


@pytest.mark.parametrize(("config", "code"), _CASES)
def test_validate_entry_refuses_the_same_code(config: dict[str, Any], code: str) -> None:
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config)
    assert caught.value.code == code
    if code == _INVALID:
        assert caught.value.code.namespace == "config"


def test_a_mask_formula_refusal_keeps_the_config_symbol() -> None:
    """The mask-side check forwards `reasons.config.MASK_FORMULA_INVALID` through `_located`; the
    wire code also exists under `runtime` and not under `plan`, so a `str()` would lose it."""
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(_formula_column({"formula": "value +"}))
    assert (caught.value.code.namespace, str(caught.value.code)) == ("config", _INVALID)


def test_a_working_draw_formula_is_not_refused() -> None:
    """P2 checks syntax and evaluability only; draw rules belong to P1."""
    run_config_only_checks(_formula_column({"formula": "value + gauss(0, 1)"}))


def test_the_error_names_the_column_not_the_formula() -> None:
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(_formula_column({"formula": "SECRET-TEXT +"}))
    assert "SECRET-TEXT" not in str(caught.value)
    assert caught.value.path == "tables.t.columns.c.provider_config.formula"


@pytest.mark.parametrize(
    "relative",
    [
        "config/_generate_options.py",
        "plan/checks/_generate_columns.py",
        "plan/checks/_formula_types.py",
    ],
)
def test_every_formula_check_uses_the_one_parser(relative: str) -> None:
    """AT-P2f: the three formula checks share `parse_formula`; none parses a formula itself."""
    text = (_SRC / relative).read_text(encoding="utf-8")
    assert "parse_formula" in text
    assert "ast.parse(" not in text
