"""The advice of a type problem names no file of the engine and no type that cannot be declared."""

from __future__ import annotations

from decoy_engine.reasons import TypeProblem, type_problem_text


def test_no_advice_points_to_an_engine_document() -> None:
    assert not [kind for kind in TypeProblem if "docs/" in str(type_problem_text(kind))]


def test_two_columns_advice_covers_a_true_false_column() -> None:
    text = str(type_problem_text(TypeProblem.TWO_COLUMNS))
    assert "cannot be declared true/false" in text and "stored as text" in text
