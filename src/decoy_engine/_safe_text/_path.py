"""Which path text may print (F31 AE1a2, plan rev 2.1 "Path rules").

Reject rules run first, then the accept rules, so a value never prints because one accept rule
matched before a reject rule looked. The result is the text to print or ``None`` for withheld.
Stdlib only.
"""

from __future__ import annotations

import os
import re
from typing import Final

from decoy_engine._safe_text._name import CONNECTION_CHARS

_MAX_LEN: Final = 512
# `name:secret@` inside one segment, at the start or after any separator (rule 3).
_USERINFO = re.compile(r"(?:^|[/\\])[^/\\]*:[^/\\]*@")
_DRIVE = re.compile(r"[A-Za-z]:[\\/]")
_UNC = re.compile(r"\\\\[^\\/@:?]+\\[^\\/@:?]+")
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
    if "?" in text or CONNECTION_CHARS.search(text) or _USERINFO.search(text):
        return None
    if "://" in text:
        text = _file_url_path(text)
        if text is None or "://" in text:
            return None
    if text.startswith("//"):
        return None
    if _DRIVE.match(text) or _UNC.match(text):
        return text
    if _SCHEME.match(text):
        return None
    return text


def _file_url_path(text: str) -> str | None:
    """The path of a local ``file:`` URL, or ``None`` for any other URL."""
    if text.startswith("file:///"):
        return text[len("file://") :]
    if text.startswith("file://localhost/"):
        return text[len("file://localhost") :]
    return None
