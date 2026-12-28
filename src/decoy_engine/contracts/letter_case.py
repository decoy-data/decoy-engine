"""`letter_case`: the case of the fakes a `faker` column delivers, masked or generated.

One owner of the words, the map and the lists of who takes the option.

The map is Python's full Unicode case mapping of the whole value, without a locale or
normalization (the Unicode Standard, section 3.13, "Default Case Algorithms"; the Python `str`
methods). A word of `title` and `sentence` is a run of letters and digits, and of combining marks
after the first of them; every other character ends it. That is the word rule of PostgreSQL
`initcap` and Oracle `INITCAP` (ICU `CaseMap.toTitle` is the locale-aware form of the same map).

For every word `M` and text `x`: `M(M(x)) == M(x)`, and `fold_text(M(x)) == fold_text(x)`, so the
own-value rule, which compares under `fold_text`, holds for the cased values with no step of its
own. `upper` needs one for that: `str.upper` writes the Greek ypogegrammi (U+0345) as a capital
iota, a letter, which would move a combining mark that follows it. Such a text is decomposed first
and composed after.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import unicodedata2

__all__ = [
    "LETTER_CASES",
    "LETTER_CASE_FAKER_TYPES",
    "LETTER_CASE_KEY",
    "LETTER_CASE_PROVIDERS",
    "LETTER_CASE_STRATEGIES",
    "apply_letter_case",
    "split_letter_case",
]

LETTER_CASE_KEY = "letter_case"

# Closed accept lists: a strategy or provider that is not listed is refused. A `nested` column
# takes the option only in the `strategy_config` of a `faker` child.
LETTER_CASE_STRATEGIES = frozenset({"faker"})
LETTER_CASE_PROVIDERS = frozenset(
    {
        "address_city",
        "address_state",
        "address_street",
        "lorem_text",
        "person_email",
        "person_first_name",
        "person_first_name_female",
        "person_first_name_male",
        "person_full_name",
        "person_last_name",
        "person_name",
    }
)

# The generated `faker_type`s that take it, a closed list as above: names and their parts, jobs,
# companies, places, addresses, emails and running text.
LETTER_CASE_FAKER_TYPES = frozenset(
    {
        *(
            f"{part}{form}"
            for part in ("first_name", "last_name", "name", "prefix", "suffix")
            for form in ("", "_female", "_male", "_nonbinary")
        ),
        *("job", "job_female", "job_male", "company", "user_name"),
        *("address", "street_address", "street_name", "city", "state", "country"),
        *("email", "safe_email", "free_email", "company_email"),
        *("ascii_email", "ascii_safe_email", "ascii_free_email", "ascii_company_email"),
        *("word", "sentence", "paragraph", "text"),
    }
)

_YPOGEGRAMMI = "\u0345"
# A letter to Unicode, and an apostrophe to a name.
_MODIFIER_APOSTROPHE = "\u02bc"


def _upper(text: str) -> str:
    if not text.isascii():
        decomposed = unicodedata2.normalize("NFD", text)
        if _YPOGEGRAMMI in decomposed:
            return unicodedata2.normalize("NFC", decomposed.upper())
    return text.upper()


def _capitalize_words(text: str, *, first_only: bool) -> str:
    """Lower `text`, then title-case the first character of each word, or with `first_only` the
    first letter that begins a word."""
    chars = list(text.lower())
    inside = False
    for at, char in enumerate(chars):
        if char.isalnum() and char != _MODIFIER_APOSTROPHE:
            if not inside and (char.isalpha() or not first_only):
                chars[at] = char.title()
                if first_only:
                    break
            inside = True
        elif not (inside and unicodedata2.category(char).startswith("M")):
            inside = False
    return "".join(chars)


_MAPS: Mapping[str, Callable[[str], str]] = {
    "upper": _upper,
    "lower": str.lower,
    "title": lambda text: _capitalize_words(text, first_only=False),
    "sentence": lambda text: _capitalize_words(text, first_only=True),
}
LETTER_CASES = tuple(_MAPS)


def apply_letter_case(text: str, word: str) -> str:
    """`text` in the case named by `word`, one of `LETTER_CASES`."""
    return _MAPS[word](text)


def split_letter_case(config: Mapping[str, Any] | None) -> tuple[dict[str, Any], str | None]:
    """A `provider_config` without its `letter_case`, and the word (None when it names none).

    The word changes how a drawn value is written, never which value is drawn, so the pool build
    seed, the namespace digest and every provider call read the config without it.
    """
    config = dict(config or {})
    return config, config.pop(LETTER_CASE_KEY, None)
