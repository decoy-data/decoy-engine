"""The rules of the built-in providers' options that a type and a range do not say.

Each one returns the plan reason of a value that would write wrong data or stop the run, or None.
`option_lists` names them in the description of the option."""

from __future__ import annotations

import re
import string
from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine.internal.faker_locale import effective_locale, locale_entries

__all__ = [
    "DEFAULT_MAXIMUM_AGE",
    "DEFAULT_MINIMUM_AGE",
    "ages_problem",
    "domain_pool_problem",
    "email_format_problem",
    "formatted_problem",
    "layout_problem",
    "numerify_problem",
    "word_list_problem",
]

# The ages of `anchored_date_of_birth` when a config leaves them out, as in Faker.
DEFAULT_MINIMUM_AGE = 0
DEFAULT_MAXIMUM_AGE = 115

_INVALID = reasons.plan.STRATEGY_OPTION_VALUE_INVALID
# `{first}`, or one character of it: `{first[0]}`.
_EMAIL_FIELD = re.compile(r"(?:first|last|domain)(?:\[-?\d+\])?")
# The placeholders of Faker's `numerify`.
_NUMERIFY = frozenset("#%$!@")


def _is_text_list(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value)


def domain_pool_problem(options: Mapping[str, Any]) -> str | None:
    """The email domains of a composite: a list of texts, not one text that reads as letters."""
    pool = options.get("domain_pool")
    if not _is_text_list(pool):
        return _INVALID
    return None if pool else reasons.plan.EMPTY_DOMAIN_POOL


def word_list_problem(options: Mapping[str, Any]) -> str | None:
    words = options.get("ext_word_list")
    return None if words and _is_text_list(words) else _INVALID


def email_format_problem(options: Mapping[str, Any]) -> str | None:
    """A template with no placeholder but `{first}`, `{last}` and `{domain}`."""
    template = str(options.get("email_format"))
    try:
        fields = [name for _, name, _, _ in string.Formatter().parse(template) if name is not None]
        if all(_EMAIL_FIELD.fullmatch(name) for name in fields):
            template.format(first="first", last="last", domain="domain.test")
            return None
    except (ValueError, LookupError):
        pass
    return _INVALID


def ages_problem(options: Mapping[str, Any]) -> str | None:
    low = options.get("minimum_age", DEFAULT_MINIMUM_AGE)
    high = options.get("maximum_age", DEFAULT_MAXIMUM_AGE)
    return _INVALID if type(low) is int and type(high) is int and low > high else None


def formatted_problem(options: Mapping[str, Any]) -> str | None:
    """Only the `postcode` of the `pt_BR` locale takes `formatted`."""
    locale = effective_locale(options.get("locale"))
    known = isinstance(locale, str) and locale_entries(locale)[0] == "pt_BR"
    return None if known else _INVALID


def layout_problem(options: Mapping[str, Any]) -> str | None:
    # Imported here: the identifiers import the registry side of this package.
    from decoy_engine.providers_v2.identifiers import NDC_SEGMENT_LAYOUTS

    layout = options.get("ndc_segment_layout")
    whole = isinstance(layout, (list, tuple)) and all(type(part) is int for part in layout)
    return None if whole and tuple(layout or ()) in NDC_SEGMENT_LAYOUTS else _INVALID


def numerify_problem(options: Mapping[str, Any]) -> str | None:
    """A text without a placeholder gives one identifier for every row."""
    return None if _NUMERIFY & set(str(options.get("text"))) else _INVALID
