"""EXPR-ENGINE P2 (AT-P2e): a formula that works today gives the same bytes after the fix.

The expected values are literals taken from `origin/main` at the slice base, so the refusal and
the one-parse change cannot move a successful column.
"""

from __future__ import annotations

import random
from typing import Any

import pandas as pd
import pytest
import yaml

from decoy_engine.expressions import make_mask_globals, parse_formula, safe_eval
from decoy_engine.transforms.formula import FormulaStrategy

_TEXT = ["Ab c", None, "xY"]
_INTS = [3, -4, 10]
_FLOATS = [1.5, 2.25, -0.5]

_CASES: list[tuple[str, list[Any], str, list[Any]]] = [
    ("text_upper", _TEXT, "value.upper()", ["AB C", None, "XY"]),
    ("text_double", _TEXT, "value * 2", ["Ab cAb c", None, "xYxY"]),
    ("text_len", _TEXT, "str(len(value))", ["4", None, "2"]),
    ("text_re_sub", _TEXT, "re.sub('[a-z]', '#', value)", ["A# #", None, "#Y"]),
    ("text_conditional", _TEXT, "value if len(value) > 2 else 'short'", ["Ab c", None, "short"]),
    ("text_reverse", _TEXT, "value[::-1]", ["c bA", None, "Yx"]),
    ("text_join", _TEXT, "'-'.join(value.split())", ["Ab-c", None, "xY"]),
    ("int_double", _INTS, "value * 2", [6, -8, 20]),
    ("int_abs", _INTS, "abs(value) + 1", [4, 5, 11]),
    ("int_sign_word", _INTS, "'neg' if value < 0 else 'pos'", ["pos", "neg", "pos"]),
    ("float_round", _FLOATS, "round(value * 2, 1)", [3.0, 4.5, -1.0]),
    ("float_int", _FLOATS, "int(value)", [1, 2, 0]),
]


@pytest.mark.parametrize(
    ("name", "cells", "formula", "expected"), _CASES, ids=[c[0] for c in _CASES]
)
def test_successful_formulas_keep_their_output(
    name: str, cells: list[Any], formula: str, expected: list[Any]
) -> None:
    series = pd.Series(cells, dtype=object if None in cells else None)
    out = FormulaStrategy().apply(series, {"formula": formula, "column": "c"})
    assert out.tolist() == expected


def test_block_scalar_formula_with_leading_spaces_still_runs() -> None:
    # An indentation indicator keeps the body's extra indentation, so the decoded text starts
    # with spaces; ordinary block indentation would be stripped by YAML.
    decoded = yaml.safe_load("formula: |2\n      value.upper()\n")["formula"]
    assert decoded.startswith("    ")
    out = FormulaStrategy().apply(
        pd.Series(_TEXT, dtype=object), {"formula": decoded, "column": "c"}
    )
    assert out.tolist() == ["AB C", None, "XY"]


def test_trailing_semicolon_mask_formula_keeps_its_output() -> None:
    out = FormulaStrategy().apply(
        pd.Series(_TEXT, dtype=object), {"formula": "value.upper();", "column": "c"}
    )
    assert out.tolist() == ["AB C", None, "XY"]


@pytest.mark.parametrize(
    "text",
    ["value.upper();", "i + 1;", "  value + 1  ", "value + 1; 2"],
)
def test_parse_formula_accepts_what_safe_eval_always_ran(text: str) -> None:
    # The generate checks call the same parser, so `i + 1;` is covered by the same spelling set.
    tree = parse_formula(text)
    assert tree is not None
    scope = make_mask_globals(random.Random(0))
    local = {"value": "ab", "i": 1}
    if "upper" not in text:
        local = {"value": 1, "i": 1}
    assert safe_eval(text, scope, local, previously_parsed=tree.body) == safe_eval(
        text, scope, local
    )


@pytest.mark.parametrize("text", ["", "   ", "value +", "lambda: 1", ";"])
def test_parse_formula_still_refuses_what_cannot_run(text: str) -> None:
    assert parse_formula(text) is None
