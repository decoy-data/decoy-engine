"""One table says which calls of the expression language a transform has."""

from __future__ import annotations

from decoy_engine.expressions._lark_parser import _PARSER
from decoy_engine.expressions._transform_syntax import FUNCTIONS
from decoy_engine.reasons import TypeProblem, type_problem_text


def _grammar_calls() -> set[str]:
    """The words the grammar reads as `word(`."""
    words = {t.name: t.pattern.value for t in _PARSER.terminals}
    return {
        words[rule.expansion[0].name]
        for rule in _PARSER.rules
        if len(rule.expansion) > 1
        and rule.expansion[0].is_term
        and words.get(rule.expansion[1].name) == "("
    }


def test_the_table_lists_the_calls_of_the_grammar() -> None:
    assert set(FUNCTIONS) == _grammar_calls()


def test_the_refusal_names_no_function() -> None:
    text = str(type_problem_text(TypeProblem.GENERATE_ONLY_FUNCTION))
    assert not [name for name in FUNCTIONS if f"{name}(" in text]
