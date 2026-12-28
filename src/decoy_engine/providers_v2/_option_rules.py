"""The rules of the built-in providers' options that a type and a range do not say.

Each one returns the plan reason of a value that would write wrong data or stop the run, or None.
`option_lists` names them in the description of the option."""

from __future__ import annotations

import re
import string
from collections.abc import Mapping, Sequence
from typing import Any

from faker import Faker

from decoy_engine import reasons
from decoy_engine.contracts.value_keyed import COMPOSITE_DOMAIN_POOL_DEFAULT
from decoy_engine.internal.faker_locale import effective_locale, locale_entries

__all__ = [
    "DEFAULT_MAXIMUM_AGE",
    "DEFAULT_MAX_NB_CHARS",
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
# The length of Faker's `text` when a config leaves it out.
DEFAULT_MAX_NB_CHARS = 200

_INVALID = reasons.plan.STRATEGY_OPTION_VALUE_INVALID
# `{first}`, or one character of it: `{first[0]}`.
_EMAIL_FIELD = re.compile(r"(?P<name>first|last|domain)(?:\[(?P<index>[0-9]{1,4})\])?")
# The format part of a text: fill and alignment, width, precision, type.
_PLAIN_SPEC = re.compile(r"(?:[^{}]?[<>^])?0?[0-9]{0,4}(?:\.[0-9]{1,4})?s?")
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


def _always_restarts(words: Sequence[str], limit: int, lorem: Any) -> bool:
    """Whether Faker's `text` drops everything it draws from `words`, and so never ends.

    It adds units until they reach `limit` and then drops the last one, so the first unit has to be
    shorter than `limit`. The unit is a word below 25 characters. From there it is a sentence or a
    paragraph of one sentence, and the shortest sentence has 3 words."""
    if limit < 25:
        return min(map(len, words)) >= limit
    first = min(len(word.title()) for word in words)
    glue = 2 * len(lorem.word_connector) + len(lorem.sentence_punctuation)
    return first + 2 * min(map(len, words)) + glue >= limit


def word_list_problem(options: Mapping[str, Any]) -> str | None:
    words = options.get("ext_word_list")
    if not words or not _is_text_list(words):
        return _INVALID
    limit = options.get("max_nb_chars", DEFAULT_MAX_NB_CHARS)
    locale = effective_locale(options.get("locale"))
    if type(limit) is not int or not isinstance(locale, str):
        return None  # its own description refuses it
    if limit < 25 and "" in words:
        return _INVALID  # Faker writes the first letter of the text in upper case
    try:
        fake: Any = Faker(locale_entries(locale)[0])
        lorem = fake.text.__self__
    except (AttributeError, ValueError):
        return None  # as above: Faker does not have the locale
    return _INVALID if _always_restarts(words, limit, lorem) else None


def _fills(field: tuple[str, str | None, str | None, str | None], domains: Sequence[str]) -> bool:
    """Whether a composite can fill one replacement field: a name, with an index at most."""
    _, name, spec, conversion = field
    if name is None:
        return True
    known = _EMAIL_FIELD.fullmatch(name)
    # A field inside the format part reads a second name; a width of 5 digits is no address.
    if known is None or not _PLAIN_SPEC.fullmatch(spec or ""):
        return False
    if known["name"] == "domain" and known["index"] is not None:
        return all(int(known["index"]) < len(domain) for domain in domains)
    return conversion in (None, "s", "r", "a")


def email_format_problem(options: Mapping[str, Any]) -> str | None:
    """A template with no field but `{first}`, `{last}` and `{domain}`, or a character of one."""
    template = str(options.get("email_format"))
    pool = options.get("domain_pool")
    domains = pool if pool and _is_text_list(pool) else COMPOSITE_DOMAIN_POOL_DEFAULT
    try:
        fields = list(string.Formatter().parse(template))
    except ValueError:
        return _INVALID
    return None if all(_fills(field, domains) for field in fields) else _INVALID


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
