"""The kind of a refused expression that meets two types, and the one text of each kind."""

from __future__ import annotations

import copy
import pickle
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.execution._transforms import TransformError
from decoy_engine.plan import PlanCompileError
from decoy_engine.reasons import TypeProblem, type_problem_text
from decoy_engine.safe_output import SafeText

PLANTED = "planted-value"


def _plan(problem: object) -> PlanCompileError:
    code = reasons.plan.WHEN_LITERAL_TYPE_MISMATCH
    return PlanCompileError(code, "tables.t.columns.c.when", reference="k", problem=problem)


def _run(problem: Any) -> TransformError:
    code = reasons.runtime.EXPRESSION_LITERAL_TYPE_MISMATCH
    return TransformError(code, column="k", problem=problem)


def test_each_kind_has_a_text_of_its_own() -> None:
    texts = [type_problem_text(kind) for kind in TypeProblem]
    assert all(type(text) is SafeText for text in texts)
    assert len({str(text) for text in texts}) == len(TypeProblem)


@pytest.mark.parametrize("build", [_plan, _run])
@pytest.mark.parametrize("kind", TypeProblem)
def test_an_error_and_its_copies_carry_the_kind_and_its_text(build: Any, kind: TypeProblem) -> None:
    error = build(kind)
    for held in (error, copy.copy(error), pickle.loads(pickle.dumps(error))):  # noqa: S301
        assert type(held.problem) is str
        assert held.problem == kind == kind.value
        assert str(type_problem_text(kind)) in str(held)
        assert str(held) == str(error)


@pytest.mark.parametrize("build", [_plan, _run])
@pytest.mark.parametrize("other", [None, PLANTED, "TEXT_WITH_NUMBER", 1, [PLANTED]])
def test_an_error_keeps_nothing_that_is_no_kind(build: Any, other: object) -> None:
    error = build(other)
    assert error.problem is None
    assert PLANTED not in str(error) + repr(error)
    assert str(error) == str(build(None))


@pytest.mark.parametrize("kind", TypeProblem)
def test_the_text_is_found_by_the_string_that_an_error_holds(kind: TypeProblem) -> None:
    assert type_problem_text(kind.value) is type_problem_text(kind)


def test_the_boundary_of_a_public_entry_keeps_the_kind() -> None:
    @reasons.refusal_boundary(lambda: _run(None), entry="test")
    def entry() -> None:
        raise _run(TypeProblem.TWO_COLUMNS)

    with pytest.raises(TransformError) as caught:
        entry()
    assert caught.value.problem == TypeProblem.TWO_COLUMNS


@pytest.mark.parametrize("other", [PLANTED, "TEXT_WITH_NUMBER", None, [PLANTED]])
def test_the_text_of_something_else_is_refused_without_an_echo(other: Any) -> None:
    with pytest.raises(TypeError) as caught:
        type_problem_text(other)
    assert str(caught.value) == "type_problem_text takes a TypeProblem"
    assert caught.value.__context__ is None
