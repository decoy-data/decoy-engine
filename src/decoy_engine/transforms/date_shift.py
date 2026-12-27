"""
Date-format helpers shared by the date strategies.

The date shift itself runs in ``execution/_strategies/_date_shift.py``: a keyed offset derived
from the admitted mask secret. The V1 class that lived here, with an MD5 fallback offset that
could be reversed by search, was deleted (roadmap row 24zb). What stays is the common-format list
(``_COMMON_FORMATS``), imported by ``text_mask`` for date spans in free text (no column strategy
detects a format: it is required), and the one shift-window resolver
(``shift_window``, ``shift_window_problem``) that every date_shift route reads its bounds from.
It also holds the one arithmetic of a typed date, ``shift_typed_days``, and the one rule that turns
a keyed draw into a day offset that is never 0, ``draw_size`` with ``offset_from_index``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import CALENDAR_FIRST_DAY_NUMBER, CALENDAR_LAST_DAY_NUMBER
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Name,
    Problem,
    config_position,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.plan._errors import PlanCompileError, refusal_error

if TYPE_CHECKING:  # `date_preserve` imports this module, so the import would be a cycle
    from decoy_engine.transforms.date_preserve import DatePartition

# The handler's defaults when a config names no bound.
DEFAULT_MIN_DAYS = -365
DEFAULT_MAX_DAYS = 365

# The size limit of a day bound, for every strategy that reads one: a bound is at most this many
# days from zero. It is inside `pd.Timedelta.max.days` (106,751) and keeps `offset + min_days`
# far from int64 overflow on the native side.
MAX_ABS_SHIFT_DAYS = 36_500

# The config keys that set a window. The native admission narrows the types of the first two
# without spelling them, so the reader sentry sees one file that names them.
WINDOW_BOUND_KEYS = ("min_days", "max_days")
# The same keys as text for a message, for the option lists (`transforms.option_lists`).
WINDOW_BOUND_NAMES = (SafeText.const("min_days"), SafeText.const("max_days"))
WINDOW_OPTION_NAMES = (*WINDOW_BOUND_NAMES, SafeText.const("jitter_days"))

# problem word -> (config key it concerns, fixed message). Messages carry no config value.
WINDOW_PROBLEMS: dict[str, tuple[str, str]] = {
    "jitter_days_with_bounds": (
        "jitter_days",
        "jitter_days cannot be combined with min_days or max_days. Use jitter_days alone for "
        "a window of [-N, N], or min_days and max_days for any other window.",
    ),
    "jitter_days_invalid": ("jitter_days", "jitter_days must be an integer of at least 1."),
    "jitter_days_out_of_range": (
        "jitter_days",
        f"jitter_days must be at most {MAX_ABS_SHIFT_DAYS} days.",
    ),
    "min_days_invalid": ("min_days", "min_days must be an integer number of days."),
    "max_days_invalid": ("max_days", "max_days must be an integer number of days."),
    "min_days_out_of_range": (
        "min_days",
        f"min_days must be between -{MAX_ABS_SHIFT_DAYS} and {MAX_ABS_SHIFT_DAYS} days.",
    ),
    "max_days_out_of_range": (
        "max_days",
        f"max_days must be between -{MAX_ABS_SHIFT_DAYS} and {MAX_ABS_SHIFT_DAYS} days.",
    ),
    "window_zero": (
        "max_days",
        "min_days and max_days cannot both be 0. Use a window with at least one other day.",
    ),
}


class DateShiftWindowError(PlanCompileError, ValueError):
    """`shift_window` refused a window. A `ValueError` too, as the bare `int()` failure it
    replaces was, so callers that catch that keep working."""


def order_window(low: int, high: int) -> tuple[int, int]:
    """The bounds low-first: a reversed window means the same window."""
    return (high, low) if low > high else (low, high)


def is_whole_days(value: Any) -> bool:
    """True for an exact `int`. `True`, `1.0`, `"1"` and an `int` subclass are not a number of
    days: a bound is the integer the config wrote, or it is refused."""
    return type(value) is int


def _resolve(cfg: Mapping[str, Any]) -> tuple[int, int] | str:
    """The window as `(low, high)`, or the problem word. Both public functions read this."""
    # An explicit null jitter_days reads as unset.
    if cfg.get("jitter_days") is not None:
        if "min_days" in cfg or "max_days" in cfg:
            return "jitter_days_with_bounds"
        jitter = cfg["jitter_days"]
        # `jitter_days` starts at 1.
        if not is_whole_days(jitter) or jitter < 1:
            return "jitter_days_invalid"
        if jitter > MAX_ABS_SHIFT_DAYS:
            return "jitter_days_out_of_range"
        return (-jitter, jitter)
    bounds: list[int] = []
    for key, default in (("min_days", DEFAULT_MIN_DAYS), ("max_days", DEFAULT_MAX_DAYS)):
        bound = cfg.get(key, default)
        if not is_whole_days(bound):
            return f"{key}_invalid"
        if abs(bound) > MAX_ABS_SHIFT_DAYS:
            return f"{key}_out_of_range"
        bounds.append(bound)
    low, high = order_window(bounds[0], bounds[1])
    # The window [0, 0] is refused: a date_shift window holds a day other than 0.
    if low == 0 and high == 0:
        return "window_zero"
    return (low, high)


def draw_size(low: Any, high: Any) -> Any:
    """How many shifts a draw over the ordered window `[low, high]` picks from: every day but 0.

    A masked date is never the real date, so a window that holds 0 has one shift less than it has
    days. Takes whole numbers or numpy integer arrays. A window of only 0 days has no shift to
    draw: `shift_window` refuses it.
    """
    return high - low + 1 - _holds_zero(low, high)


def offset_from_index(index: Any, low: Any, high: Any) -> Any:
    """The shift in days for a draw `index` in `[0, draw_size(low, high))`. It is never 0.

    The shifts are the days of the window in order, with 0 left out, so each has the same chance.
    With `draw_size` the one place that knows the rule: every draw of a date offset, in Python or
    through the compiled index kernel, goes through both. `bucket_perturb` calls them with the
    window its bucket leaves around the source day. Signed integers only (`index` is cast first
    when a kernel returns `uint64`).
    """
    offset = low + index
    return offset + (_holds_zero(low, high) & (offset >= 0))


def _holds_zero(low: Any, high: Any) -> Any:
    return (low <= 0) & (high >= 0)


def bounds_only(cfg: Mapping[str, Any]) -> dict[str, Any]:
    """The `min_days` and `max_days` a config sets, and nothing else: the window config of a
    strategy that has those two keys and no `jitter_days` (a `text_mask` date span)."""
    return {key: cfg[key] for key in WINDOW_BOUND_KEYS if key in cfg}


def shift_window_problem(cfg: Mapping[str, Any]) -> str | None:
    """A fixed problem word (a key of `WINDOW_PROBLEMS`) when the window is unusable, else None."""
    resolved = _resolve(cfg)
    return resolved if isinstance(resolved, str) else None


def shift_window(cfg: Mapping[str, Any]) -> tuple[int, int]:
    """The inclusive `(low, high)` day window of a date_shift config.

    `jitter_days: N` is `(-N, N)`. Otherwise `min_days` and `max_days` (defaults -365 and 365),
    swapped when reversed. A bad config raises the registered plan error instead of falling
    through to another key.
    """
    resolved = _resolve(cfg)
    if isinstance(resolved, str):
        key, message = WINDOW_PROBLEMS[resolved]
        raise DateShiftWindowError(
            code=reasons.plan.DATE_SHIFT_WINDOW_INVALID,
            path=f"provider_config.{key}",
            message=message,
        )
    return resolved


_COMMON_FORMATS = [
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%m-%d-%Y",
    "%d-%m-%Y",
    "%Y%m%d",
    "%m/%d/%y",
    "%d/%m/%y",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
]


def window_days_problem(cfg: Mapping[str, Any], *, own: str | None) -> str | None:
    """The day-bound rule of a `windowed_date` mask column, as a problem word or None.

    `"min_days"` or `"max_days"`: that bound is not an exact integer. `"min_days_size"` or
    `"max_days_size"`: it is more than `MAX_ABS_SHIFT_DAYS` from zero. `"self_anchor"`: the
    window is (0, 0) and `anchor` names `own`. A missing `max_days` keeps its own code.
    """
    low, high = cfg.get("min_days", 0), cfg.get("max_days")
    if high is None:
        return None
    if not is_whole_days(low):
        return "min_days"
    if not is_whole_days(high):
        return "max_days"
    if abs(low) > MAX_ABS_SHIFT_DAYS:
        return "min_days_size"
    if abs(high) > MAX_ABS_SHIFT_DAYS:
        return "max_days_size"
    # The anchor is read as text, as the anchor-reference check reads it.
    if own is not None and str(cfg.get("anchor")) == own and low == 0 and high == 0:
        return "self_anchor"
    return None


def refuse_window_days(
    cfg: Mapping[str, Any], *, own: str | None, table: str | None = None
) -> None:
    """Raise the refusal of `window_days_problem`, if there is one.

    With `table`, the position is the option's full position in the config (the plan check);
    without, it is relative to the strategy config (a reader called without compile).

    Raises:
        PlanCompileError: `plan.windowed_date_days_not_int`,
            `plan.windowed_date_window_out_of_range` or
            `plan.windowed_date_self_anchor_window_zero`.
    """
    problem = window_days_problem(cfg, own=own)
    if problem is None:
        return
    if table is None or own is None:
        at_min = config_position("provider_config", "min_days")
        at_max = config_position("provider_config", "max_days")
    else:
        column = (Name(table), Name(own))
        at_min = config_root_position(
            "tables", column[0], "columns", column[1], "provider_config", "min_days"
        )
        at_max = config_root_position(
            "tables", column[0], "columns", column[1], "provider_config", "max_days"
        )
    at = at_min if problem.startswith("min_days") else at_max
    if problem == "self_anchor":
        raise _self_anchor_window_zero(at)
    raise _days_too_large(at) if problem.endswith("_size") else _days_not_int(at)


def _days_not_int(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.WRONG_TYPE, expected=Expected.INTEGER)
    return refusal_error(reasons.plan.WINDOWED_DATE_DAYS_NOT_INT, refusal)


def _days_too_large(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.TOO_LARGE)
    return refusal_error(reasons.plan.WINDOWED_DATE_WINDOW_OUT_OF_RANGE, refusal)


def _self_anchor_window_zero(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.WINDOWED_DATE_SELF_ANCHOR_WINDOW_ZERO, refusal)


def shift_typed_days(*, partition: DatePartition, offsets: np.ndarray[Any, Any]) -> pa.Array:
    """The one arithmetic of a typed date: each computed row moves by its offset, in whole days.

    ``offsets`` holds one entry per row in ``partition.compute_rows``. The result has one value per
    partition row: the shifted day on a computed row that holds a date, the source day on a
    sentinel row, null on a null or a cell that is not a date. The partition already refused every
    date within the window's reach of year 1 or 9999, so the check below never fires on a correct
    partition. It fails closed and names no day, because the message reaches job logs.
    """
    rows = partition.compute_rows
    if len(offsets) != len(rows):  # pragma: no cover - callers build one offset per computed row
        raise AssertionError("date_shift got a different number of offsets than rows to compute.")
    days = partition.days.copy()
    moved = rows[partition.valid[rows]]
    days[moved] += offsets[partition.valid[rows]]
    if moved.size and (
        int(days[moved].min()) < CALENDAR_FIRST_DAY_NUMBER
        or int(days[moved].max()) > CALENDAR_LAST_DAY_NUMBER
    ):
        raise AssertionError("a shifted date left years 1 to 9999.")
    return pa.array(days.astype(np.int32), mask=~partition.valid, type=pa.int32()).cast(pa.date32())
