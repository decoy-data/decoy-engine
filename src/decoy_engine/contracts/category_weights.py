"""The `weights` of a `categorical` rule: which lists are valid, and the draw table they give.

Plan compile (`weights_problem`) and every run route (`build_cdf`) use the same arithmetic, so a
list that compile accepts is one the run can draw from.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Any, NamedTuple

import numpy as np

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import OptionProblem

__all__ = [
    "WEIGHTED_CDF_RES",
    "WeightFault",
    "WeightProblem",
    "admit_weights",
    "build_cdf",
    "weights_problem",
    "weights_shape_problem",
]

# Resolution for the deterministic-weighted CDF. 1_000_000 supports
# weights down to 1e-6 with the precision the CDF rounding allows.
WEIGHTED_CDF_RES = 1_000_000

# Exact weight types, decided on `type(w)` alone so a subclass (bool, a float subclass with
# a lying `__float__`) is refused rather than trusted. Integer members are built from C type
# codes because named numpy integer aliases differ by platform.
_EXACT_INT_TYPES: frozenset[type] = frozenset({int} | {np.dtype(c).type for c in "bBhHiIlLqQ"})
_EXACT_FLOAT_TYPES: frozenset[type] = frozenset({float, np.float16, np.float32, np.float64})
_MAX_DOUBLE_RATIO = float.as_integer_ratio(sys.float_info.max)


class WeightFault(Enum):
    """Why weights give no draw table."""

    NOT_A_LIST = "is not a list"
    WRONG_COUNT = "does not have one weight for each category"
    NOT_A_NUMBER = "is not a number"
    NOT_FINITE = "is NaN or infinite"
    NEGATIVE = "is negative"
    SUM_TOO_LARGE = "sum above the largest finite double"
    SUM_ZERO = "sum to 0"
    NEVER_DRAWN = "is below the resolution of the draw table"


class WeightProblem(NamedTuple):
    """The fault, and the place of the first weight that has it, from 0. A fault of the sum has no place."""

    fault: WeightFault
    place: int = -1


# What a list without the fault is, for a message.
_VALID: Mapping[WeightFault, object] = {
    WeightFault.NOT_A_LIST: SafeText.const("a list with one number for each category"),
    WeightFault.WRONG_COUNT: SafeText.const("a list with one number for each category"),
    WeightFault.NOT_A_NUMBER: SafeText.const("a list of numbers only, without quotes"),
    WeightFault.NOT_FINITE: SafeText.const("a list of finite numbers"),
    WeightFault.NEGATIVE: SafeText.const("a list without a negative number"),
    WeightFault.SUM_TOO_LARGE: SafeText.const("a list with a finite sum"),
    WeightFault.SUM_ZERO: SafeText.const("a list with at least one number above 0"),
    WeightFault.NEVER_DRAWN: SafeText.const(
        "a list without a positive weight so small that it gets no slot of the draw, which is "
        "below about one millionth of the total"
    ),
}


def weights_shape_problem(weights: Any, categories: Any) -> WeightProblem | None:
    """The fault of weights that are not a list with one entry for each category, or None."""
    if not isinstance(weights, (list, tuple)):
        return WeightProblem(WeightFault.NOT_A_LIST)
    if not isinstance(categories, (list, tuple)) or len(weights) != len(categories):
        return WeightProblem(WeightFault.WRONG_COUNT)
    return None


def admit_weights(weights: Sequence[Any]) -> list[Any] | WeightProblem:
    """The weights unchanged, as a list, when every one is an exact admitted type.

    The single type admission for categorical weights: every route that builds a CDF
    (resident handler, out-of-core group B, native prepared artifact) passes the raw
    configured weights here, never a coerced copy, and `build_cdf` calls it again."""
    for i, w in enumerate(weights):
        if type(w) not in _EXACT_INT_TYPES and type(w) not in _EXACT_FLOAT_TYPES:
            return WeightProblem(WeightFault.NOT_A_NUMBER, i)
    return list(weights)


def _exact_ratios(weights: Sequence[Any]) -> list[tuple[int, int]] | WeightProblem:
    """Each weight as an exact `(numerator, power-of-two denominator)`; refusals run as
    whole-vector passes (type, then non-finite) and report the lowest index only."""
    admitted = admit_weights(weights)
    if isinstance(admitted, WeightProblem):
        return admitted
    ratios: list[tuple[int, int]] = []
    for i, w in enumerate(admitted):
        if type(w) in _EXACT_INT_TYPES:
            ratios.append((int(w), 1))
            continue
        x = float(w)
        if not math.isfinite(x):
            return WeightProblem(WeightFault.NOT_FINITE, i)
        ratios.append(float.as_integer_ratio(x))
    return ratios


def build_cdf(weights: Sequence[Any]) -> list[int] | WeightProblem:
    """Cumulative integer thresholds over ``WEIGHTED_CDF_RES``: entry i is the exclusive
    upper bound for category i, so ``bisect_right(cdf, x)`` maps a uniform ``x`` in
    ``[0, WEIGHTED_CDF_RES)`` to its category.

    Exact arithmetic, so the result does not depend on the interpreter's float summation
    (CPython 3.12 made ``sum()`` of floats compensated). Every finite binary64 value is a
    dyadic rational (IEEE 754-2019 section 3.3; ``float.as_integer_ratio``), so scaling to
    the largest power-of-two denominator makes each weight, prefix sum ``C_i`` and total
    ``T`` an exact ``int``. Thresholds are ``(2 * C_i * RES + T) // (2 * T)`` (round half
    up): the integer-frequency normalization of range coding and ANS (Witten, Neal, Cleary
    1987, CACM 30(6); Duda 2013, arXiv:1311.2540).

    Problems, each a whole-vector pass reporting the lowest index and no weight value:
    not a number, NaN or infinite, negative, total above the largest double or zero, and
    a positive weight whose slot rounds to zero width (QA-3 F9: such a category would
    never be selected)."""
    ratios = _exact_ratios(weights)
    if isinstance(ratios, WeightProblem):
        return ratios
    for i, (num, _) in enumerate(ratios):
        if num < 0:
            return WeightProblem(WeightFault.NEGATIVE, i)
    denom = max((d for _, d in ratios), default=1)
    scaled = [num * (denom // d) for num, d in ratios]
    total = 0
    for v in scaled:
        total += v
    max_num, max_den = _MAX_DOUBLE_RATIO
    if total * max_den > max_num * denom:
        return WeightProblem(WeightFault.SUM_TOO_LARGE)
    if total == 0:
        return WeightProblem(WeightFault.SUM_ZERO)
    cdf: list[int] = []
    running = 0
    prev_threshold = 0
    for i, v in enumerate(scaled):
        running += v
        threshold = (2 * running * WEIGHTED_CDF_RES + total) // (2 * total)
        if v > 0 and threshold == prev_threshold:
            return WeightProblem(WeightFault.NEVER_DRAWN, i)
        prev_threshold = threshold
        cdf.append(threshold)
    return cdf


def weights_problem(config: Mapping[str, Any]) -> OptionProblem | None:
    """Why the `weights` of a config give no draw table for its `categories`, or None.

    A run draws from the table, so what this accepts is what a run can use. `categories` itself has
    its own check."""
    weights = config.get("weights")
    found = weights_shape_problem(weights, config.get("categories"))
    if found is None:
        table = build_cdf(weights)  # type: ignore[arg-type]
        found = table if isinstance(table, WeightProblem) else None
    if found is None:
        return None
    return OptionProblem(reasons.plan.STRATEGY_OPTION_VALUE_INVALID, _VALID[found.fault])
