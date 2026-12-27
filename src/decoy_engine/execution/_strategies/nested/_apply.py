"""Running the child of one nested rule, and the checks that guard writing its output back.

Split from the handler for its size cap. Pure value handling on cells the handler already read
and matched: no physical read or write.

Overlap between rules is decided on structured path tuples (field names and list indexes), never
on path text, so `$.a` is not a prefix of `$.ab` and a key that holds a dot does not collide with
a nested path.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._row_errors import RowError, translate_row_errors
from decoy_engine.generation.pool._events import QualityWarning

__all__ = [
    "LEAF_COLUMN",
    "RuleOutput",
    "match_path",
    "name_outer_column",
    "refuse_corrupting_write",
    "refuse_rule_overlap",
    "remap_row_errors",
]

LEAF_COLUMN = "_nested_leaves"


def match_path(match: Any) -> tuple[str | int, ...]:
    """The structured path of a match: field names and list indexes, root first."""
    return tuple(match.full_path.keys)


def _related(a: tuple[Any, ...], b: tuple[Any, ...]) -> bool:
    """Equal, or one is an ancestor of the other."""
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def refuse_rule_overlap(column: str, per_rule: list[tuple[int, list[tuple[Any, ...]]]]) -> None:
    """Fail the column closed when two rules reach the same position or an ancestor and descendant.

    `per_rule` holds `(rule index, match paths)` for the rules that matched one cell. Called
    before any write, so a refused cell is never half masked. The text names the column and the
    rule indexes only.
    """
    clash: tuple[int, int] | None = None
    for i, (first, first_paths) in enumerate(per_rule):
        for second, second_paths in per_rule[i + 1 :]:
            if clash is None and any(_related(a, b) for a in first_paths for b in second_paths):
                clash = (first, second)
    if clash is not None:
        raise StrategyError(
            code=reasons.runtime.NESTED_RULES_OVERLAP,
            strategy="nested",
            message=(
                f"rules {clash[0]} and {clash[1]} of nested column {name_repr(column)} select the same "
                "position or an ancestor and its descendant. Failing closed so one rule cannot "
                "overwrite the other."
            ),
        )


def _writeback_would_corrupt(full_path: Any, root: Any) -> bool:
    """True if writing at `full_path` would not replace the selected value.

    `TargetPath.find` only selects through the right container (a name in an object, a position
    in an array), so this re-walks the keys against the cell as a second check at the write: a
    key whose container has the other type, or is gone, fails closed instead of writing a new key
    next to the cleartext.
    """
    node = root
    for key in full_path.keys:
        if isinstance(key, int):
            if not isinstance(node, list) or not 0 <= key < len(node):
                return True
        elif not isinstance(node, dict) or key not in node:
            return True
        node = node[key]
    return False


def refuse_corrupting_write(match: Any, root: Any, column: str) -> None:
    """Fail closed when the write for `match` would not replace the matched value (a leak)."""
    if _writeback_would_corrupt(match.full_path, root):
        raise StrategyError(
            code=reasons.runtime.NESTED_TARGET_UNWRITABLE_CONTAINER,
            strategy="nested",
            message=(
                f"nested target resolved to a match whose masked value "
                f"cannot be written back reliably for column {name_repr(column)} "
                f"(an array/index selector applied to a JSON object; "
                f"the write would not replace the object). Failing closed to "
                f"avoid leaking the source value. Use `$.*` or a member name "
                f"for an object, and `[*]` or an index only for an array."
            ),
        )


@dataclass(frozen=True)
class RuleOutput:
    """What one rule's child produced: a value per collected leaf, and the cells it broke."""

    values: list[Any]
    non_finite_positions: set[int]
    warnings: list[QualityWarning]


def name_outer_column(warnings: Iterable[QualityWarning], column: str) -> list[QualityWarning]:
    """The child's warnings with the real column in place of the synthetic leaf column."""
    return [replace(w, column=column) if w.column == LEAF_COLUMN else w for w in warnings]


def remap_row_errors(
    errors: list[RowError], first: int, leaf_outer_pos: list[int], column: str
) -> None:
    """Move the child's row errors from leaf positions to the real (outer row, outer column).

    Left unmapped, quarantine would drop the wrong outer row and leak the real one.
    """
    child_errs = errors[first:]
    if not child_errs:
        return
    del errors[first:]

    def unmappable(e: RowError) -> StrategyError:
        # An unattributable error in a leak-prevention path fails the job rather than guess
        # an outer row and risk quarantining the wrong one.
        return StrategyError(
            code=reasons.runtime.NESTED_CHILD_ROW_ERROR_UNMAPPABLE,
            strategy="nested",
            message=(
                f"nested child recorded a RowError at leaf position "
                f"{e.row_index}, outside the collected-leaf range "
                f"[0, {len(leaf_outer_pos)}) for column {name_repr(column)}; it "
                "cannot be mapped to an outer row. Failing closed."
            ),
        )

    errors.extend(
        replace(e, column=column)
        for e in translate_row_errors(child_errs, leaf_outer_pos, unmappable)
    )
