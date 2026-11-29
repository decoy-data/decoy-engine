"""The one test of whether a stored location is provably local.

Pattern: Allowlist validation (OWASP Input Validation Cheat Sheet; CWE-184). A value is local
only when it fits one of three whole-value shapes. Anything else (a scheme, a host, a query, a
percent escape, a doubled separator, a control character) is refused, so no list of remote
spellings has to be complete.

A segment holds word characters, ``.`` and ``-``, with single inner spaces. Segments are joined
by one ``/`` or ``\\``, with an optional leading separator, or follow a drive prefix (``C:/`` or
``C:\\``) with that drive's separator. ``fullmatch`` only: ``$`` would accept a trailing newline.
"""

from __future__ import annotations

import re

__all__ = ["REMOTE_LOCATION", "is_remote", "local_form"]

# What a refused location shows as. It holds parentheses, so it never fits the shapes itself.
REMOTE_LOCATION = "(remote location)"

_SEG = r"[\w.\-]+(?: [\w.\-]+)*"
_LOCAL = re.compile(
    rf"[/\\]?{_SEG}(?:[/\\]{_SEG})*"
    rf"|[A-Za-z]:/{_SEG}(?:/{_SEG})*"
    rf"|[A-Za-z]:\\{_SEG}(?:\\{_SEG})*"
)


def local_form(value: object) -> str | None:
    """``value`` when it is a ``str`` in one of the local shapes, else ``None``. Never raises."""
    if isinstance(value, str) and _LOCAL.fullmatch(value) is not None:
        return value
    return None


def is_remote(value: object) -> bool:
    """True when ``value`` is not provably a local location."""
    return local_form(value) is None
