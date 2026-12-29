"""The one type rule of the `when:` predicate: a column is compared with a literal of its own type.

A literal of another type decides no row and the evaluator says nothing. The rule reads the parsed
predicate one comparison at a time. A boolean and a number compare with each other as Python does,
and a column of unknown type is left to the evaluator. The caller says what a column holds, from
the config and schemas before a run (`plan._checks_when`) and from the frame when the predicate is
evaluated (`execution._when_gate`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from decoy_engine.contracts.value_kind import (
    BINARY,
    BOOL,
    DATE,
    NUMBER,
    STRING,
    TIME,
    TIMESTAMP,
    TIMESTAMP_TZ,
    family_of_moment,
)
from decoy_engine.expressions._when_dates import is_iso_date
from decoy_engine.expressions._when_parser import Scalar, WhenExpr, leaf_literals, when_leaves
from decoy_engine.reasons import TypeProblem


@dataclass(frozen=True)
class WhenTypeMismatch:
    """The first comparison of two types: the column it reads and the problem. It never carries the
    literal."""

    reference: str
    problem: TypeProblem


def literal_problem(held: str | None, value: Scalar) -> TypeProblem | None:
    """What is wrong with comparing a column that holds `held` with `value`, or None."""
    text = isinstance(value, str)
    if held == STRING and not text:
        boolean = isinstance(value, bool)
        return TypeProblem.TEXT_WITH_BOOLEAN if boolean else TypeProblem.TEXT_WITH_NUMBER
    if held == NUMBER and text:
        return TypeProblem.NUMBER_WITH_TEXT
    if held == BOOL and text:
        return TypeProblem.BOOLEAN_WITH_TEXT
    if held == DATE and not (isinstance(value, str) and is_iso_date(value)):
        return TypeProblem.NOT_A_DATE
    if held in (TIMESTAMP, TIMESTAMP_TZ):
        moment = family_of_moment(value) if isinstance(value, str) else None
        if moment is None:
            return TypeProblem.NOT_A_TIMESTAMP
        if moment != held:
            zoned = held == TIMESTAMP_TZ
            return TypeProblem.OFFSET_MISSING if zoned else TypeProblem.OFFSET_NOT_WANTED
    return TypeProblem.NO_LITERAL if held in (TIME, BINARY) else None


def when_type_mismatch(
    ast: WhenExpr, family_of: Callable[[str], str | None]
) -> WhenTypeMismatch | None:
    """The first leaf that compares two types, or None. `family_of` gives what a column holds
    (`contracts.value_kind.compared_family_of_type`), or None when it is not known."""
    for leaf in when_leaves(ast):
        held = family_of(leaf.ref)
        for value in leaf_literals(leaf):
            problem = literal_problem(held, value)
            if problem is not None:
                return WhenTypeMismatch(leaf.ref, problem)
    return None


__all__ = ["WhenTypeMismatch", "literal_problem", "when_type_mismatch"]
