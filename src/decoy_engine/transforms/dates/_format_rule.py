"""The one rule for a `date_format` that must parse a date and write a changed date back.

date_shift and bucket_perturb parse each value with `date_format` and write the new date back with
the same format. A format with no date directive (`ISO8601`, `mixed`, `foo`, `%H:%M:%S`) makes
`strftime` return its own text, so every parsed date would be overwritten by it. The plan checks
and the handlers share this rule, so a config compile accepts is a config the handlers accept.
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


def date_format_problem(date_format: Any) -> str | None:
    """Why ``date_format`` cannot write a changed date back, or None if it can.

    None and "" mean absent and are accepted here; a missing format is refused by
    ``require_date_format``. The whole string is scanned with ``%%`` consumed as a literal
    percent. The reason never carries a data value.
    """
    if date_format is None or (isinstance(date_format, str) and date_format == ""):
        return None
    if not isinstance(date_format, str):
        return f"date_format must be a string, got {type(date_format).__name__}. {_FORMAT_ADVICE}"
    has_date = False
    i = 0
    while i < len(date_format):
        if date_format[i] != "%":
            i += 1
            continue
        if i + 1 == len(date_format):
            return f"date_format ends with a bare '%' (write '%%' for a literal). {_FORMAT_ADVICE}"
        directive = date_format[i + 1]
        if directive in _DATE_DIRECTIVES:
            has_date = True
        elif directive != "%" and directive not in _OTHER_DIRECTIVES:
            return f"date_format has the unsupported directive '%{directive}'. {_FORMAT_ADVICE}"
        i += 2
    if not has_date:
        return (
            "date_format has no date directive, so a changed date cannot be "
            f"written back and the format text would replace every value. {_FORMAT_ADVICE}"
        )
    return None
