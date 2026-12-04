"""Which path text may print (F31 AE1a2, plan rev 2.1 "Path rules", rebuilt on `scan_locator`).

`_locator.scan_locator` is the one place that decides whether a locator is a local path, a URL, a
network share or carries credentials, so this module parses none of those marks itself. A path
prints only when it is a plain local or drive path, `scan_locator` finds no credential in it, and
its publish form is the text itself (a hidden userinfo or a URL inside the value makes the publish
form differ or vanish). A network share, a device path and every URL, `file:` URLs included, are
withheld. The result is the text to print or ``None`` for withheld. Stdlib only.
"""

from __future__ import annotations

import os
import re
from typing import Final

from decoy_engine._safe_text._locator import LocatorKind, scan_locator
from decoy_engine._safe_text._name import CONNECTION_CHARS

_MAX_LEN: Final = 512
_PRINTABLE_KINDS: Final = frozenset({LocatorKind.LOCAL, LocatorKind.DRIVE})
# A scheme or `host:port` prefix reads as a locator even with no separator after the colon.
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:")


def local_display_text(path: object) -> str | None:
    try:
        text = os.fspath(path)  # type: ignore[call-overload]
    except TypeError:
        return None
    # Exact ``str``: a subclass could answer ``isprintable`` or ``strip`` as it likes.
    if type(text) is not str or not 1 <= len(text) <= _MAX_LEN:
        return None
    if not text.isprintable() or text != text.strip():
        return None
    if "?" in text or CONNECTION_CHARS.search(text) or _SCHEME.match(text):
        return None
    scan = scan_locator(text)
    if scan.kind in _PRINTABLE_KINDS and not scan.carries_credentials and scan.published == text:
        return text
    return None
