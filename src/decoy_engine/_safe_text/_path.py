"""Which path text may print (F31 AE1a2, plan rev 2.1 "Path rules", reworked as an allowlist).

Rev 2.1 listed the spellings of a credential to refuse, and review kept finding another one. The
rule now names what may print and withholds the rest by construction: ASCII letters, digits, space
and ``_ . - / \\``, plus one colon, at index 1 after a letter and before a separator (a drive).
``@ ? ; = % # ~`` and every other character, Unicode names included, are withheld. That costs
unusual file names a display and never leaks one.

`_locator.scan_locator` stays as a second gate and is the only place that classifies a locator:
the text must be a local or drive path with no credential and a publish form equal to itself.
This module parses no locator marks. Stdlib only.
"""

from __future__ import annotations

import os
import string
from typing import Final

from decoy_engine._safe_text._locator import LocatorKind, scan_locator

_MAX_LEN: Final = 512
_SEPARATORS: Final = frozenset("/") | {chr(92)}
_ALLOWED: Final = frozenset(string.ascii_letters + string.digits + " _.-") | _SEPARATORS
_PRINTABLE_KINDS: Final = frozenset({LocatorKind.LOCAL, LocatorKind.DRIVE})


def local_display_text(path: object) -> str | None:
    try:
        text = os.fspath(path)  # type: ignore[call-overload]
    except TypeError:
        return None
    # Exact ``str``: a subclass could answer ``isprintable`` or ``strip`` as it likes.
    if type(text) is not str or not 1 <= len(text) <= _MAX_LEN or text != text.strip():
        return None
    if not set(_after_drive(text)) <= _ALLOWED:
        return None
    scan = scan_locator(text)
    if scan.kind in _PRINTABLE_KINDS and not scan.carries_credentials and scan.published == text:
        return text
    return None


def _after_drive(text: str) -> str:
    """``text`` without a leading drive prefix (``C:`` before a separator); the only colon allowed."""
    if (
        len(text) >= 3
        and text[0] in string.ascii_letters
        and text[1] == ":"
        and text[2] in _SEPARATORS
    ):
        return text[2:]
    return text
