"""Which functions may mint a ``SafeName`` or ``SafePath`` (F31 AE1a2, plan rev 2.1 "Mints").

A key is ``module:qualname``. The check never imports: it looks the key up in the calling
frame's own module globals and accepts only when the function found there has the very code
object the frame is running. A same-named nested function, a method, a copy in another module
and a function saved before a reload all fail that comparison. No broad ``except`` here: the
lookups raise only ``AttributeError``.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Iterable
from types import FrameType
from typing import Final

# Engine functions allowed to mint. Pinned and shrink-only (tests/unit/test_safe_text_mint.py);
# growing it needs a recorded owner exception. The CLI adds its own keys once, through
# ``register``, and those are not counted here.
MINT_CALLERS: frozenset[str] = frozenset()

# The one CLI module allowed to register keys. A CLI rename needs an engine release. It sits
# outside ``decoy.cli`` so lower CLI modules can reach it without an upward import.
_CLI_REGISTRAR: Final = "decoy._safe_slots"
_NAME: Final = r"[A-Za-z_][A-Za-z0-9_]*"
_KEY: Final = re.compile(rf"(?:decoy|decoy_engine)(?:\.{_NAME})+:{_NAME}(?:\.{_NAME})*")
_registered: frozenset[str] | None = None


def registered_keys() -> frozenset[str]:
    return _registered or frozenset()


def _reset_mint_registry_for_tests() -> None:
    global _registered
    _registered = None


def register(keys: Iterable[str], caller_module: object) -> None:
    """Latch the CLI's key set. Refusals carry no key text."""
    global _registered
    if caller_module != _CLI_REGISTRAR:
        raise ValueError("mint callers can be registered only by the CLI registrar")
    wanted = frozenset(keys) if not isinstance(keys, str) else None
    if wanted is None or not all(type(k) is str and _KEY.fullmatch(k) for k in wanted):
        raise ValueError("a mint caller key must be module:qualname under decoy or decoy_engine")
    if _registered is not None and _registered != wanted:
        raise ValueError("mint callers are latched; a different set was refused")
    _registered = wanted


def is_listed(frame: FrameType) -> bool:
    """True when ``frame`` runs the code object of a listed function."""
    module = frame.f_globals.get("__name__")
    for key in MINT_CALLERS | registered_keys():
        key_module, _, qualname = key.partition(":")
        if key_module == module and _runs(frame, qualname):
            return True
    return False


def _runs(frame: FrameType, qualname: str) -> bool:
    first, *rest = qualname.split(".")
    found: object = frame.f_globals.get(first)
    try:
        for part in rest:
            found = inspect.getattr_static(found, part)
    except AttributeError:
        return False  # includes "<locals>": a nested function cannot be listed
    # staticmethod, classmethod and bound methods keep the function in __func__
    function = getattr(found, "__func__", found)
    return getattr(function, "__code__", None) is frame.f_code
