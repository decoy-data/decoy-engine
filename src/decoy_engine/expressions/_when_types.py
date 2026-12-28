"""The one type rule of a condition: a text column meets text, a number column a number.

Text never equals a number, so such a literal decides no row and the evaluator says nothing. The rule reads the parsed predicate one comparison at a time. It
judges only text against numbers: a boolean, a date and a column of unknown type are left to the
evaluator. The caller says what a column holds, from the config and schemas before a run
(`plan._checks_when`) and from the values when the condition is evaluated (`execution._when_gate`,
and the two `derived` evaluators). `_derived_types` applies the same rule to a `derived` expression.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from decoy_engine.contracts.value_kind import NUMBER, STRING
from decoy_engine.expressions._when_parser import Scalar, WhenExpr, leaf_literals, when_leaves


@dataclass(frozen=True)
class WhenTypeMismatch:
    """The first comparison of text with a number: the column it reads and that column's family,
    `string` or `number`. It never carries the literal."""

    reference: str
    family: str


def _literal_family(value: Scalar | None) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    return STRING if isinstance(value, str) else NUMBER


def mismatches(held: str | None, literals: Iterable[Scalar | None]) -> bool:
    """Whether a column of family `held` is compared with a literal of the other family."""
    if held not in (STRING, NUMBER):
        return False
    return any(_literal_family(v) not in (held, None) for v in literals)


def when_type_mismatch(
    ast: WhenExpr, family_of: Callable[[str], str | None]
) -> WhenTypeMismatch | None:
    """The first leaf that compares text with a number, or None. `family_of` gives the family of a
    column (`contracts.value_kind.family`), or None when it is not known."""
    for leaf in when_leaves(ast):
        held = family_of(leaf.ref)
        if held is not None and mismatches(held, leaf_literals(leaf)):
            return WhenTypeMismatch(leaf.ref, held)
    return None


__all__ = ["WhenTypeMismatch", "mismatches", "when_type_mismatch"]
