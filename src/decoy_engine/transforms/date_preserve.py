"""Date range and sentinel declarations for the date operators (D1c, DATE-RANGE-SENTINEL).

``provider_config["preserve_values"]`` lists exact ISO date literals (``YYYY-MM-DD``) that
``bucket_perturb`` and ``date_shift`` emit unchanged. A dataset marks rows with fixed sentinel
dates ("never expires" ``9999-12-31``, "unknown" ``2099-01-01``) and downstream logic tests
``date = <sentinel>``, so perturbing one breaks the check.

Each column of these two strategies has one ``DateDomain``: its declared sentinels plus the range
of calendar days the strategy can compute for the column's shape (pandas ``datetime64[ns]`` for
text and zoned timestamps, Python dates for a typed ``date``), less the reach of the resolved
window or bucket. ``DateDomain.partition`` splits a batch into sentinel rows and rows to compute
and refuses any other date outside the range with ``DateRangeError``. The result, a
``DatePartition``, is the only input a compute primitive accepts, so no route can compute a row
the domain has not seen. The range is stated here once and read by every route; the native
kernels and the out-of-core route never restate it.

The carve-out is physical exclusion, not a post-hoc restore. Preserved rows are removed from the
batch before the operator parses, derives, shifts or formats anything, then their rendered
strings are scattered back. A restore after the fact is not enough: the oracle formats the whole
column at once, so a boundary sentinel still reaches pandas date arithmetic and crashes it.

Matching is date-granular and parses each batch once:

- pandas is the authority wherever it parses (the operators' own ``pd.to_datetime``), so a row is
  never matched differently from how it would otherwise be masked;
- a cell pandas turns into NaT gets one calendar parse under the same format. That covers a
  date-only date outside the pandas range (``9999-12-31`` is the one that matters) and nothing
  else, because the operators already pass a NaT cell through;
- a typed source (datetime64, ``datetime.date``) is compared by its calendar date.

The format domain of a sentinel declaration is restricted for the same reason. ``%f`` and ``%Z``
cannot describe a date-only sentinel and pandas and ``strptime`` disagree on them, and
``ISO8601`` / ``mixed`` are pandas-only format names with no ``strftime`` meaning. A rendering
format is also required, so a preserved typed row has a defined string form: the output column
stays one homogeneous string column and never holds a raw date object. The one exception is a
column the plan proves is natively typed (a date or a zoned timestamp): it needs no format, and a
sentinel row keeps its source value so the output keeps the source type.

Messages carry the column's shape and an entry index, never a literal or a cell value.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine._error_base import DecoyError
from decoy_engine.contracts.calendar_range import (
    CALENDAR_FIRST_DAY,
    CALENDAR_LAST_DAY,
    NS_FIRST_DAY,
    NS_LAST_DAY,
)
from decoy_engine.contracts.column_shape import TYPED_DATE_SHAPES, ColumnShape
from decoy_engine.transforms._date_days import (
    _calendar_date,
    _calendar_parse,
    _day_number,
    _is_typed_date,
    _local_days,
    _typed_days,
)

PRESERVE_KEY = "preserve_values"

# YYYY-MM-DD only. Python 3.11 widened `date.fromisoformat` to basic and week forms, so the
# pattern keeps the accepted grammar identical on every supported interpreter.
_LITERAL = re.compile(r"\d{4}-\d{2}-\d{2}")

# `%f` and `%Z`: pandas and `strptime` disagree on them and neither describes a date-only
# sentinel. `ISO8601` and `mixed` are pandas-only `format=` values.
_UNSUPPORTED_DIRECTIVES = frozenset("fZ")
_PANDAS_ONLY_FORMATS = frozenset({"ISO8601", "mixed"})


def _directives(date_format: str) -> Iterator[str]:
    """The strftime directive letters of ``date_format``, with ``%%`` consumed as a literal."""
    i = 0
    while i < len(date_format) - 1:
        if date_format[i] == "%":
            if date_format[i + 1] != "%":
                yield date_format[i + 1]
            i += 2
            continue
        i += 1


def _is_set(raw: Any) -> bool:
    """Whether ``preserve_values`` is configured: absent, None and an empty list are all unset."""
    if raw is None:
        return False
    if isinstance(raw, (list, tuple)):
        return len(raw) > 0
    return True


def has_preserve_values(cfg: Mapping[str, Any]) -> bool:
    """Whether the config opts into ``preserve_values`` (absent, None and ``[]`` do not)."""
    return _is_set(cfg.get(PRESERVE_KEY))


def preserve_config_problem(cfg: Mapping[str, Any], shape: ColumnShape | None = None) -> str | None:
    """Why the ``preserve_values`` config is invalid, or None when it is unset or valid.

    Checked in one place for the plan-compile checks, the handler preflights, the oracle and the
    native admission, so every route rejects the same configs with the same reason. ``shape`` is
    the column's resolved shape when the caller has it: a ``date_format`` is then not needed
    on a typed column, and a missing one is deferred on a not-yet-known column.
    """
    raw = cfg.get(PRESERVE_KEY)
    if not _is_set(raw):
        return None
    if not isinstance(raw, (list, tuple)):
        return f"{PRESERVE_KEY} must be a list of ISO dates (YYYY-MM-DD), got {type(raw).__name__}."
    for position, entry in enumerate(raw):
        if (
            not isinstance(entry, str)
            or _LITERAL.fullmatch(entry) is None
            or _parse_literal(entry) is None
        ):
            return (
                f"{PRESERVE_KEY} entry {position} is not a valid ISO date (YYYY-MM-DD). "
                "Write each sentinel as a real calendar date such as 9999-12-31."
            )
    date_format = cfg.get("date_format")
    if date_format is not None and not isinstance(date_format, str):
        return f"date_format must be text, got {type(date_format).__name__}."
    # A native date needs no rendering format: its sentinels keep their source values. An
    # `unknown` column may still be one, so a missing format waits for the required-settings check.
    if shape in TYPED_DATE_SHAPES or (shape is ColumnShape.UNKNOWN and date_format is None):
        return None
    if not isinstance(date_format, str) or date_format == "":
        return (
            f"{PRESERVE_KEY} requires an explicit date_format, so a preserved row has a "
            "defined text form. Add a date_format such as %Y-%m-%d."
        )
    if date_format in _PANDAS_ONLY_FORMATS:
        return (
            f"{PRESERVE_KEY} cannot be combined with date_format {date_format!r}, which has no "
            "strftime meaning. Use a concrete pattern such as %Y-%m-%d."
        )
    unsupported = sorted(set(_directives(date_format)) & _UNSUPPORTED_DIRECTIVES)
    if unsupported:
        return (
            f"{PRESERVE_KEY} cannot be combined with the date_format directive "
            f"'%{unsupported[0]}': it does not describe a date-only sentinel and pandas and "
            "Python parse it differently. Use a date-only pattern such as %Y-%m-%d."
        )
    return None


def _parse_literal(entry: str) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(entry)
    except ValueError:
        return None


def _parsed_hits(parsed: pd.Series, dates: frozenset[datetime.date]) -> np.ndarray[Any, Any]:
    """Which parsed cells fall on a preserved calendar date (NaT never does)."""
    if pd.api.types.is_datetime64_any_dtype(parsed.dtype):
        calendar: Any = parsed.dt.date
    else:  # mixed UTC offsets leave an object column of datetimes
        calendar = parsed.map(lambda v: None if v is pd.NaT or pd.isna(v) else v.date())
    return np.fromiter((d in dates for d in calendar), dtype=bool, count=len(parsed))


# ---- the range table (one place) ---------------------------------------------------------------

_DATE_SHIFT = "date_shift"
_BUCKET_PERTURB = "bucket_perturb"
STRATEGIES = frozenset({_DATE_SHIFT, _BUCKET_PERTURB})

# The widest span a bucket reaches from a date, in days, plus the day `normalize()` can drop. A
# date within this distance of a domain edge can step outside it during the bucket arithmetic.
_BUCKET_REACH_DAYS = {"week": 7 + 1, "month": 31 + 1, "quarter": 92 + 1}

_ONE_DAY = datetime.timedelta(days=1)
# Whole days a strategy can read, by what the column holds. Text and zoned timestamps go through
# pandas `datetime64[ns]`; a zoned timestamp loses one more day on each side because its local
# wall clock can sit a zone offset beyond the instant. A typed `date` is a Python date.
_BASE_RANGE = {
    "text": (NS_FIRST_DAY, NS_LAST_DAY),
    "timestamp_tz": (NS_FIRST_DAY + _ONE_DAY, NS_LAST_DAY - _ONE_DAY),
    "date": (CALENDAR_FIRST_DAY, CALENDAR_LAST_DAY),
}


def _kind(shape: ColumnShape | None) -> str:
    if shape is ColumnShape.DATE:
        return "date"
    return "timestamp_tz" if shape is ColumnShape.TIMESTAMP_TZ else "text"


def _reach(strategy: str, window: tuple[int, int] | None, bucket: str | None) -> tuple[int, int]:
    """Days the strategy's arithmetic can move a date down and up."""
    if strategy == _DATE_SHIFT and window is not None:
        return max(0, -window[0]), max(0, window[1])
    if bucket is not None:
        reach = _BUCKET_REACH_DAYS[bucket]
        return reach, reach
    raise ValueError(f"{strategy}: the resolved window or bucket is missing.")


class DateRangeError(DecoyError):
    """A date the strategy cannot compute, in a column that does not declare it as a sentinel.

    The message names the strategy, column and table and counts the refusing cells in the batch.
    It never holds a cell value or a row position, and it is raised outside any ``except`` block,
    so ``__cause__`` and ``__context__`` stay empty.
    """

    code: reasons.ReasonCode = reasons.runtime.DATE_OUTSIDE_STRATEGY_RANGE

    def __init__(self, *, table: str = "", column: str = "", strategy: str = "", count: int = 0):
        self.table = table
        self.column = column
        self.strategy = strategy
        self.count = count
        where = f" of table {table!r}" if table else ""
        self.message = (
            f"{strategy} column {column!r}{where}: {count} date(s) lie outside the range the "
            "strategy can compute. Declare each one in preserve_values, or remove the column "
            "from the strategy."
        )
        super().__init__(f"[{self.code}] {self.message}")


@dataclass(frozen=True)
class DateDomain:
    """What one column of ``date_shift`` or ``bucket_perturb`` can compute, and what it declares.

    ``sentinels`` are the ``preserve_values`` dates (a ``datetime.date`` each, never a numpy
    type). ``low`` and ``high`` are the first and last calendar day the strategy accepts: the
    domain of the column's shape, less the reach of the resolved ``window`` (date_shift) or
    ``bucket`` (bucket_perturb). The same config gives the same range on every route, backend
    and key. ``date_format`` parses and renders text; it is None for a native date.
    """

    strategy: str
    shape: ColumnShape | None
    sentinels: frozenset[datetime.date]
    date_format: str | None
    low: datetime.date
    high: datetime.date
    window: tuple[int, int] | None = None
    bucket: str | None = None

    @property
    def kind(self) -> str:
        return _kind(self.shape)

    @property
    def reach(self) -> tuple[int, int]:
        """Days the arithmetic can move a date down and up (the part of the domain given up)."""
        return _reach(self.strategy, self.window, self.bucket)

    def partition(
        self,
        values: pd.Series,
        *,
        table: str = "",
        column: str = "",
        arrow: Any = None,
    ) -> DatePartition:
        """Split ``values`` into sentinel rows and rows to compute, or refuse the batch.

        A cell on a declared sentinel date is matched first and never range-checked. Any other
        non-null cell outside ``low`` to ``high`` refuses the whole batch with ``DateRangeError``
        before a row is computed. A null, or a text cell that is not a date at all, passes (the
        strategy reports it as it always has). ``arrow`` is the same cells as an Arrow array when
        the caller holds one, for the native kernels.
        """
        source = values.astype(object) if pd.api.types.is_extension_array_dtype(values) else values
        parsed: pd.Series | None
        if self.kind == "date":
            parsed = None
            days, valid = _typed_days(source)
        else:
            parsed = pd.to_datetime(source, format=self.date_format, errors="coerce")
            days, valid = _local_days(parsed)
            self._read_far_text(source, days, valid)
        sentinels = valid & np.isin(days, self._sentinel_days)
        outside = (
            valid & ~sentinels & ((days < _day_number(self.low)) | (days > _day_number(self.high)))
        )
        refused = int(outside.sum())
        if refused:
            raise DateRangeError(table=table, column=column, strategy=self.strategy, count=refused)
        return DatePartition(
            _PARTITION_TOKEN,
            domain=self,
            source=source,
            parsed=parsed,
            days=days,
            valid=valid,
            sentinels=sentinels,
            table=table,
            column=column,
            arrow=arrow,
        )

    @property
    def _sentinel_days(self) -> np.ndarray[Any, Any]:
        return np.array(sorted(_day_number(d) for d in self.sentinels), dtype=np.int64)

    def _read_far_text(
        self, source: pd.Series, days: np.ndarray[Any, Any], valid: np.ndarray[Any, Any]
    ) -> None:
        """Fill in the day of each cell pandas could not hold but the calendar can.

        Those are the far dates (9999-12-31): a text cell read with Python's year range, and a
        ``datetime.date`` object that the format-driven parse turned into NaT. A text cell that
        fails here too stays invalid, so the strategy reports it as the format error it is. An
        in-range token pandas failed on reads as in range and keeps its old handling.
        """
        cells = source.to_numpy(dtype=object)
        found: dict[str, datetime.date | None] = {}
        for i in np.flatnonzero(~valid):
            cell = cells[i]
            if isinstance(cell, str):
                if self.date_format is None:
                    continue
                if cell not in found:
                    found[cell] = _calendar_parse(cell, self.date_format)
                calendar = found[cell]
            elif _is_typed_date(cell):
                calendar = _calendar_date(cell)
            else:
                continue
            if calendar is not None:
                days[i] = _day_number(calendar)
                valid[i] = True

    def mask(self, series: pd.Series) -> np.ndarray[Any, Any]:
        """True where a row is a sentinel, in one matching pass over ``series``.

        Matching only: no range check. A caller that needs the range proof calls ``partition``.
        """
        n = len(series)
        hits = np.zeros(n, dtype=bool)
        if n == 0:
            return hits
        if pd.api.types.is_datetime64_any_dtype(series.dtype):
            return _parsed_hits(series, self.sentinels)
        values = series.astype(object) if pd.api.types.is_extension_array_dtype(series) else series
        cells = values.to_numpy(dtype=object)
        is_text = np.fromiter((isinstance(v, str) for v in cells), dtype=bool, count=n)
        if is_text.any():
            hits[is_text] = self._text_hits(values[is_text])
        is_typed = np.fromiter((_is_typed_date(v) for v in cells), dtype=bool, count=n)
        for i in np.flatnonzero(is_typed):
            hits[i] = _calendar_date(cells[i]) in self.sentinels
        return hits

    def _text_hits(self, text: pd.Series) -> np.ndarray[Any, Any]:
        if self.date_format is None:  # a natively typed column holds no text
            return np.zeros(len(text), dtype=bool)
        parsed = pd.to_datetime(text, format=self.date_format, errors="coerce")
        hits = _parsed_hits(parsed, self.sentinels)
        # pandas could not represent the cell. Retry only those under the same format with
        # Python's wider year range; each distinct text is parsed once.
        failed = parsed.isna().to_numpy()
        if failed.any():
            matching = {
                s for s in pd.unique(text[failed]) if self._strptime_date(s) in self.sentinels
            }
            if matching:
                hits |= failed & text.isin(matching).to_numpy()
        return hits

    def _strptime_date(self, text: str) -> datetime.date | None:
        if self.date_format is None:
            return None
        try:
            return datetime.datetime.strptime(text, self.date_format).date()
        except (ValueError, OverflowError):
            return None

    def render(self, series: pd.Series, preserved: np.ndarray[Any, Any]) -> list[Any]:
        """The output of each preserved row.

        A string source is emitted byte for byte. A typed source is rendered from its calendar
        date with ``date_format`` so the output column stays homogeneous text. With no
        ``date_format`` (a natively typed column) the source value is kept as it is.
        """
        out: list[Any] = []
        for value in series.iloc[np.flatnonzero(preserved)]:
            if isinstance(value, str) or self.date_format is None:
                out.append(value)
            else:
                out.append(self._format_date(_calendar_date(value), self.date_format))
        return out

    @staticmethod
    def _format_date(value: datetime.date, date_format: str) -> str:
        return value.strftime(date_format)


_PARTITION_TOKEN = object()


class DatePartition:
    """The proof that a batch was checked against its ``DateDomain``, bound to that batch.

    It carries the cells it cleared: the ``source`` series, the ``parsed`` series (None for a
    native date), the ``sentinels`` mask and ``compute_rows``, the positions of every row that is
    not a sentinel. A compute primitive reads its values from here only, so it cannot run on a row
    the domain has not seen. Only ``DateDomain.partition`` builds one (the constructor checks a
    module-private token), and it is immutable and cannot be copied, replaced or pickled.
    """

    __slots__ = (
        "arrow",
        "column",
        "compute_rows",
        "days",
        "domain",
        "parsed",
        "sentinel_count",
        "sentinels",
        "source",
        "table",
        "valid",
    )

    domain: DateDomain
    source: pd.Series
    parsed: pd.Series | None
    days: np.ndarray[Any, Any]
    valid: np.ndarray[Any, Any]
    sentinels: np.ndarray[Any, Any]
    compute_rows: np.ndarray[Any, Any]
    sentinel_count: int
    table: str
    column: str
    arrow: Any

    def __init__(self, token: object, **fields: Any) -> None:
        if token is not _PARTITION_TOKEN:
            raise TypeError("a DatePartition is built by DateDomain.partition only")
        for name, value in fields.items():
            object.__setattr__(self, name, value)
        object.__setattr__(self, "compute_rows", np.flatnonzero(~fields["sentinels"]))
        object.__setattr__(self, "sentinel_count", int(fields["sentinels"].sum()))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("a DatePartition is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a DatePartition is immutable")

    def __replace__(self, **_changes: Any) -> DatePartition:
        raise TypeError("a DatePartition cannot be replaced")

    def __copy__(self) -> DatePartition:
        raise TypeError("a DatePartition cannot be copied")

    def __deepcopy__(self, _memo: Any) -> DatePartition:
        raise TypeError("a DatePartition cannot be copied")

    def __reduce__(self) -> Any:
        raise TypeError("a DatePartition cannot be pickled")

    def __reduce_ex__(self, _protocol: Any) -> Any:
        raise TypeError("a DatePartition cannot be pickled")

    @property
    def rows(self) -> int:
        return len(self.source)

    def rest_source(self) -> pd.Series:
        """The cells to compute, in order."""
        return self.source.iloc[self.compute_rows]

    def rest_parsed(self) -> pd.Series:
        """The parsed cells to compute (a text or zoned column only)."""
        if self.parsed is None:  # pragma: no cover - a native date has no parse step
            raise AssertionError("a native date partition holds no parsed series")
        return self.parsed.iloc[self.compute_rows]

    def render_sentinels(self) -> list[Any]:
        """The output of each sentinel row, in order."""
        return self.domain.render(self.source, self.sentinels)

    def check_companion(self, companion: pd.Series) -> None:
        """Fail if ``companion`` is not row for row the series this partition was built from."""
        if len(companion) != len(self.source) or not companion.index.equals(self.source.index):
            raise AssertionError("a companion series does not line up with its date partition")


def date_domain_from_config(
    cfg: Mapping[str, Any],
    *,
    strategy: str,
    shape: ColumnShape | None = None,
    text_output: bool = False,
) -> DateDomain:
    """The column's ``DateDomain``, with or without ``preserve_values``.

    ``shape`` is the column's plan-proven native shape, if any: a date or a zoned timestamp keeps
    its source values and needs no ``date_format``. ``text_output`` is a typed date whose output
    is text (the out-of-core route), so its sentinels are written with the format.

    Raises:
        ValueError: the config is invalid (see ``preserve_config_problem``), the strategy is not
            a date strategy, or the bucket is unknown.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"{strategy} has no date domain.")
    problem = preserve_config_problem(cfg, shape)
    if problem is not None:
        raise ValueError(problem)
    window: tuple[int, int] | None = None
    bucket: str | None = None
    if strategy == _DATE_SHIFT:
        # A function-level import: `plan` imports this module, and `date_shift` imports `plan`.
        from decoy_engine.transforms.date_shift import shift_window

        window = shift_window(cfg)
    else:
        bucket = str(cfg.get("bucket", "month"))
        if bucket not in _BUCKET_REACH_DAYS:
            raise ValueError("bucket_perturb: the bucket is not one of week, month or quarter.")
    base_low, base_high = _BASE_RANGE[_kind(shape)]
    down, up = _reach(strategy, window, bucket)
    low, high = base_low + datetime.timedelta(days=down), base_high - datetime.timedelta(days=up)
    if low > high:
        raise ValueError(f"{strategy}: the shift window or bucket leaves no date it can compute.")
    raw = cfg.get("date_format")
    typed = shape in TYPED_DATE_SHAPES and not text_output
    blank = not isinstance(raw, str) or not raw.strip()
    date_format = None if typed or blank else str(raw)
    dates = frozenset(
        d for d in (_parse_literal(e) for e in cfg.get(PRESERVE_KEY) or ()) if d is not None
    )
    return DateDomain(strategy, shape, dates, date_format, low, high, window, bucket)


__all__ = [
    "PRESERVE_KEY",
    "STRATEGIES",
    "DateDomain",
    "DatePartition",
    "DateRangeError",
    "date_domain_from_config",
    "has_preserve_values",
    "preserve_config_problem",
]
