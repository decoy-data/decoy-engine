"""The fixed list of functions that may turn looked-up text into ``SafeText`` (F31 AE1b2).

``SafeText.from_closed_source`` accepts text only from a function named here. It is the one
conversion that does not take a string literal, so the list is a trust point of the same kind as
``_mint.MINT_CALLERS`` and is kept apart from it: ``register_mint_callers`` cannot add a key, and
a mint caller cannot call ``from_closed_source``. Each function reads its own closed set (the
reason catalog snapshot, the ``SafeErrorType`` members) and takes no text from its caller.
Tests: ``tests/unit/test_safe_text_closed.py``. Sentry:
``tests/sentry/safe_output/test_closed_sources.py`` pins each key and a hash of its function.
"""

from __future__ import annotations

from types import FrameType
from typing import Final

from decoy_engine._safe_text import _mint

CLOSED_SOURCES: Final = frozenset(
    {
        "decoy_engine.safe_output._closed_text:safe_reason_summary",
        "decoy_engine.safe_output._closed_text:safe_error_label",
    }
)


def is_closed_source(frame: FrameType) -> bool:
    """True when ``frame`` runs the code object of a function named in ``CLOSED_SOURCES``."""
    module = frame.f_globals.get("__name__")
    for key in CLOSED_SOURCES:
        key_module, _, qualname = key.partition(":")
        if key_module == module and _mint._runs(frame, qualname):
            return True
    return False
