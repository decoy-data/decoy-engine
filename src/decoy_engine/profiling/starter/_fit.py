"""What a starter rule changes about a column's type, length and uniqueness.

The facts come from the strategy's own contracts (`contracts.distribution_behavior`,
`contracts.output_width`), the column's rule and the scan. `geo_generalize` here is the ZIP
cascade, the one the starter writes. The new type is the one fact no
contract holds: every rule here writes text, while `date_shift` keeps the type and so is not
here. `fpe` and `truncate` keep digits, so a number the source already holds as text (CSV) stays
a number under them. `tests/unit/profiling/starter/test_fit_against_run.py` compares each rule
with a real run. `_notes` words the result.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.distribution_behavior import distribution_behavior_for
from decoy_engine.contracts.output_width import hash_width, redact_with_of

__all__ = ["DATE", "NUMBER", "TRUE_FALSE", "Fit", "column_fit"]

NUMBER = "number"
DATE = "date"
TRUE_FALSE = "true/false"

_TEXT_WRITERS = frozenset({"hash", "redact", "faker", "fpe", "truncate", "geo_generalize"})
_KEEP_DIGITS = frozenset({"fpe", "truncate", "geo_generalize"})
# The behaviour labels under which two different values can come out the same, apart from
# `redact`, whose own words already say it.
_CAN_REPEAT = frozenset({"coarsens", "destroys_frequency"})
# A typed source says what it stores; a text source says nothing, so the scan's reading decides.
_STORED = {
    ColumnShape.INTEGER: NUMBER,
    ColumnShape.FLOAT: NUMBER,
    ColumnShape.DECIMAL: NUMBER,
    ColumnShape.DECIMAL_WIDE: NUMBER,
    ColumnShape.DATE: DATE,
    ColumnShape.TIMESTAMP_TZ: DATE,
    ColumnShape.TIMESTAMP_NAIVE: DATE,
    ColumnShape.BOOLEAN: TRUE_FALSE,
}
_READ = {"integer": NUMBER, "float": NUMBER, "date": DATE, "boolean": TRUE_FALSE}


@dataclass(frozen=True)
class Fit:
    """`was` is what the column held when it becomes text. `width`: every value gets that many
    characters. `limit`: a value keeps at most that many. `word`: every value becomes it.
    `empties`: a value the rule cannot read, or must not show, comes out empty."""

    was: str = ""
    width: int | None = None
    limit: int | None = None
    word: str = ""
    length_varies: bool = False
    repeats: bool = False
    empties: bool = False


def column_fit(entry: Mapping[str, Any], stats: Any) -> Fit | None:
    """What the column entry `entry` changes on the scanned column `stats`, or None."""
    strategy = entry.get("strategy")
    if strategy not in _TEXT_WRITERS:
        return None
    cfg = dict(entry.get("provider_config") or {})
    shape = getattr(stats, "shape", ColumnShape.UNKNOWN)
    was = _STORED.get(shape) or _READ.get(getattr(stats, "inferred_type", ""), "")
    # A column with no value held nothing: the reader's type for it says nothing about the data.
    if getattr(stats, "distinct_count", None) == 0:
        was = ""
    if strategy in _KEEP_DIGITS and shape is ColumnShape.TEXT and was == NUMBER:
        was = ""
    shortest = getattr(stats, "min_length", None)
    longest = getattr(stats, "max_length", None)
    width = limit = None
    if strategy == "hash" and not shortest == longest == hash_width(cfg):
        width = hash_width(cfg)
    # The level name says how many digits of a ZIP code it keeps.
    zip3 = strategy == "geo_generalize" and cfg["cascade"][0] == "zip3"
    keeps = cfg.get("length") if strategy == "truncate" else 3 if zip3 else None
    cuts = keeps is not None and (longest is None or longest > keeps)
    if cuts:
        limit = keeps
    label = distribution_behavior_for(strategy, tuple(cfg.items()))
    fit = Fit(
        was=was,
        width=width,
        limit=limit,
        word=str(redact_with_of(cfg)) if strategy == "redact" else "",
        length_varies=strategy == "faker",
        repeats=bool(getattr(stats, "is_likely_unique", False))
        and label in _CAN_REPEAT
        and (keeps is None or cuts),
        empties=strategy == "geo_generalize",
    )
    return None if fit == Fit() else fit
