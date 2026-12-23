"""Restricted timestamp kernels: one declared format, no locale, no zone database, no inference.

Sources of the grammar: chrono's ``%.f`` (an optional fraction that carries its own dot) and
``%:z`` / ``%#z`` offset names (https://docs.rs/chrono/latest/chrono/format/strftime/index.html),
here narrower than chrono; RFC 3339 for the ``T`` layout, hours 00 to 23 and ``-00:00``
(https://www.rfc-editor.org/rfc/rfc3339.html); and PostgreSQL's output rule for an offset,
hours alone when the offset is whole hours
(https://www.postgresql.org/docs/current/datatype-datetime.html). As in ``_date``, a compiled
pattern checks the shape and only the calendar check is delegated to ``datetime``.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, NamedTuple

from decoy_engine import reasons
from decoy_engine.contracts.declared_casting import (
    timestamp_pattern,
    timestamp_width,
    timestamp_zoned,
)
from decoy_engine.declared_casting._types import CastOutcome, fail, succeed

_R = reasons.runtime
_HOURS = r"(?:[01]\d|2[0-3])"
_MINUTES = r"[0-5]\d"
_OFFSET = rf"(?P<sign>[+-])(?P<zh>{_HOURS})"
_GROUP = {
    "%Y": r"(?P<Y>\d{4})",
    "%m": r"(?P<m>\d{2})",
    "%d": r"(?P<d>\d{2})",
    "%H": r"(?P<H>\d{2})",
    "%M": r"(?P<M>\d{2})",
    "%S": r"(?P<S>\d{2})",
    "%.f": r"(?:\.(?P<f>\d{1,6}))?",
    "%z": rf"{_OFFSET}(?P<zm>{_MINUTES})",
    "%:z": rf"{_OFFSET}:(?P<zm>{_MINUTES})",
    "%#z": rf"{_OFFSET}(?::(?P<zm>{_MINUTES}))?",
}
_MINUTE = timedelta(minutes=1)


class _Layout(NamedTuple):
    parts: tuple[str, ...]
    pattern: re.Pattern[str]
    width: int
    zoned: bool


@lru_cache(maxsize=64)
def _layout(fmt: str) -> _Layout:
    parts = tuple(timestamp_pattern(fmt))
    pattern = re.compile("".join(_GROUP.get(p) or re.escape(p) for p in parts), re.ASCII)
    return _Layout(parts, pattern, timestamp_width(fmt), timestamp_zoned(fmt))


def _utc_in_range(local: datetime, offset: timedelta) -> bool:
    """Whether the UTC instant stays in years 1 to 9999; compares, so nothing can overflow."""
    zero = timedelta(0)
    return datetime.min + max(offset, zero) <= local <= datetime.max + min(offset, zero)


def parse_timestamp(spec: Any, raw: Any) -> CastOutcome:
    layout = _layout(spec.format)
    if not isinstance(raw, str) or len(raw) > layout.width:
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    m = layout.pattern.fullmatch(raw)
    if m is None:  # guard:timestamp_shape
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    got = m.groupdict()
    try:
        local = datetime(
            int(got["Y"]),
            int(got["m"]),
            int(got["d"]),
            int(got["H"]),
            int(got["M"]),
            int(got.get("S") or 0),
            int((got.get("f") or "").ljust(6, "0")),
        )
    except ValueError:
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    if not layout.zoned:
        return succeed(local)
    sign = got.get("sign")  # absent under a literal Z, which is UTC
    offset = timedelta(hours=int(got.get("zh") or 0), minutes=int(got.get("zm") or 0))
    if sign == "-" and not offset:  # guard:timestamp_zero_offset_sign
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    if "%#z" in layout.parts and got.get("zm") == "00":  # guard:timestamp_whole_hour_offset
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    if sign == "-":
        offset = -offset
    if not _utc_in_range(local, offset):  # guard:timestamp_utc_range
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    return succeed(local.replace(tzinfo=timezone(offset)))


def format_timestamp(spec: Any, value: Any) -> CastOutcome:
    """Write the shortest fraction, and refuse a value the format cannot hold without loss."""
    if type(value) is not datetime:
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    layout = _layout(spec.format)
    parts = layout.parts
    offset = value.utcoffset()
    local = value.replace(tzinfo=None)
    if (
        (offset is not None) != layout.zoned
        or (value.second and "%S" not in parts)
        or (value.microsecond and "%.f" not in parts)
    ):
        return fail(_R.DECLARED_TIMESTAMP_INVALID)
    fields = {
        "%Y": f"{value.year:04d}",
        "%m": f"{value.month:02d}",
        "%d": f"{value.day:02d}",
        "%H": f"{value.hour:02d}",
        "%M": f"{value.minute:02d}",
        "%S": f"{value.second:02d}",
        "%.f": f".{value.microsecond:06d}".rstrip("0") if value.microsecond else "",
    }
    if offset is not None:
        if offset % _MINUTE or ("Z" in parts and offset) or not _utc_in_range(local, offset):
            return fail(_R.DECLARED_TIMESTAMP_INVALID)
        sign = "-" if offset < timedelta(0) else "+"
        hours, minutes = divmod(abs(offset) // _MINUTE, 60)
        fields["%z"] = f"{sign}{hours:02d}{minutes:02d}"
        fields["%:z"] = f"{sign}{hours:02d}:{minutes:02d}"
        fields["%#z"] = f"{sign}{hours:02d}" + (f":{minutes:02d}" if minutes else "")
    return succeed("".join(fields.get(p, p) for p in parts))
