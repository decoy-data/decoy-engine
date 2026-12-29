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
from enum import Enum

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


class WhenTypeProblem(Enum):
    """Which edit repairs a comparison of two types."""

    TEXT_WITH_NUMBER = "text with a number"
    TEXT_WITH_BOOLEAN = "text with a boolean"
    NUMBER_WITH_TEXT = "number with text"
    BOOLEAN_WITH_TEXT = "boolean with text"
    NOT_A_DATE = "date with something else"
    NOT_A_TIMESTAMP = "timestamp with something else"
    OFFSET_NOT_WANTED = "timestamp with an offset"
    OFFSET_MISSING = "zoned timestamp without an offset"
    NO_LITERAL = "a type with no literal"
    DATE_NOT_COMPARED = "date in a derived expression"
    # Only in the free expressions of a transform (`expressions._expression_types`).
    TEXT_IN_ARITHMETIC = "text in arithmetic"
    LONG_EXPONENT = "number with an exponent of ten digits or more"
    NUMBER_IN_TEXT = "number in a join of text"
    TWO_COLUMNS = "text column with a column of another type"
    NO_VALUE = "no text, number or truth value"


@dataclass(frozen=True)
class WhenTypeMismatch:
    """The first comparison of two types: the column it reads and the problem. It never carries the
    literal."""

    reference: str
    problem: WhenTypeProblem


def literal_problem(held: str | None, value: Scalar) -> WhenTypeProblem | None:
    """What is wrong with comparing a column that holds `held` with `value`, or None."""
    text = isinstance(value, str)
    if held == STRING and not text:
        boolean = isinstance(value, bool)
        return WhenTypeProblem.TEXT_WITH_BOOLEAN if boolean else WhenTypeProblem.TEXT_WITH_NUMBER
    if held == NUMBER and text:
        return WhenTypeProblem.NUMBER_WITH_TEXT
    if held == BOOL and text:
        return WhenTypeProblem.BOOLEAN_WITH_TEXT
    if held == DATE and not (isinstance(value, str) and is_iso_date(value)):
        return WhenTypeProblem.NOT_A_DATE
    if held in (TIMESTAMP, TIMESTAMP_TZ):
        moment = family_of_moment(value) if isinstance(value, str) else None
        if moment is None:
            return WhenTypeProblem.NOT_A_TIMESTAMP
        if moment != held:
            zoned = held == TIMESTAMP_TZ
            return WhenTypeProblem.OFFSET_MISSING if zoned else WhenTypeProblem.OFFSET_NOT_WANTED
    return WhenTypeProblem.NO_LITERAL if held in (TIME, BINARY) else None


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


__all__ = ["WhenTypeMismatch", "WhenTypeProblem", "literal_problem", "when_type_mismatch"]
