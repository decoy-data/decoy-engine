"""The one allowlist for a corpus label (a `code_set` value).

A `code_set` value names a corpus; a path or URL goes in `corpus_source`. A label holds ASCII
letters and digits plus `_ - . :` and the space, which fits the shipped names and the documented
customer labels ("ICD:10", "ICD-10 CM"). `/`, `@`, `?` and `#` are outside it, so no URL with
credentials fits. One allowlist, so a new spelling of a URL mark needs no new rule. The plan check
and the runtime config check both call it.
"""

from __future__ import annotations

_EXTRA = "_-.: "


def is_corpus_label(text: str) -> bool:
    """True when every character of `text` is in the label allowlist."""
    return all(ch.isascii() and (ch.isalnum() or ch in _EXTRA) for ch in text)
