"""AT-CHK (PROP-FALLBACK E-F2): the derived-column ref check skips only `ValidationError`.

`compile_expr` raises `decoy_engine.errors.ValidationError` for every malformed expression.
The plan check leaves those to execution time (no double report) and lets anything else
propagate from plan compile.
"""

from __future__ import annotations

from typing import Any

import pytest

import decoy_engine.expressions as expressions
from decoy_engine.errors import ValidationError
from decoy_engine.plan._checks import check_derived_column_refs


def _config(expression: str) -> dict[str, Any]:
    return {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "a", "strategy": "passthrough"},
                    {
                        "name": "d",
                        "strategy": "derived",
                        "provider_config": {"expression": expression},
                    },
                ],
            }
        ]
    }


_MALFORMED = {
    "parse_error": "a +",
    "dunder_identifier": "__class__",
    "bad_string_escape": '"\\xZZ"',
    "deep_nesting": "(" * 60 + "a" + ")" * 60,
}


@pytest.mark.parametrize("expression", list(_MALFORMED.values()), ids=list(_MALFORMED))
def test_malformed_expression_is_skipped_by_the_plan_check(expression: str) -> None:
    """No-regression pin: each `compile_expr` raise site is still left to execution time."""
    with pytest.raises(ValidationError):
        expressions.compile_expr(expression)
    check_derived_column_refs(_config(expression))


def test_a_well_formed_missing_ref_is_still_reported() -> None:
    from decoy_engine.plan import PlanCompileError

    with pytest.raises(PlanCompileError):
        check_derived_column_refs(_config("a + nope"))


def test_non_validation_error_from_compile_expr_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail-before: the broad catch skips a `RuntimeError`."""

    def _boom(_expr: str) -> Any:
        raise RuntimeError("injected fault")

    monkeypatch.setattr(expressions, "compile_expr", _boom)
    with pytest.raises(RuntimeError, match="injected fault"):
        check_derived_column_refs(_config("a + 1"))
