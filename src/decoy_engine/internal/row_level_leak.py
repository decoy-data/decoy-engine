"""The row-level leak strategies: the one mapping the leakage scan and the `when:` gate share.

A faker or date_shift column draws from a small shared domain, so the leak check judges it row by
row (its own source cell against its own delivered cell) instead of by shared value. `LeakMode`
names how the counts are judged; `RowLevelRule.handler_names_rows` says whether the strategy's
handler records its own eligible rows (date_shift) or the `when:` selection is the eligible set
(faker). A strategy not listed here keeps the value-set check.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class LeakMode(Enum):
    VALUE_SET = "value_set"  # any source value in the output is a leak
    ROW_EQUAL = "row_equal"  # own-row matches above the shared ratio are a leak
    ROW_EQUAL_ALLOW_ZERO = "row_equal_allow_zero"  # equal rows fine; fail only if none moved


@dataclass(frozen=True)
class RowLevelRule:
    mode: LeakMode
    handler_names_rows: bool


ROW_LEVEL: dict[str, RowLevelRule] = {
    "faker": RowLevelRule(LeakMode.ROW_EQUAL, False),
    "date_shift": RowLevelRule(LeakMode.ROW_EQUAL_ALLOW_ZERO, True),
}
