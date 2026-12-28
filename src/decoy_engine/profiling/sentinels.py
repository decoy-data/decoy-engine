"""Sentinel value detection for Pre-scan.

A "sentinel" is a value that parsed structurally (so it doesn't show up as
invalid in the basic profiler) but is suspicious in context. Examples:

    - `0001-01-01` in a `start_date` column - valid date, won't load into
      Postgres `date` type, almost certainly a placeholder for "unknown".
    - `9999-12-31` - common "end of time" placeholder.
    - `-1` in a foreign-key column - legacy "no parent" sentinel.
    - `999999999` in a SSN-shaped column - bogus filler.
    - `"N/A"`, `"NULL"`, `"TBD"`, `"UNKNOWN"` strings.

These are surfaced as `SentinelFlag`s on FieldStats so FORECAST can warn
the user and suggest fixes ("replace with NULL, drop row, etc.").

MVP scope: the obvious ones, no statistical outlier detection yet (that's
midrange - z-score, IQR, distribution-based).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.contracts.calendar_dates import parse_source_dates
from decoy_engine.detection.detectors import PreparedValues, _series_str
from decoy_engine.profiling._value_redaction import _conforms
from decoy_engine.profiling.types import SentinelFlag

# ── known sentinel values ─────────────────────────────────────────────────────

# Date sentinels - parse to a real date but are placeholder-y.
_DATE_SENTINELS: dict[date, str] = {
    date(1, 1, 1): "year-0001 placeholder, won't load into Postgres date type",
    date(1900, 1, 1): "1900-01-01 - common 'unknown date' placeholder",
    date(
        1899, 12, 31
    ): "1899-12-31 - Excel date origin, often appears from corrupted serializations",
    date(1970, 1, 1): "1970-01-01 - Unix epoch, often a default for missing timestamps",
    date(9999, 12, 31): "9999-12-31 - common 'end of time' placeholder",
}

# Numeric sentinels - keyed by exact value.
_NUMERIC_SENTINELS: dict[float, str] = {
    -1.0: "-1 - common 'unknown / no parent' sentinel",
    -999.0: "-999 - common missing-value sentinel",
    999999999.0: "999999999 - common SSN/ID filler",
    -2147483648.0: "INT_MIN - likely overflow or 'no value' placeholder",
}

# String sentinels - case-insensitive exact match after stripping whitespace.
_STRING_SENTINELS: set[str] = {
    "n/a",
    "na",
    "null",
    "none",
    "nil",
    "tbd",
    "tba",
    "todo",
    "unknown",
    "unk",
    "missing",
    "no data",
    "n.a.",
    "?",
    "-",
    "--",
    "...",
    "x",
    "xxx",
    "xxxx",
    "xxxxx",
}


# The two notes of a `date_out_of_range` flag; its `value` is `f"{count} value(s)"`.
_DOB_RANGE_NOTE = "DOB values outside 1880-today"
_DATE_RANGE_NOTE = "date values outside 1900-2100"


def _numeric_text(f: float) -> str:
    """The text a numeric sentinel's `value` holds for the table key `f`."""
    return str(int(f)) if f.is_integer() else str(f)


def _string_note(normalized: str) -> str:
    """The note of a string sentinel; `normalized` is the table member."""
    return f"placeholder string {normalized!r} - probably means missing data"


def is_table_sentinel(kind: Any, value: Any, note: Any, count: Any) -> bool:
    """True when a sentinel flag's `value` and `note` are the fixed table text for its `kind`.

    The scanners write table text and counts only, never the raw cell, so a flag that matches
    its table cannot hold a cell. A date out-of-range `value` must also equal what the flag's own
    `count` produces. Anything else (a loaded or hand-edited flag) does not match.
    """
    if not (isinstance(kind, str) and isinstance(value, str) and isinstance(note, str)):
        return False
    if kind == "date_sentinel":
        return any(value == d.isoformat() and note == n for d, n in _DATE_SENTINELS.items())
    if kind == "numeric_sentinel":
        return any(value == _numeric_text(f) and note == n for f, n in _NUMERIC_SENTINELS.items())
    if kind == "string_sentinel":
        return value in _STRING_SENTINELS and note == _string_note(value)
    if kind == "date_out_of_range":
        return (
            _conforms(count, int)
            and count >= 1
            and value == f"{count} value(s)"
            and note in (_DOB_RANGE_NOTE, _DATE_RANGE_NOTE)
        )
    return False


# ── thresholds for "out of plausible range" date detection ────────────────────

# DOB columns: age 0-120 expected, so birth year between (today.year - 120)
# and today.year. We use 1880 as a permissive lower bound and "today" as upper.
_REASONABLE_DOB_LOWER = date(1880, 1, 1)


# ── helpers ───────────────────────────────────────────────────────────────────

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?\Z")


def _to_date(v: Any) -> date | None:
    """Best-effort coercion to a `date`, returning None if it doesn't fit.

    Handles dates outside pandas' Timestamp range (1677-09-21 .. 2262-04-11)
    via a stdlib regex+`date()` fallback. This is critical for sentinel
    detection - `0001-01-01` and `9999-12-31` are exactly the values we
    want to flag, and they're outside pandas' supported range.
    """
    # A Timestamp is a datetime, so this precedes the datetime branch: `.date()` stops at year 9999.
    if isinstance(v, pd.Timestamp) and not 1 <= v.year <= 9999:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if pd.isna(v):
        return None
    s = str(v).strip()
    # Try stdlib ISO parse first (handles full date range).
    m = _ISO_DATE_RE.match(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # Fall back to pandas (handles US/EU formats, datetimes with timezones, etc.).
    try:
        ts = parse_source_dates(s)
        if pd.isna(ts) or not 1 <= ts.year <= 9999:
            return None
        return ts.to_pydatetime().date()
    except Exception:
        return None


# ── public detector ───────────────────────────────────────────────────────────


def detect_sentinels(series: pd.Series, col_name: str) -> list[SentinelFlag]:
    """Return a list of SentinelFlags found in this column. Empty list if clean."""
    flags: list[SentinelFlag] = []
    non_null = series.dropna()
    if len(non_null) == 0:
        return flags

    # Datetime-typed columns: check for known date sentinels + DOB-range sanity.
    if pd.api.types.is_datetime64_any_dtype(series):
        flags.extend(_scan_dates(non_null, col_name))
    # Numeric columns: known numeric sentinels.
    elif pd.api.types.is_numeric_dtype(series):
        flags.extend(_scan_numerics(non_null))
    # Object / string columns: string sentinels, plus stdlib date-coerce for
    # date-hinted columns (NOT pandas-coerce - pandas Timestamps reject the
    # 0001-01-01 / 9999-12-31 sentinels we care most about).
    else:
        flags.extend(_scan_strings(_series_str(series)))
        if any(
            hint in (col_name or "").lower()
            for hint in ("date", "dob", "birth", "start", "end", "due")
        ):
            flags.extend(_scan_dates(non_null, col_name))

    return flags


def _distinct_with_counts(values: pd.Series) -> list[tuple[Any, int]]:
    """Distinct values in first-appearance order with their cell counts.

    The scanners below are pure functions of the value, so judging each distinct
    value once and adding its count equals judging every cell, and keeps the
    flag order (first appearance) the same.
    """
    try:
        codes, uniques = pd.factorize(values)
    except TypeError:
        # Unhashable cells (dict / list from JSON-typed sources): judge each cell.
        return [(v, 1) for v in values]
    counts = np.bincount(codes, minlength=len(uniques))
    return list(zip(uniques.tolist(), counts.tolist(), strict=True))


# ── scanners (private) ────────────────────────────────────────────────────────


def _scan_dates(non_null: pd.Series, col_name: str) -> list[SentinelFlag]:
    flags: list[SentinelFlag] = []
    out_of_range_count = 0
    today = date.today()
    is_dob_column = any(h in (col_name or "").lower() for h in ("dob", "birth"))

    counter: Counter[date] = Counter()
    for v, n in _distinct_with_counts(non_null):
        d = _to_date(v)
        if d is None:
            continue
        # Known sentinel exact match.
        if d in _DATE_SENTINELS:
            counter[d] += n
            continue
        # Out-of-range date checks.
        if is_dob_column:
            if d > today or d < _REASONABLE_DOB_LOWER:
                out_of_range_count += n
        elif d.year < 1900 or d.year > 2100:
            out_of_range_count += n

    for d, count in counter.items():
        flags.append(
            SentinelFlag(
                kind="date_sentinel",
                value=d.isoformat(),
                count=count,
                note=_DATE_SENTINELS[d],
            )
        )

    if out_of_range_count > 0:
        flags.append(
            SentinelFlag(
                kind="date_out_of_range",
                value=f"{out_of_range_count} value(s)",
                count=out_of_range_count,
                note=_DOB_RANGE_NOTE if is_dob_column else _DATE_RANGE_NOTE,
            )
        )

    return flags


def _scan_numerics(non_null: pd.Series) -> list[SentinelFlag]:
    flags: list[SentinelFlag] = []
    counter: Counter[float] = Counter()
    for v, n in _distinct_with_counts(non_null):
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f in _NUMERIC_SENTINELS:
            counter[f] += n
    for f, count in counter.items():
        flags.append(
            SentinelFlag(
                kind="numeric_sentinel",
                value=_numeric_text(f),
                count=count,
                note=_NUMERIC_SENTINELS[f],
            )
        )
    return flags


def _scan_strings(values: PreparedValues) -> list[SentinelFlag]:
    flags: list[SentinelFlag] = []
    counter: Counter[str] = Counter()
    # `uniques` is already stripped, so strip-then-lower gives the same key.
    for v, n in zip(values.uniques.tolist(), values.counts.tolist(), strict=True):
        normalized = v.lower()
        if normalized in _STRING_SENTINELS:
            counter[normalized] += n
    for normalized, count in counter.items():
        flags.append(
            SentinelFlag(
                kind="string_sentinel",
                value=normalized,
                count=count,
                note=_string_note(normalized),
            )
        )
    return flags
