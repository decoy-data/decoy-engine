"""The email address of a composite: how it is written, and which formats can write one."""

from __future__ import annotations

import re
import string
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from faker import Faker

__all__ = ["can_render_email", "render_email"]

_USUAL_NAMES = ("maria", "johnson")
_WIDE = re.compile(r"[0-9]{5}")


def render_email(template: str, first: Any, last: Any, domain: str) -> str:
    """The address of one person: names in lower case, the domain as configured."""
    return template.format(first=str(first).lower(), last=str(last).lower(), domain=domain)


@lru_cache(maxsize=8)
def _shortest_names(locale: str) -> tuple[str, str]:
    """The shortest first and last name that Faker has for `locale`."""
    fake: Any = Faker(locale)
    found = []
    for method, lists in ((fake.first_name, "first_names"), (fake.last_name, "last_names")):
        names = [
            str(name)
            for suffix in ("", "_male", "_female")
            for name in getattr(method.__self__, lists + suffix, None) or ()
        ]
        found.append(min(names, key=lambda name: len(name.lower())))
    return found[0], found[1]


def _renders_no_address(template: str) -> bool:
    """Whether a field renders, but not as a part of an address: `{first.upper}` writes the text of
    a Python method, and a width of 5 digits or more fills the memory."""
    fields = string.Formatter().parse(template)
    return any("." in (name or "") or _WIDE.search(spec or "") for _, name, spec, _ in fields)


def can_render_email(template: str, domains: Sequence[str], locale: str) -> bool:
    """Whether `template` renders for each of `domains`, with a usual and with the shortest name.

    Nothing of the template or of an error it raises leaves this function."""
    try:
        if _renders_no_address(template):
            return False
        for first, last in (_USUAL_NAMES, _shortest_names(locale)):
            for domain in domains:
                render_email(template, first, last, domain)
    except (ValueError, LookupError, TypeError, AttributeError, OverflowError):
        return False
    return True
