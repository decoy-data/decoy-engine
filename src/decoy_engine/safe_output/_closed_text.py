"""The two closed text sources (F31 AE1b2): a reason summary and an exception label.

Each function is named in ``_safe_text._closed.CLOSED_SOURCES``, the only place that may call
``SafeText.from_closed_source``. Each reads its own closed set and takes no text from its caller:
the argument of ``safe_reason_summary`` is a lookup key into the catalog snapshot, and
``safe_error_label`` reads the exact type of its argument. The sentries
``tests/sentry/safe_output/test_closed_sources.py`` and ``test_reason_summary_literals.py`` pin
the two functions and the set of summaries. Edit a body here only with an owner row for the new
hash. The ``pragma`` keeps ``mutmut`` from rewriting the bodies; the mutations are run by hand.
"""

from __future__ import annotations

from typing import cast

from decoy_engine._safe_text import SafeText
from decoy_engine.reasons import _registry
from decoy_engine.reasons._types import ReasonCode
from decoy_engine.safe_output._exception import safe_error_type

_KEY_TYPES = (str, ReasonCode)
_EXCEPTION = cast(SafeText, SafeText.const("Exception"))


def safe_reason_summary(namespace: str, code: str) -> SafeText | None:  # pragma: no mutate block
    """The catalog summary of a reason declared at import, or ``None``.

    ``namespace`` and ``code`` are exact ``str`` or ``ReasonCode``. They only select an entry
    of the import-time snapshot; the text comes from that entry.
    """
    if type(namespace) not in _KEY_TYPES or type(code) not in _KEY_TYPES:
        return None
    summary = _registry.catalog_summary(str(namespace), str(code))
    if summary is None:
        return None
    text = SafeText.from_closed_source(summary)
    return text if isinstance(text, SafeText) else None


def safe_error_label(exc: BaseException) -> SafeText:  # pragma: no mutate block
    """The closed label of ``exc`` (its exact type name, or ``Exception``)."""
    label = SafeText.from_closed_source(safe_error_type(exc).value)
    return label if isinstance(label, SafeText) else _EXCEPTION
