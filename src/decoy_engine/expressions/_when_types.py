"""The one type rule of the `when:` predicate: a text column meets text, a number column a number.

Text never equals a number, so such a test selects no row (or every row under `!=` and `not in`)
and the evaluator says nothing. The rule reads the parsed predicate one comparison at a time. It
judges only text against numbers: a boolean, a date and a column of unknown type are left to the
evaluator. The caller says what a column holds, from the config and schemas before a run
(`plan._checks_when`) and from the frame when the predicate is evaluated (`execution._when_gate`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from decoy_engine.contracts.value_kind import NUMBER, STRING
from decoy_engine.expressions._when_parser import Scalar, WhenExpr, leaf_literals, when_leaves


@dataclass(frozen=True)
class WhenTypeMismatch:
    """The first comparison that can never match: the column it reads and that column's family,
    `string` or `number`. It never carries the literal."""

    reference: str
    family: str


def _literal_family(value: Scalar) -> str | None:
    if isinstance(value, bool):
        return None
    return STRING if isinstance(value, str) else NUMBER


def when_type_mismatch(
    ast: WhenExpr, family_of: Callable[[str], str | None]
) -> WhenTypeMismatch | None:
    """The first leaf that compares text with a number, or None. `family_of` gives the family of a
    column (`contracts.value_kind.family`), or None when it is not known."""
    for leaf in when_leaves(ast):
        held = family_of(leaf.ref)
        if held not in (STRING, NUMBER):
            continue
        if any(_literal_family(v) not in (held, None) for v in leaf_literals(leaf)):
            return WhenTypeMismatch(leaf.ref, held)
    return None


__all__ = ["WhenTypeMismatch", "when_type_mismatch"]
