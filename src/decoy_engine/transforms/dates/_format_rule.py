"""The one rule for a `date_format` that must parse a date and write a changed date back.

date_shift and bucket_perturb parse each value with `date_format` and write the new date back with
the same format. The rule has four parts, and the plan checks and the handlers share all of
them, so a config compile accepts is a config the handlers accept.

1. The format is strftime text with a date directive. A format with none (`ISO8601`, `mixed`,
   `foo`, `%H:%M:%S`) makes `strftime` return its own text.
2. The week directives stand in a form the parser accepts. The parser
   (`pandas.to_datetime(format=...)`, the same directive rules as `datetime.strptime`) refuses
   `%U` or `%W` without a year and a weekday, and `%G` or `%V` outside the ISO form, for every
   value. Source pattern: the Python `datetime` documentation, "strftime() and strptime()
   Behavior", notes on `%G`, `%V`, `%U` and `%W`
   (https://docs.python.org/3/library/datetime.html#technical-detail).
3. Each field is stated once, and the day by one route. The parser keeps one of two statements of
   a field and drops the other without an error (the second year sets the century), and reads
   `%j` or a week number with a weekday over a month and day beside it. The same directive twice
   is a parser error. `%x`, `%c` and `%X` count as the fields they write under the C locale; the
   other composite codes are unsupported directives. `%p` states no field. Source pattern:
   CPython `_strptime`, which `pandas.to_datetime(format=...)` follows.
4. The format is fine enough for the operator. date_shift moves a date by days, so the format
   writes a full date: a year and a day of that year. bucket_perturb draws a date inside a bucket,
   so a week or month bucket needs a format that writes a day and a quarter bucket one that
   writes a month or a day.
"""

from __future__ import annotations

from typing import Any

# The pandas-only `format=` names. They have no strftime meaning, so a sentinel cannot be
# rendered with them either (`preserve_values` refuses them by this set).
PANDAS_ONLY_FORMATS = frozenset({"ISO8601", "mixed"})

# strftime directives by what they write back. These operators change the calendar date, so only
# DATE directives let a date survive the round trip; the TIME/other ones are legal but write
# midnight, zero or nothing. Anything else is unknown. `%C %h %e %D %F` are absent on purpose:
# pandas cannot parse them.
_DATE_DIRECTIVES = frozenset("YyGmbBdjUWVaAuwxc")
_OTHER_DIRECTIVES = frozenset("HIMSpfzZX")
_FORMAT_ADVICE = "Use a concrete pattern such as %Y-%m-%d."

_YEAR = frozenset("Yy")
_MONTH = frozenset("mbB")
_WEEKDAY = frozenset("aAwu")
# `%U` and `%W` are read with one of these weekdays only; the parser does not pair them with `%u`.
_WEEK_NUMBER_WEEKDAY = frozenset("aAw")
_WHOLE_DATE = frozenset("xc")

# The field each directive states, and what a composite directive writes under the C locale.
_FIELDS = {
    **dict.fromkeys("YyG", "year"),
    **dict.fromkeys("mbB", "month"),
    "d": "day of the month",
    "j": "day of the year",
    **dict.fromkeys("UWV", "week"),
    **dict.fromkeys("aAwu", "weekday"),
    **dict.fromkeys("HI", "hour"),
    "M": "minute",
    "S": "second",
    "f": "fraction of a second",
    **dict.fromkeys("zZ", "time zone"),
}
_COMPOSITES = {"x": "mdy", "c": "abdHMSY", "X": "HMS"}
# Each set is one way to say which day of the year it is.
_DAY_ROUTES = (
    frozenset({"day of the year"}),
    frozenset({"week"}),
    frozenset({"month", "day of the month"}),
)


def date_format_problem(date_format: Any, *, bucket: str | None) -> str | None:
    """Why ``date_format`` cannot write a changed date back, or None if it can.

    ``bucket`` is the bucket_perturb bucket, or None for date_shift, which moves a date by days.
    None and "" mean absent and are accepted here; a missing format is refused by
    ``require_date_format``. The whole string is scanned with ``%%`` consumed as a literal
    percent. The reason never carries a data value.
    """
    if date_format is None or (isinstance(date_format, str) and date_format == ""):
        return None
    if not isinstance(date_format, str):
        return f"date_format must be a string, got {type(date_format).__name__}. {_FORMAT_ADVICE}"
    found: list[str] = []
    i = 0
    while i < len(date_format):
        if date_format[i] != "%":
            i += 1
            continue
        if i + 1 == len(date_format):
            return f"date_format ends with a bare '%' (write '%%' for a literal). {_FORMAT_ADVICE}"
        directive = date_format[i + 1]
        if directive in _DATE_DIRECTIVES or directive in _OTHER_DIRECTIVES:
            found.append(directive)
        elif directive != "%":
            return f"date_format has the unsupported directive '%{directive}'. {_FORMAT_ADVICE}"
        i += 2
    directives = frozenset(found)
    if not directives & _DATE_DIRECTIVES:
        return (
            "date_format has no date directive, so a changed date cannot be "
            f"written back and the format text would replace every value. {_FORMAT_ADVICE}"
        )
    problem = (
        _week_form_problem(directives)
        or _repeat_problem(found)
        or _resolution_problem(directives, bucket)
    )
    return f"{problem} {_FORMAT_ADVICE}" if problem else None


def _week_form_problem(directives: frozenset[str]) -> str | None:
    """Why the parser refuses the format's week directives for every value, or None."""
    if directives & {"U", "W"}:
        # With a complete `%U` or `%W` form the parser takes `%G` and `%V` beside it.
        if directives & _YEAR and directives & _WEEK_NUMBER_WEEKDAY:
            return None
        return (
            "date_format uses the week number %U or %W, which the parser accepts only with a "
            "year (%Y or %y) and a weekday (%a, %A or %w)."
        )
    if not directives & {"G", "V"}:
        return None
    if {"G", "V"} <= directives and directives & _WEEKDAY and not directives & {"Y", "j"}:
        return None
    return (
        "date_format uses the ISO year %G or ISO week %V in a form the parser refuses: they "
        "need each other and a weekday (%a, %A, %w or %u), without %Y or %j."
    )


def _repeat_problem(found: list[str]) -> str | None:
    """Why the format states a field, or the day, twice, or None."""
    fields: set[str] = set()
    for directive in found:
        for part in _COMPOSITES.get(directive, directive):
            field = _FIELDS.get(part)
            if field is None:
                continue
            if field in fields:
                return (
                    f"date_format states the {field} more than once (a %x, %c or %X counts "
                    "as the fields it writes)."
                )
            fields.add(field)
    if sum(bool(fields & route) for route in _DAY_ROUTES) > 1:
        return (
            "date_format states the day by more than one route: use one of %j, a week number "
            "with a weekday, or a month and day."
        )
    return None


def _resolution_problem(directives: frozenset[str], bucket: str | None) -> str | None:
    """Why a format that passed the week-form rule is too coarse for the operator, or None."""
    whole = bool(directives & _WHOLE_DATE)
    month = bool(directives & _MONTH)
    if bucket is None:
        year = bool(directives & _YEAR) or "G" in directives
        # A week number that passed the week-form rule has its year and a weekday.
        week = bool(directives & {"U", "W", "V"})
        day = "j" in directives or (month and "d" in directives) or week
        if whole or (year and day):
            return None
        return (
            "date_format must write a full date: a year, and a day of that year (%j, a month "
            "with %d, or a week number with a weekday)."
        )
    if whole or directives & {"d", "j"} or directives & _WEEKDAY:
        return None
    if not month:
        return (
            "date_format writes neither a month nor a day; bucket_perturb needs a format that "
            "writes a day (%d, %j or a weekday), or at least a month for a quarter bucket."
        )
    if bucket in ("week", "month"):
        return (
            f"date_format writes a month and no day; a {bucket} bucket needs a format that "
            "writes a day (%d, %j or a weekday)."
        )
    return None
