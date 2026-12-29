"""The email address of a composite: how it is written, and which formats can write one."""

from __future__ import annotations

import re
import string
from collections.abc import Sequence
from typing import Any

__all__ = ["can_render_email", "render_email"]

# A config cannot set the locale of a composite, so its names are those of `en_US`, and the shortest
# first and last name have two letters there.
_SAMPLE_NAMES = (("maria", "johnson"), ("al", "le"))
_WIDE = re.compile(r"[0-9]{5}")


def render_email(template: str, first: Any, last: Any, domain: str) -> str:
    """The address of one person: names in lower case, the domain as configured."""
    return template.format(first=str(first).lower(), last=str(last).lower(), domain=domain)


def _renders_no_address(template: str) -> bool:
    """Whether a field renders, but not as a part of an address: `{first.upper}` writes the text of
    a Python method, and a width of 5 digits or more fills the memory."""
    fields = string.Formatter().parse(template)
    return any("." in (name or "") or _WIDE.search(spec or "") for _, name, spec, _ in fields)


def can_render_email(template: str, domains: Sequence[str]) -> bool:
    """Whether `template` renders for each of `domains`, with a usual and with the shortest name.

    Nothing of the template or of an error it raises leaves this function."""
    try:
        if _renders_no_address(template):
            return False
        for first, last in _SAMPLE_NAMES:
            for domain in domains:
                render_email(template, first, last, domain)
    except (ValueError, LookupError, TypeError, AttributeError, OverflowError):
        return False
    return True
